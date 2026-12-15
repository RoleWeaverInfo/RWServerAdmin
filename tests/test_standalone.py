import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import contextlib
import threading
from types import SimpleNamespace

import collector
import deploy
import hosting
import installation
from native_backend import Native
import recovery
from recovery_rules import DEFAULT
import system_control

BASE = Path(__file__).resolve().parents[1]


def config(kind="systemd"):
    return json.loads((BASE / "examples" / (kind + ".json")).read_text())


class Configuration(unittest.TestCase):
    def test_both_backend_examples_validate(self):
        for backend in ("compose", "systemd"):
            self.assertEqual(installation.validate(config(backend))["backend"], backend)

    def test_no_frozen_north_identifiers_in_runtime(self):
        for p in [* (p for p in (BASE / "app").rglob("*") if p.suffix in (".py", ".html", ".js")), BASE / "helpers/rw-admin"]:
            if p.name.startswith("test"):
                continue
            source = p.read_text(encoding="utf-8")
            for name in ("Frozen North", "RWFrozenNorth", "qlippoth", "rwfrozennorth", '"TFN"'):
                self.assertNotIn(name, source)

    def test_invalid_values_are_rejected(self):
        for key, value in (("project", "-other"), ("port", 80), ("port", True), ("hostname", "*.example.org"),
                           ("game_env", "/world/env\nOther=value"), ("module", "../outside"), ("manage_redis", "yes")):
            with self.subTest(key=key, value=value):
                cfg = config()
                cfg[key] = value
                with self.assertRaises(ValueError):
                    installation.validate(cfg)

    def test_service_mapping_cannot_duplicate_or_inject_options(self):
        cfg = config("compose")
        cfg["services"]["nwserver"] = "--help"
        with self.assertRaises(ValueError):
            installation.validate(cfg)
        cfg = config()
        cfg["units"]["roleweaver"] = cfg["units"]["nwserver"]
        with self.assertRaises(ValueError):
            installation.validate(cfg)

    def test_compose_discovery_requires_one_existing_container(self):
        cfg = config("compose")
        cfg["services"]["nwserver"] = "game"
        with patch("installation.compose", return_value="a"*64) as command:
            self.assertEqual(installation.container(cfg, "nwserver"), "a"*64)
            command.assert_called_once_with(cfg, "ps", "--all", "--quiet", "game")
        with patch("installation.compose", return_value="a"*64+"\n"+"b"*64), self.assertRaises(ValueError):
            installation.container(cfg, "nwserver")


