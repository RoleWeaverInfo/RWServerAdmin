from pathlib import Path
from tempfile import TemporaryDirectory
import time
import secrets
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, Client, SimpleTestCase, override_settings

import collector, moderation, player_records
from control_protocol import Refused
from .models import Invitation
from . import roles


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class Accounts(TestCase):
    def setUp(self):
        cache.clear()
        self.pw = secrets.token_hex(12)
        self.manager = User.objects.create_user(
            username="owner", password=self.pw, is_staff=True
        )
        self.member = User.objects.create_user(
            username="viewer", password=self.pw, is_staff=True
        )
        roles.assign(self.manager, roles.ADMIN)
        self.client.force_login(self.manager)
        self.fields = dict(
            action="invite",
            level=roles.MOD,
            username="newadmin",
            confirm="YES",
            current_password=self.pw,
        )

    def test_role_invitation(self):
        response = self.client.post("/users/", self.fields)
        code = response.context["invitation_code"]
        self.assertNotContains(self.client.get("/users/"), code)
        self.assertNotEqual(code, Invitation.objects.get().digest)
        new = Client()
        data = dict(invitation=code, password1=self.pw, password2=self.pw)
        new.post("/setup/", dict(data, username="wrong"))
        self.assertFalse(User.objects.filter(username="wrong").exists())
        new.post("/setup/", dict(data, username="newadmin"))
        self.assertEqual(roles.role(User.objects.get(username="newadmin")), roles.MOD)
        self.assertFalse(Invitation.objects.exists())
        self.assertEqual(new.get("/users/").status_code, 403)

    def test_user_permissions_and_lockout(self):
        self.assertContains(self.client.get("/users/"), "Invite user")
        self.client.post(
            "/users/", dict(self.fields, action="disable", target=self.manager.pk)
        )
        self.manager.refresh_from_db()
        self.assertTrue(self.manager.is_active)
        for level in (roles.VIEW, roles.MOD, roles.OP):
            roles.assign(self.member, level)
            self.client.force_login(self.member)
            self.assertEqual(self.client.post("/users/", self.fields).status_code, 403)
        self.assertFalse(Invitation.objects.exists())

    def test_changes_and_signout(self):
        session = Client()
        session.force_login(self.member)
        for action in ("role", "disable", "enable"):
            resp = self.client.post(
                "/users/", dict(self.fields, action=action, target=self.member.pk)
            )
            self.assertEqual(resp.status_code, 302)
            self.member.refresh_from_db()
            self.assertEqual(self.member.is_active, action != "disable")
            self.assertEqual(session.get("/players/").status_code, 302)
        self.assertEqual(roles.role(self.member), roles.MOD)

    def test_cancel_and_wrong_password(self):
        self.client.post("/users/", dict(self.fields, current_password="incorrect"))
        self.assertFalse(Invitation.objects.exists())
        self.client.post("/users/", self.fields)
        self.client.post(
            "/users/",
            dict(self.fields, action="cancel", target=Invitation.objects.get().pk),
        )
        self.assertFalse(Invitation.objects.exists())

    @patch(
        "console.players.host", return_value={"busy": False, "history": [], "bans": []}
    )
    @patch("player_records.listings")
    def test_private_addresses(self, listing, host):
        def records(folder, online, show, *args):
            return (
                [
                    dict(
                        at=int(time.time()),
                        stamp="x",
                        account="Test",
                        character="Testing",
                        role="Player",
                        ip="192.0.2.1" if show else None,
                    )
                ],
                False,
            )

        listing.side_effect = records
        for level in roles.ROLES:
            roles.assign(self.member, level)
            self.client.force_login(self.member)
            r = self.client.get("/players/?view=history")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(b"192.0.2.1" in r.content, level == roles.ADMIN)
            self.assertEqual(
                b'data-task="ban"' in r.content, level in (roles.ADMIN, roles.MOD)
            )
            self.assertEqual(
                self.client.get("/players/?view=bans").status_code,
                200 if level in (roles.ADMIN, roles.MOD) else 403,
            )
            self.assertEqual(
                self.client.get("/players/?view=actions").status_code,
                200 if level in (roles.ADMIN, roles.MOD) else 403,
            )

    @patch("control_protocol.request")
    def test_moderator_permissions(self, send):
        roles.assign(self.member, roles.MOD)
        self.client.force_login(self.member)
        stamp = "2030-01-01T01:00:00Z"
        args = dict(
            action="kick", target=stamp, confirm="YES", current_password=self.pw
        )
        self.assertEqual(self.client.get("/api/controls/").status_code, 403)
        self.assertEqual(
            self.client.post("/api/controls/change/", args).status_code, 403
        )
        send.assert_not_called()
        send.side_effect = [{"revision": "b" * 64}, {"accepted": "a" * 32}]
        self.assertEqual(self.client.post("/players/", args).status_code, 302)
        msg = send.call_args.args[1]
        self.assertEqual(msg["changes"], {"record": stamp})
        self.assertNotIn(self.pw, str(msg))
        roles.assign(self.member, roles.OP)
        self.assertEqual(self.client.post("/players/", args).status_code, 403)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.manager)
        self.assertEqual(strict.post("/players/", args).status_code, 403)


