import hashlib
import time
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyotp
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

import collector
import telemetry
from .models import Invitation, Authenticator

EPOCH = "2030-01-01T12:00:00Z"
START = collector.stamp(EPOCH)


def record(seconds, text):
    return (
        f"2030-01-01T12:00:{seconds:02d}.123456789Z [Tue Jan  1 12:00:{seconds:02d}] "
        + text
    )


JOIN = record(1, "Test Account (Fictional Ranger) has entered the game as a Player")
LEFT = record(9, "Test Account (Fictional Ranger) has left the game.")
EMPTY = record(10, "Test Account left as a Player (0 players left)")


class TelemetryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.con = collector.database(self.folder)
        self.addCleanup(self.con.close)

    def query(self, sql):
        return self.con.execute(sql).fetchall()

    def test_filter(self):
        self.assertEqual(collector.parse(JOIN)["character"], "Fictional Ranger")
        self.assertEqual(collector.parse(JOIN)["account"], "Test Account")
        self.assertEqual(
            collector.parse(JOIN.replace("a Player", "a Dungeon Master"))["role"], "DM"
        )
        for line in [
            JOIN.replace("[Tue", "[info] (SERVER) [Tue"),
            record(2, "Account (ignored) joined as player 1"),
            record(3, "[Talk] Test (NPC) has left the game."),
            record(4, "Other log entry"),
            "",
        ]:
            self.assertIsNone(collector.parse(line))

    def test_overlap_and_session_length(self):
        for batch in [[JOIN], [JOIN], [JOIN, LEFT], [LEFT]]:
            self.assertFalse(
                collector.update_players(self.con, EPOCH, START + 30, batch)
            )
        self.assertEqual(
            self.query("select kind,duration from events order by at"),
            [("joined", None), ("left", 8)],
        )
        self.assertEqual(self.query("select * from roster"), [])

    def test_game_restart(self):
        collector.update_players(self.con, EPOCH, START + 2, [JOIN])
        self.assertEqual(len(self.query("select * from roster")), 1)
        collector.update_players(self.con, "2030-01-01T12:00:05Z", START + 6, [])
        self.assertEqual(self.query("select * from roster"), [])
        self.assertEqual(len(self.query("select * from events")), 1)

    def test_partial_window(self):
        self.assertTrue(
            collector.update_players(self.con, EPOCH, START + 3, [JOIN], True)
        )
        self.assertTrue(collector.update_players(self.con, EPOCH, START + 9, [LEFT]))
        self.assertFalse(collector.update_players(self.con, EPOCH, START + 12, [EMPTY]))

    def test_retention_and_gaps(self):
        now = int(time.time())
        with self.con:
            for age, players in [
                (604900, 12),
                (3700, 2),
                (150, 1),
                (100, None),
                (80, 0),
            ]:
                collector.save(
                    self.con, dict(at=now - age, host={"cpu": 3}, players=players)
                )
        self.assertEqual(len(self.query("select * from samples")), 4)
        data = telemetry.read(self.folder, "1h")
        self.assertTrue(data["stale"])
        self.assertEqual([r[1] for r in data["points"]], [1, None, 0])
        self.assertEqual(telemetry.read(self.folder, "7d")["points"][0][1], 2)

    @patch(
        "collector.command",
        return_value="a|/elsewhere|nwserver|running|2030-01-01T00:00:00Z|0|",
    )
    def test_wrong_compose_root_ignored(self, cmd):
        self.assertEqual(
            collector.inspect(Path("/target"), "a", "nwserver"), {"status": "unknown"}
        )

    @patch("collector.host", return_value=({"cpu": 6}, (0, 0)))
    @patch("collector.inspect", return_value={"status": "unknown"})
    def test_monitoring_failure_is_not_zero(self, *_):
        collector.sample(self.con, self.folder, "test", (0, 0))
        state = telemetry.read(self.folder, "1h")
        self.assertIsNone(state["players"])
        self.assertEqual(state["coverage"], "unavailable")

    @patch("collector.host", return_value=({"cpu": 6}, (0, 0)))
    @patch("collector.inspect", return_value={"status": "exited"})
    def test_offline(self, *_):
        collector.sample(self.con, self.folder, "test", (0, 0))
        state = telemetry.read(self.folder, "1h")
        self.assertEqual((state["coverage"], state["players"]), ("offline", 0))


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class AccountTests(TestCase):
    def setUp(self):
        cache.clear()
        self.password = "example-only-" + str(time.time_ns())
        self.login = dict(username="example", password=self.password)

    def invite(self):
        out = StringIO()
        call_command("invite", stdout=out)
        return out.getvalue().strip()

    def setup_data(self):
        return dict(
            invitation=self.invite(),
            username="example",
            password1=self.password,
            password2=self.password,
        )

    def test_anonymous(self):
        self.assertRedirects(self.client.get("/"), "/login/")
        self.assertEqual(self.client.get("/api/snapshot/").status_code, 401)
        self.assertEqual(self.client.get("/assets/collector.py").status_code, 404)
        self.assertEqual(
            self.client.get("/login/", HTTP_HOST="invalid.test").status_code, 400
        )
        self.assertEqual(
            Client(enforce_csrf_checks=True)
            .post("/setup/", self.setup_data())
            .status_code,
            403,
        )
        self.assertEqual(self.client.get("/logout/").status_code, 405)

    def test_nonstaff_excluded(self):
        self.client.force_login(User.objects.create_user(**self.login))
        self.assertEqual(self.client.get("/api/snapshot/").status_code, 401)

    def test_invite_once_and_revoke(self):
        data = self.setup_data()
        self.assertEqual(
            Invitation.objects.get().digest,
            hashlib.sha256(data["invitation"].encode()).hexdigest(),
        )
        self.assertRedirects(self.client.post("/setup/", data), "/")
        self.assertEqual(self.client.get("/api/snapshot/?range=all").status_code, 400)
        self.assertEqual(self.client.get("/")["Cache-Control"], "no-store")
        call_command("revoke", "example")
        self.assertEqual(self.client.get("/api/snapshot/").status_code, 401)
        self.client.post("/setup/", dict(data, username="other"))
        self.assertEqual(User.objects.count(), 1)

    def test_expired_invite(self):
        data = self.setup_data()
        Invitation.objects.update(expires=timezone.now() - timedelta(seconds=1))
        self.client.post("/setup/", data)
        self.assertFalse(User.objects.exists())

    def test_weak_password_rejected(self):
        self.client.post(
            "/setup/", dict(self.setup_data(), password1="abc", password2="abc")
        )
        self.assertFalse(User.objects.exists())
        self.assertTrue(Invitation.objects.exists())

    def test_authenticator(self):
        self.client.post("/setup/", self.setup_data())
        self.client.get("/account/")
        secret = self.client.session["seed"]
        self.client.post(
            "/account/", dict(password=self.password, code=pyotp.TOTP(secret).now())
        )
        self.assertTrue(Authenticator.objects.exists())
        self.client.post("/logout/")
        self.assertEqual(self.client.post("/login/", self.login).status_code, 200)
        self.assertEqual(
            self.client.post(
                "/login/", dict(self.login, code=pyotp.TOTP(secret).now())
            ).status_code,
            200,
        )
        Authenticator.objects.update(counter=0)
        self.assertRedirects(
            self.client.post(
                "/login/", dict(self.login, code=pyotp.TOTP(secret).now())
            ),
            "/",
        )

    def test_throttle(self):
        for _ in range(10):
            self.client.post("/login/", self.login)
        self.assertEqual(self.client.post("/login/", self.login).status_code, 429)


class InstallerTests(TestCase):
    def test_universal_wheels_and_digest(self):
        import deploy
        import zipfile

        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            wheels = base / "wheels"
            wheels.mkdir()
            wheel = wheels / "example-1.0-py2.py3-none-any.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("example.py", "# fixture")
            digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
            (base / "requirements.txt").write_text(
                "example==1.0 --hash=sha256:" + digest
            )
            with patch.object(deploy, "APP", base), patch.object(deploy, "BASE", base):
                deploy.dependencies()
                self.assertTrue((base / "deps" / "example.py").is_file())
                wheel.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    deploy.dependencies()
