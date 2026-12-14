from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch
import secrets
import tempfile
import json
import os

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase

from control_agent import Controller
from control_protocol import Refused
from recovery import Recovery, notify
from recovery_rules import DEFAULT, upcoming, validate, zone
import watchdog
from .test_controls import FakeAdmin
from . import roles


class Docker(FakeAdmin):
    PROJECT = "test"
    COMPOSE = "/world/compose.yaml"
    ROOT = "/world"

    def __init__(self):
        super().__init__()
        self.project = self.PROJECT
        self.policies = {s: "unless-stopped" for s in self.states}
        self.messages = []
        self.changed = []
        self.restarts = 0
        self.fail_warning = False
        self.started = "2026-10-01"

    def container(self, s):
        return s

    def run(self, cmd, **params):
        assert cmd[0] == "docker"
        if cmd[1] == "inspect":
            # Simulate Docker's typed lookup for a container without a healthcheck.
            assert cmd[3].startswith("{{.ID}}|")
            assert "{{if .State.Health}}" in cmd[3]
            lines = []
            for service in cmd[-3:]:
                policy, _, n = self.policies[service].partition(":")
                lines.append(
                    "|".join(
                        [
                            str(list(self.states).index(service)) * 64,
                            self.project,
                            self.ROOT,
                            self.COMPOSE,
                            service,
                            self.states[service],
                            "none" if service == self.GAME else "healthy",
                            self.started,
                            str(self.restarts),
                            "0",
                            policy,
                            n or "0",
                        ]
                    )
                )
            return "\n".join(lines)
        if cmd[1] == "update":
            assert len(cmd) == 4
            self.changed.append(cmd[2])
            self.policies[list(self.states)[int(cmd[-1][0])]] = cmd[2].split("=")[1]
            return
        if cmd[1] == "exec":
            if self.fail_warning:
                raise RuntimeError
            self.messages.append(params["payload"])
            return
        raise AssertionError(cmd)


class RecoveryTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.admin = Docker()
        self.ctrl = Controller(self.admin, self.base)
        self.job = Recovery(self.ctrl, self.base, "first")
        self.now = int(datetime(2026, 12, 14, 5, tzinfo=timezone.utc).timestamp())

    def command(self, op="save", **values):
        if op == "save":
            values = {**self.job.data["values"], **values}
        return dict(
            action="recovery",
            op=op,
            actor="staff",
            revision=self.job.data["revision"],
            values=values,
        )

    def save(self, **values):
        return self.job.handle(self.command(**values))

    def test_monitor_does_not_manage_by_default(self):
        self.job.cycle(self.now)
        self.assertEqual(self.admin.changed + self.admin.calls, [])
        self.assertEqual(len(self.job.status()["services"]), 3)
        self.assertEqual(self.job.status()["services"]["game"]["health"], "none")
        self.admin.restarts = 1
        self.job.cycle(self.now + 30)
        events = self.job.status()["events"]
        self.assertEqual(len(events), 3)
        self.job.cycle(self.now + 60)
        self.assertEqual(events, self.job.status()["events"])

    def test_matching_and_wrong_world(self):
        self.admin.project = "another"
        self.save(game="always")
        with self.assertRaises(Refused):
            self.job.cycle(self.now)
        self.assertEqual(self.admin.changed, [])
        self.assertFalse(self.ctrl.busy)

    def test_restore_existing_and_reconcile_recreated_containers(self):
        self.save(game="bounded", tries="5", redis="always")
        self.job.cycle(self.now)
        self.assertEqual(
            self.admin.changed, ["--restart=on-failure:5", "--restart=always"]
        )
        self.admin.policies[self.admin.GAME] = "no"
        self.job.cycle(self.now + 15)
        self.assertEqual(self.admin.policies[self.admin.GAME], "on-failure:5")
        self.save(game="inherit")
        self.job.cycle(self.now + 30)
        self.assertEqual(self.admin.policies[self.admin.GAME], "unless-stopped")
        self.assertEqual(self.admin.calls, [])

    def test_stopped_until_new_boot_and_start_exactly_once(self):
        self.admin.states[self.admin.ADDON] = "exited"
        self.save(addon="boot")
        self.job.cycle(self.now)
        self.assertFalse(self.admin.calls)
        for _ in range(2):
            job = Recovery(self.ctrl, self.base, "second")
            job.cycle(self.now + 100)
            self.admin.states[self.admin.ADDON] = "exited"
        self.assertEqual(self.admin.calls, [("start", [self.admin.ADDON])])

    def test_busy_owner_and_disabled_schedule(self):
        self.save(game="no", frequency="daily")
        self.ctrl.busy = True
        self.job.cycle(self.now - 300)
        self.assertFalse(self.admin.changed or self.admin.messages)
        self.ctrl.busy = False
        self.job.cycle(self.now - 200)
        self.save(frequency="off")
        self.job.cycle(self.now)
        self.assertEqual(self.admin.calls, [])

    def test_restart_once_with_notices_after_controller_restarts(self):
        self.save(frequency="daily")
        for left in [900, 895, 600, 300, 60, 30, 10, 9, 0, -2]:
            self.job = Recovery(self.ctrl, self.base, "first")
            self.job.cycle(self.now - left)
        self.assertEqual(len(self.admin.messages), 6)
        self.assertTrue(
            all(
                m.startswith(b"say ") and m.count(b"\n") == 1
                for m in self.admin.messages
            )
        )
        self.assertEqual(
            self.admin.calls, [("stop", ["role", "nwn"]), ("start", ["role", "nwn"])]
        )

    def test_skip_respects_stopped_and_warning_failure(self):
        self.save(frequency="daily")
        self.admin.states[self.admin.ADDON] = "exited"
        self.admin.fail_warning = True
        self.job.cycle(self.now - 300)
        self.admin.fail_warning = False
        self.job.cycle(self.now)
        self.assertFalse(self.admin.calls)
        self.assertIn("warning failed", self.job.status()["events"][0]["message"])
        for left in [600, 10, 0]:
            self.job.cycle(self.now + 86400 - left)
        self.assertEqual(self.admin.calls, [("stop", ["nwn"]), ("start", ["nwn"])])

    def test_service_changed_or_countdown_incomplete(self):
        self.save(frequency="daily")
        self.job.cycle(self.now - 900)
        self.job.cycle(self.now - 10)
        self.admin.started = "new"
        self.job.cycle(self.now)
        self.job.cycle(self.now + 86400)
        self.assertFalse(self.admin.calls)

    def test_skip_and_restore_validate_slot_and_revision(self):
        with patch("recovery.time.time", return_value=self.now - 3600):
            self.save(frequency="weekly")
            stale = self.command(
                "skip",
            )
            with self.assertRaises(Refused):
                self.job.handle(dict(stale, slot=str(self.now + 1)))
            self.job.handle(dict(stale, slot=str(self.now)))
            with self.assertRaises(Refused):
                self.job.handle(dict(stale, slot=str(self.now)))
            self.job.handle(dict(self.command("resume"), slot=str(self.now)))
            self.assertIsNone(self.job.status()["skip"])
            self.job.handle(dict(self.command("skip"), slot=str(self.now)))
            self.job.cycle(self.now - 60)
            self.job.cycle(self.now)
        self.assertFalse(self.admin.calls or self.admin.messages)
        self.assertEqual(
            upcoming(self.job.data["values"], self.now, self.job.data["done"]),
            self.now + 7 * 86400,
        )

    def test_webhook_not_echoed_and_no_redirect(self):
        url = "https://discord.com/api/webhooks/" + "1" * 17 + "/" + "a" * 64
        result = self.job.handle(self.command("alerts", webhook=url))
        self.assertNotIn(url, json.dumps(result))
        self.assertTrue(result["alerts"])
        if os.name == "posix":
            self.assertEqual(self.job.path.stat().st_mode & 0o777, 0o600)
        with patch("recovery.http.client.HTTPSConnection") as client:
            conn = client.return_value
            conn.getresponse.return_value.status = 302
            self.assertFalse(notify(url, "Hello"))
            client.assert_called_once_with("discord.com", timeout=5)
            self.assertEqual(conn.request.call_count, 1)
        self.job.handle(self.command("alerts", webhook=""))
        self.assertNotIn(url, self.job.path.read_text())

    def test_reject_arbitrary_inputs(self):
        for args in [
            dict(tries="0"),
            dict(at="25:00"),
            dict(zone="../wrong"),
            dict(weekday="7"),
            dict(target="redis"),
            dict(game="unlimited"),
            dict(command="stop"),
        ]:
            with self.assertRaises(Refused):
                validate(self.command(**args))
        for hook in [
            "https://example.org/",
            "http://discord.com/",
            "https://discord.com.example.org/",
        ]:
            with self.assertRaises(Refused):
                validate(self.command("alerts", webhook=hook))

    def test_dst(self):
        try:
            zone("America/Edmonton")
        except Refused:
            self.skipTest("Host time zone database unavailable")
        values = dict(DEFAULT, zone="America/Edmonton", frequency="daily", at="02:30")
        before = int(datetime(2024, 3, 10, 7, tzinfo=timezone.utc).timestamp())
        self.assertEqual(
            upcoming(values, before),
            int(datetime(2024, 3, 11, 8, 30, tzinfo=timezone.utc).timestamp()),
        )
        values["at"] = "01:30"
        before = int(datetime(2024, 11, 3, 6, tzinfo=timezone.utc).timestamp())
        first = upcoming(values, before)
        self.assertEqual(upcoming(values, first, first) - first, 25 * 3600)

    def test_cron_install_backup_repeated_enable_and_disable(self):
        previous = "0 4 * * * /bin/true\n"
        current = [previous]

        def tab(*args, data=None):
            if args == ("-l",):
                return current[0]
            self.assertEqual(args, ("-",))
            current[0] = data

        with (
            patch("watchdog.crontab", side_effect=tab),
            patch.object(watchdog, "BASE", self.base),
        ):
            watchdog.configure(True)
            watchdog.configure(True)
            self.assertEqual(len(list(self.base.glob("*.bak"))), 1)
            self.assertEqual(next(self.base.glob("*.bak")).read_text(), previous)
            self.assertEqual(current[0].count(watchdog.BEGIN), 1)
            watchdog.configure(False)
            self.assertEqual(current[0], previous)

    def test_cron_change_after_snapshot_not_overwritten(self):
        with (
            patch("watchdog.crontab", side_effect=["", "changed\n"]) as tab,
            patch.object(watchdog, "BASE", self.base),
        ):
            with self.assertRaises(RuntimeError):
                watchdog.configure(True)
            self.assertEqual(tab.call_count, 2)

    def test_stop_failure_persists_and_does_not_replay(self):
        self.save(frequency="daily")
        with patch.object(self.admin, "stop", side_effect=RuntimeError()) as stop:
            for left in [300, 10, 0, -3]:
                self.job.cycle(self.now - left)
            stop.assert_called_once()
        self.assertIn("restart failed", self.job.status()["events"][0]["message"])
        self.assertEqual(self.job.data["done"], self.now)

    def test_watchdog_preserves_user_crontab(self):
        table = "MAILTO=owner\n0 4 * * * /bin/true\n"
        command = "/usr/bin/python3 -B /home/test/app/watchdog.py check"
        once = watchdog.edit_table(table, command)
        self.assertIn("@reboot ", once)
        self.assertEqual(once, watchdog.edit_table(once, command))
        self.assertEqual(table, watchdog.edit_table(once, None))
        with self.assertRaises(ValueError):
            watchdog.edit_table(once.replace(watchdog.END, ""), None)