class Records(SimpleTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.con = collector.database(self.folder)
        self.addCleanup(self.con.close)

    def row(self, sec, text):
        return f"2030-01-01T12:00:{sec:02d}Z [Tue Jan  1 12:00:{sec:02d}] " + text

    def sample(self):
        return [
            self.row(1, "Example Account (ignored) joined as player 7"),
            self.row(2, "Connecting IP: 192.0.2.8"),
            self.row(3, "Example Account (A Ranger) has entered the game as a player"),
        ]

    def test_split_and_retention(self):
        rows = self.sample()
        now = collector.stamp("2030-01-01T12:00:10Z")
        partial = player_records.sanitize(rows[:2], now)
        self.assertNotIn("ignored", str(partial))
        with self.con:
            collector.update_players(self.con, "2030-01-01T12:00:00Z", now, rows)
            player_records.index(self.con, partial + rows[2:], now)
        for private in [True, False]:
            items, _ = player_records.listings(self.folder, True, private, "ranger", 1)
            self.assertEqual(items[0].get("ip"), "192.0.2.8" if private else None)
        player_records.index(self.con, [], now + 604801)
        self.assertEqual(
            self.con.execute("SELECT count(*) FROM addresses").fetchone()[0], 0
        )

    def test_no_guess(self):
        rows = self.sample()
        for changes in [
            rows[1:],
            rows[:1] + [self.row(1, "Second (ignored) joined as player 9")] + rows[1:],
            [rows[0], self.row(2, "Connecting IP: invalid"), rows[2]],
        ]:
            player_records.index(self.con, changes, 0)
            self.assertEqual(
                self.con.execute("SELECT count(*) FROM addresses").fetchone()[0], 0
            )

    def test_console(self):
        rows = [
            "ID | Player Name | IP Address | Character Name | CD Key(s)",
            "---+---+---+---+---",
            " 4 | Example Account | 192.0.2.8 | A Ranger | ignored",
        ]
        self.assertEqual(moderation.clients(rows), [("Example Account", "4")])
        self.assertIsNone(moderation.clients(["no table"]))
        self.assertEqual(moderation.bans(["Ban List:", "Player Names: 0"]), [])
        self.assertIsNone(moderation.bans(["unrecognized"]))
        for value in ["*", "x\nexit", "bad;name", 'a"b', "to,other", " x", "a\\b"]:
            self.assertFalse(moderation.safe(value))

    @patch("moderation.send")
    @patch("moderation.read_console")
    @patch("player_records.observed")
    def test_exact_ban(self, get, read, send):
        get.return_value = {"account": "Example Account"}
        read.side_effect = [[], ["Example Account"], ["Example Account"], []]
        for op, token in [
            ("ban", "stamp"),
            ("unban", moderation.banid("Example Account")),
        ]:
            moderation.execute(
                None,
                {"action": op, "changes": {"record": token}},
                lambda m: None,
                lambda a: None,
            )
            self.assertEqual(send.call_args.args[-1], op + "name Example Account")
        get.return_value = None
        with self.assertRaises(Refused):
            moderation.execute(
                None,
                {"action": "kick", "changes": {"record": "stale"}},
                lambda m: None,
                lambda a: None,
            )
        self.assertEqual(send.call_count, 2)

    def test_native_ban_list(self):
        names = moderation.bans(
            [
                "Ban List:",
                "CD Keys: 0",
                "IP Addresses: 0",
                "Player Names: 2",
                "Rwsa Lab Account",
                "RwsaDummy",
            ]
        )
        self.assertEqual(names, ["Rwsa Lab Account", "RwsaDummy"])
        self.assertIsNone(moderation.bans(["Ban List:", "Player Names: 2", "only one"]))
        self.assertEqual(
            moderation.bans(["Ban List:", "Player Names: 1", '"Quoted Name"']),
            ['"Quoted Name"'],
        )
        self.assertFalse(moderation.safe('"Quoted Name"'))

    def test_kick_valid_and_stale(self):
        from types import SimpleNamespace

        source = self.sample()
        stamp = source[2].split()[0]
        admin = SimpleNamespace(
            ROOT=self.folder,
            PROJECT="example",
            GAME="nwserver",
            container=lambda _: "server",
        )
        msg = {"action": "kick", "changes": {"record": stamp}}
        with (
            patch(
                "player_records.observed",
                return_value={"account": "Example Account", "epoch": "test"},
            ),
            patch("collector.inspect", return_value={"started": "test"}),
            patch("collector.command", return_value=source[2]) as logs,
            patch(
                "moderation.read_console",
                side_effect=[
                    [("Example Account", "5")],
                    [],
                    [("Example Account", "6")],
                ],
            ) as console,
            patch("moderation.send") as send,
        ):
            moderation.execute(admin, msg, lambda _: None, lambda _: None)
            send.assert_called_once_with(admin, "kick 5")
            logs.return_value = (
                source[2]
                + "\n"
                + self.row(6, "Example Account (A Ranger) has left the game.")
            )
            with self.assertRaises(Refused):
                moderation.execute(admin, msg, lambda _: None, lambda _: None)
            self.assertEqual(send.call_count, 1)

    @patch("moderation.time.sleep")
    @patch("moderation.collector.command")
    @patch("moderation.send")
    def test_delayed_console(self, send, read, sleep):
        from types import SimpleNamespace

        dummy = SimpleNamespace(GAME="test", container=lambda _: "test")
        first = "Ban List:\nCD Keys: 0\nIP Addresses: 0\nPlayer Names: 0\n"
        reply = (
            first
            + "Ban List:\nCD Keys: 0\nIP Addresses: 0\nPlayer Names: 1\nNew Player\n"
        )
        read.side_effect = ["", first, reply, reply]
        self.assertEqual(moderation.read_console(dummy, "listbans"), ["New Player"])
        self.assertTrue(all(c.args[1] == "listbans" for c in send.call_args_list))
