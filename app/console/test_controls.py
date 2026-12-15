import contextlib
import json
import secrets
import time
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User, Group
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings

import control_agent as agent
import control_protocol as protocol


class FakeAdmin:
    GAME, ADDON, REDIS = "nwn", "role", "redis"
    TARGETS = {"game": (GAME,), "addon": (ADDON,), "all": (REDIS, ADDON, GAME)}
    FIELDS = {k: (k,) for k in protocol.FIELDS}

    class Problem(Exception):
        pass

    def __init__(self):
        self.calls = []
        self.env = dict(
            name="Test world",
            slots="64",
            min="1",
            max="40",
            public="0",
            pause="1",
            difficulty="2",
            pvp="1",
            autosave="15",
            player="hidden",
            dm="private",
        )
        self.states = {s: "running" for s in self.TARGETS["all"]}

    def config(self):
        return {self.GAME: {"environment": self.env}}

    def state(self, k):
        return (self.states[k], "healthy")

    def lock(self):
        return contextlib.nullcontext()

    def preflight(self):
        pass

    def start(self, targets):
        self.calls.append(("start", targets))
        for t in targets:
            self.states[t] = "running"

    def stop(self, targets):
        self.calls.append(("stop", targets))
        for t in targets:
            self.states[t] = "exited"

    def validate(self, values, env):
        pass

    def apply_settings(self, values):
        self.calls.append(("apply", sorted(values)))
        self.env.update(values)

    def backup(self):
        self.calls.append(("backup",))