class NativeAdapter(unittest.TestCase):
    def test_preflight_requires_exact_environment_file_and_addon_config(self):
        cfg = config()
        native = Native(cfg)
        def props(service):
            return dict(ActiveState="inactive", EnvironmentFiles=cfg["game_env"] + " (ignore_errors=no)",
                        ExecStart="python -m roleweaver.web --config " + cfg["addon_config"] + " ;")
        with patch.object(native, "properties", side_effect=props), patch("installation.owned"), patch.object(Path, "is_file", return_value=True), patch("os.access", return_value=True), patch.object(native, "probe", return_value="ready"):
            native.preflight()
        bad = props("nwserver")
        bad["EnvironmentFiles"] = cfg["game_env"] + ".other (ignore_errors=no)"
        with patch.object(native, "properties", return_value=bad), patch("installation.owned"), patch.object(Path, "is_file", return_value=True), patch("os.access", return_value=True), self.assertRaises(ValueError):
            native.preflight()
        bad = props("nwserver")
        bad["ExecStart"] += ".other"
        bad["ExecStart"] = "python --config /different/config.json"
        with patch.object(native, "properties", return_value=bad), patch("installation.owned"), patch.object(Path, "is_file", return_value=True), patch("os.access", return_value=True), self.assertRaises(ValueError):
            native.preflight()

    def test_user_actions_do_not_use_sudo(self):
        native = Native(config())
        with patch.object(native, "properties", return_value={}), patch("installation.run", return_value="") as command:
            native.action("nwserver", "start")
        self.assertEqual(command.call_args.args[0], ["systemctl", "--user", "start", "nwn-myworld.service"])

    def test_system_actions_use_only_the_installed_helper(self):
        cfg = config()
        cfg["units"]["nwserver"]["scope"] = "system"
        native = Native(cfg)
        with patch.object(native, "properties", return_value={}), patch("installation.run", return_value="") as command:
            native.action("nwserver", "restart")
        self.assertEqual(command.call_args.args[0], ["sudo", "-n", "/usr/local/libexec/rwsa-myworld-control", "nwserver", "restart"])

    def test_shared_redis_cannot_be_mutated(self):
        native = Native(config())
        with patch.object(native, "properties", return_value={}), patch("installation.run") as command:
            with self.assertRaises(ValueError):
                native.action("redis", "stop")
            command.assert_not_called()

    def test_native_epoch_is_stable_between_samples(self):
        native = Native(config())
        props = dict(ActiveState="active", Id="nwn-myworld.service", ExecMainStartTimestampMonotonic="2500000",
                     NRestarts="2", ExecMainStatus="0", Restart="always", FragmentPath="/unit")
        with patch.object(native, "properties", return_value=props), patch.object(Path, "read_text", return_value="btime 1000000000\n"):
            first = native.state("nwserver")
            with patch("time.time", return_value=9999999999):
                second = native.state("nwserver")
        self.assertEqual(first, second)
        self.assertEqual(first["restarts"], 2)
        self.assertEqual(first["status"], "running")

    def test_journal_records_preserve_account_text_and_use_real_timestamps(self):
        native = Native(config())
        message = "[Wed Jan  1 00:00:00] Account (Character) has entered the game as a player."
        line = json.dumps({"__REALTIME_TIMESTAMP": "1893456000000000", "MESSAGE": message})
        with patch("installation.run", return_value=line) as command:
            rows = native.logs("1893456000", "1893456010", tail=20)
        self.assertTrue(rows[0].startswith("2030-01-01T00:00:00Z "))
        self.assertEqual(collector.parse(rows[0])["account"], "Account")
        self.assertIn("@1893456000", command.call_args.args[0])
        self.assertIn("--user", command.call_args.args[0])

    def test_native_monitoring_does_not_call_docker(self):
        cfg = config()
        with patch.object(collector, "DEPLOYMENT", cfg), patch.object(Native, "state", return_value={"status": "running"}) as state:
            self.assertEqual(collector.inspect(Path(cfg["root"]), cfg["project"], "nwserver")["status"], "running")
            state.assert_called_once_with("nwserver")
        with patch.object(collector, "DEPLOYMENT", cfg), patch.object(Native, "logs", return_value=["a"]) as logs:
            self.assertEqual(collector.command("logs", "--since", "1", "game", logs=True), "a")
            logs.assert_called_once_with("1", None, 30000, False)

    def test_game_environment_parser_rejects_duplicate_and_shell_content(self):
        native = Native(config())
        with patch.object(Path, "read_text", return_value="NWN_MODULE='World'\nNWN_PORT=5121\n"):
            self.assertEqual(native.environment(), {"NWN_MODULE": "World", "NWN_PORT": "5121"})
        for text in ("NWN_PORT=1\nNWN_PORT=2", "export NWN_PORT=5121", 'NWN_PORT="escaped\\value"'):
            with patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                native.environment()

    def test_console_required_only_for_moderation_and_schedules(self):
        cfg = config()
        cfg["console_fifo"] = ""
        native = Native(cfg)
        native.validate_recovery(DEFAULT.copy())
        with self.assertRaises(ValueError):
            native.send_console("status")
        from control_protocol import Refused
        with self.assertRaises(Refused):
            native.validate_recovery(dict(DEFAULT, frequency="daily"))

    def test_unsupported_docker_rule_is_rejected_on_native(self):
        from control_protocol import Refused
        with self.assertRaises(Refused):
            Native(config()).validate_recovery(dict(DEFAULT, game="unless-stopped"))