class RecoveryWebTests(TestCase):
    endpoint = "/api/recovery/change/"

    def setUp(self):
        cache.clear()
        self.pw = secrets.token_hex(12)
        self.user = User.objects.create_user("manager", password=self.pw, is_staff=True)
        self.client.force_login(self.user)
        self.form = dict(
            DEFAULT,
            op="save",
            revision="1" * 32,
            confirm="YES",
            current_password=self.pw,
        )

    @patch("control_protocol.request")
    def test_monitor_and_moderator_cannot_access(self, request):
        self.assertEqual(Client().get("/api/recovery/").status_code, 401)
        for level in [roles.VIEW, roles.MOD]:
            roles.assign(self.user, level)
            self.assertEqual(self.client.get("/api/recovery/").status_code, 403)
            self.assertEqual(
                self.client.post(self.endpoint, self.form).status_code, 403
            )
            self.assertNotContains(self.client.get("/"), "Startup &amp; Recovery")
        request.assert_not_called()

    @patch("control_protocol.request")
    def test_operator_password_csrf_and_actor(self, request):
        roles.assign(self.user, roles.OP)
        self.assertContains(self.client.get("/recovery/"), "Scheduled restart")
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(strict.post(self.endpoint, self.form).status_code, 403)
        for key, val, status in [
            ("current_password", "", 403),
            ("confirm", "", 400),
            ("actor", "admin", 400),
            ("op", "alerts", 403),
        ]:
            self.assertEqual(
                self.client.post(self.endpoint, {**self.form, key: val}).status_code,
                status,
            )
        request.assert_not_called()
        request.return_value = {"accepted": True}
        self.assertEqual(self.client.post(self.endpoint, self.form).status_code, 202)
        msg = request.call_args.args[1]
        self.assertEqual(msg["actor"], self.user.username)
        self.assertNotIn(self.pw, str(msg))

    @patch("control_protocol.request")
    def test_admin_can_disable_alerts(self, request):
        roles.assign(self.user, roles.ADMIN)
        request.return_value = {"alerts": False}
        form = dict(
            op="alerts",
            webhook="",
            revision="2" * 32,
            current_password=self.pw,
            confirm="YES",
        )
        self.assertEqual(
            self.client.post(self.endpoint, form).json(), {"alerts": False}
        )