class AgentTests(SimpleTestCase):
    def setUp(self):
        self.admin = FakeAdmin()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctrl = agent.Controller(self.admin, Path(tmp.name))

    def msg(self, action="restart", target="game", **changes):
        return dict(
            action=action,
            target=target,
            changes=changes,
            actor="test",
            revision=self.ctrl.current["revision"],
            id=secrets.token_hex(16),
        )

    def perform(self, *args, **kwargs):
        msg = self.msg(*args, **kwargs)
        self.ctrl.submit(msg)
        for _ in range(200):
            if not self.ctrl.status()["busy"]:
                break
            time.sleep(0.005)
        return self.ctrl.status()["history"][0]

    def test_service_targets(self):
        for target, services in self.admin.TARGETS.items():
            for action in ["restart", "stop", "start"]:
                self.admin.calls.clear()
                self.assertEqual(self.perform(action, target)["state"], "done")
                expected = ["stop", "start"] if action == "restart" else [action]
                self.assertEqual(self.admin.calls, [(a, services) for a in expected])

    def test_settings_batch_backup(self):
        self.assertEqual(
            self.perform("settings", "game", min="3", max="25", public="1")["state"],
            "done",
        )
        self.assertEqual(self.admin.calls, [("apply", ["max", "min", "public"])])
        self.assertEqual(self.perform("backup", "all")["state"], "done")
        self.assertEqual(self.admin.calls[-1], ("backup",))

    def test_masks(self):
        for key in ("player", "dm", "dashboard", "all"):
            values = {
                k: secrets.token_hex(9)
                for k in protocol.PASSWORDS
                if k == key or key == "all"
            }
            self.assertEqual(self.perform("password", key, **values)["state"], "done")
            output = json.dumps(self.ctrl.status()) + self.ctrl.path.read_text()
            for v in values.values():
                self.assertNotIn(v, output)
        self.assertNotIn("hidden", output)

    def test_invalid(self):
        for msg in [
            self.msg("exec"),
            self.msg("start", "redis"),
            self.msg("settings", dm="x"),
            self.msg("settings", min="30", max="20"),
            self.msg("settings", slots="0"),
            self.msg("settings", public="2"),
            self.msg("password", "all", player="same", dm="same", dashboard="x" * 12),
            self.msg("settings", name="invalid\nline"),
            self.msg("password", "dm", dm="bad word"),
            self.msg("backup", "game"),
            dict(self.msg(), root="/another"),
        ]:
            with self.assertRaises(protocol.Refused):
                self.ctrl.submit(msg)
        self.assertFalse(self.admin.calls)

    def test_stale_fails_before_dispatch(self):
        self.admin.env["slots"] = "34"
        self.assertEqual(self.perform()["state"], "declined")
        self.assertFalse(self.admin.calls)

    def test_busy_and_duplicate(self):
        self.ctrl.busy = True
        with self.assertRaises(protocol.Refused):
            self.ctrl.submit(self.msg())
        self.ctrl.busy = False
        job = self.perform()
        with self.assertRaises(protocol.Refused):
            self.ctrl.submit(dict(self.msg(), id=job["id"]))

    def test_closed_lock(self):
        with patch.object(
            self.admin,
            "lock",
            side_effect=FakeAdmin.Problem("Another admin session is open."),
        ):
            self.assertEqual(self.perform()["state"], "declined")
        self.assertFalse(self.admin.calls)

    def test_failure_not_logged_raw(self):
        with patch.object(
            self.admin, "apply_settings", side_effect=RuntimeError("not-for-output")
        ):
            self.assertEqual(self.perform("settings", slots="70")["state"], "failed")
        self.assertNotIn("not-for-output", self.ctrl.path.read_text())

    def test_unknown_on_interruption(self):
        self.ctrl.path.write_text('[{"state":"running"}]')
        resumed = agent.Controller(self.admin, self.ctrl.path.parent)
        self.assertEqual(resumed.status()["history"][0]["state"], "unknown")
        self.assertFalse(self.admin.calls)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class ControlTests(TestCase):
    endpoint = "/api/controls/change/"

    def setUp(self):
        cache.clear()
        self.password = secrets.token_hex(10)
        self.u = User.objects.create_user(
            username="operator", password=self.password, is_staff=True
        )
        self.client.force_login(self.u)
        self.group = Group.objects.create(name=protocol.OPERATORS)
        self.group.user_set.add(self.u)
        self.params = dict(
            id=secrets.token_hex(16),
            current_password=self.password,
            confirm="YES",
            revision="a" * 64,
            action="restart",
            target="game",
        )

    @patch("control_protocol.request")
    def test_requires_operator(self, send):
        self.assertEqual(Client().get("/api/controls/").status_code, 401)
        self.assertEqual(Client().post(self.endpoint, self.params).status_code, 401)
        call_command(
            "operator", self.u.username, remove=True, stdout=__import__("io").StringIO()
        )
        self.assertEqual(self.client.get("/api/controls/").status_code, 403)
        self.assertEqual(self.client.post(self.endpoint, self.params).status_code, 403)
        self.assertNotContains(self.client.get("/controls/"), 'id="confirm"')
        send.assert_not_called()

    @patch("control_protocol.request")
    def test_confirmation(self, send):
        self.assertEqual(self.client.get(self.endpoint).status_code, 405)
        self.assertEqual(
            self.client.post(self.endpoint, dict(self.params, confirm="")).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                self.endpoint, dict(self.params, current_password="no")
            ).status_code,
            403,
        )
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.u)
        self.assertEqual(strict.post(self.endpoint, self.params).status_code, 403)
        self.assertEqual(
            self.client.post(
                self.endpoint, dict(self.params, actor="other")
            ).status_code,
            400,
        )
        send.assert_not_called()

    @patch("control_protocol.request", return_value={"accepted": "ok"})
    def test_password_request(self, send):
        value = secrets.token_hex(12)
        params = dict(
            self.params,
            action="password",
            target="dashboard",
            dashboard=value,
            repeat_dashboard="invalid",
        )
        self.assertEqual(self.client.post(self.endpoint, params).status_code, 400)
        params["repeat_dashboard"] = value
        result = self.client.post(self.endpoint, params)
        self.assertEqual(result.status_code, 202)
        self.assertNotIn(value, result.content.decode())
        msg = send.call_args.args[1]
        self.assertEqual(msg["actor"], "operator")
        self.assertEqual(msg["changes"], {"dashboard": value})
        self.assertNotIn(self.password, json.dumps(msg))

    @patch("control_protocol.request", side_effect=OSError)
    def test_disconnect(self, send):
        self.assertEqual(self.client.get("/api/controls/").status_code, 503)

    def test_own_password(self):
        new = secrets.token_hex(12)
        resp = self.client.post(
            "/account/password/",
            dict(old_password=self.password, new_password1=new, new_password2=new),
        )
        self.assertRedirects(resp, "/account/")
        self.u.refresh_from_db()
        self.assertTrue(self.u.check_password(new))