class RecoveryPolicies(unittest.TestCase):
    def test_returning_to_inherit_runs_the_native_restore(self):
        calls = []
        native = SimpleNamespace(policies=lambda values: calls.append(values.copy()))
        admin = SimpleNamespace(NATIVE=native, GAME="nwserver", ADDON="roleweaver", REDIS="redis",
                                lock=contextlib.nullcontext, preflight=lambda: None)
        ctrl = SimpleNamespace(admin=admin, mutex=threading.RLock(), busy=False)
        states = {k: dict(status="running", health="none", started="2030-01-01T00:00:00Z", id=k,
                         restarts=0, exit=0, policy="no") for k in ("game", "addon", "redis")}
        with tempfile.TemporaryDirectory() as temp, patch("recovery.inspect", return_value=states):
            worker = recovery.Recovery(ctrl, Path(temp), "same-boot")
            worker.cycle(1900000000)
            worker.data["values"]["game"] = "always"
            worker.cycle(1900000015)
            worker.data["values"]["game"] = "inherit"
            worker.cycle(1900000030)
        self.assertEqual([c["game"] for c in calls], ["inherit", "always", "inherit"])

    def test_native_dropin_and_enablement_restore_without_touching_other_overrides(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            units, state = root / "units", root / "state"
            folder = units / "nwn.service.d"
            folder.mkdir(parents=True)
            existing = folder / "10-host.conf"
            existing.write_text("[Service]\nNice=5\n")
            enabled = ["disabled"]
            calls = []
            def command(args, check=True):
                calls.append(args)
                if "is-enabled" in args:
                    return enabled[0]
                if "enable" in args:
                    enabled[0] = "enabled"
                if "disable" in args:
                    enabled[0] = "disabled"
                return ""
            with patch("system_control.run", side_effect=command):
                system_control.apply_policy("nwn.service", "user", "always", "3", state, units, "world")
                self.assertEqual(enabled[0], "enabled")
                self.assertIn("Restart=always", (folder / "90-rwserveradmin-world.conf").read_text())
                system_control.apply_policy("nwn.service", "user", "inherit", "3", state, units, "world")
                self.assertEqual(enabled[0], "disabled")
            self.assertEqual(existing.read_text(), "[Service]\nNice=5\n")
            self.assertFalse((folder / "90-rwserveradmin-world.conf").exists())
            self.assertFalse((state / "nwn.service.json").exists())
            self.assertFalse(any("restart" in command for command in calls))

    def test_failed_policy_change_restores_previous_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            def command(args, check=True):
                if "is-enabled" in args:
                    return "disabled"
                if "enable" in args and check:
                    raise RuntimeError("Service cannot be enabled")
                return ""
            with patch("system_control.run", side_effect=command), self.assertRaises(RuntimeError):
                system_control.apply_policy("nwn.service", "user", "always", "2", root/"state", root/"units", "world")
            self.assertFalse((root/"units/nwn.service.d/90-rwserveradmin-world.conf").exists())

    def test_retry_policy_is_bounded_and_rejects_arbitrary_text(self):
        content = system_control.policy_text("bounded", "3")
        self.assertIn("StartLimitIntervalSec=300", content)
        self.assertIn("StartLimitBurst=4", content)
        for mode, tries in (("custom", "1"), ("always", "11"), ("bounded", "2\nExecStart=/anything")):
            with self.assertRaises(ValueError):
                system_control.policy_text(mode, tries)


class Hosting(unittest.TestCase):
    def test_cron_keeps_unrelated_jobs_and_is_idempotent(self):
        original = "15 2 * * * /home/game/backup\n"
        first = hosting.cron_block(original, "/app/monitor", "world")
        self.assertEqual(hosting.cron_block(first, "/app/monitor", "world"), first)
        self.assertEqual(hosting.cron_block(first, None, "world"), original)
        self.assertIn("@reboot /app/monitor", first)

    def test_cron_separates_two_worlds(self):
        first = hosting.cron_block("", "/app/one", "one")
        both = hosting.cron_block(first, "/app/two", "two")
        self.assertEqual(hosting.cron_block(both, None, "two"), first)

    def test_apache_pins_loopback_host_and_tls_header(self):
        text = hosting.apache_text(config(), "admin.example.org", "/etc/tls/fullchain.pem", "/etc/tls/key.pem")
        self.assertIn("RequestHeader unset X-RWSA-Proto", text)
        self.assertIn('RequestHeader set X-RWSA-Proto "https"', text)
        self.assertIn("ProxyPass / http://127.0.0.1:18763/", text)
        self.assertIn("Redirect permanent / https://admin.example.org/", text)
        with self.assertRaises(ValueError):
            hosting.apache_text(config(), "example.org\nInclude other", "/cert", "/key")

    def test_dependency_hash_failure_prevents_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"app").mkdir()
            (root/"wheels").mkdir()
            (root/"app/requirements.txt").write_text("thing==1 --hash=sha256:" + "0"*64)
            (root/"wheels/thing-1-py3-none-any.whl").write_bytes(b"invalid")
            with patch.object(deploy, "BASE", root), patch.object(deploy, "APP", root/"app"), self.assertRaises(ValueError):
                deploy.dependencies()
            self.assertEqual(list((root/"deps").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
