"""Explicit systemd integration; never discover or execute a browser-supplied command."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

import installation as install


class Native:
    def __init__(self, cfg):
        self.cfg = cfg

    def systemctl(self, service, *args, mutate=False):
        unit = self.cfg["units"][service]
        if mutate and service == "redis" and not self.cfg["manage_redis"]:
            raise ValueError("Redis is shared: manage it through the host owner's normal tools.")
        if mutate and unit["scope"] == "system":
            return install.run(["sudo", "-n", "/usr/local/libexec/rwsa-" + self.cfg["project"] + "-control", service, *args])
        return install.run(["systemctl", *(["--user"] if unit["scope"] == "user" else []), *args, unit["name"]])

    def properties(self, service):
        wanted = "Id,LoadState,ActiveState,SubState,User,MainPID,ExecMainStartTimestamp,ExecMainStartTimestampMonotonic,NRestarts,ExecMainStatus,Restart,FragmentPath,EnvironmentFiles,ControlGroup,WorkingDirectory,ExecStart"
        text = self.systemctl(service, "show", "--property=" + wanted)
        data = dict(row.split("=", 1) for row in text.splitlines() if "=" in row)
        if data.get("LoadState") != "loaded" or data.get("Id") != self.cfg["units"][service]["name"]:
            raise ValueError(f"Cannot identify the configured {service} service.")
        if service != "redis" or self.cfg["manage_redis"]:
            import pwd
            owner = pwd.getpwuid(os.getuid()).pw_name
            if self.cfg["units"][service]["scope"] == "system" and data.get("User") not in (owner, str(os.getuid())):
                raise ValueError(f"The {service} unit must run as the installation owner.")
        return data

    def preflight(self):
        for name in install.SERVICES:
            self.properties(name)
        install.owned(self.cfg["addon_config"])
        if not Path(self.cfg["addon_python"]).is_file() or not os.access(self.cfg["addon_python"], os.X_OK):
            raise ValueError("Select the Python executable from the installed Addon service.")
        # This environment file is the agreed interface with the game launcher.
        install.owned(self.cfg["game_env"])
        install.owned(self.cfg["game_home"], directory=True)
        data = self.properties("nwserver")
        if not re.search(r"(?:^|\s)" + re.escape(self.cfg["game_env"]) + r" \(ignore_errors=(?:yes|no)\)", data.get("EnvironmentFiles", "")):
            raise ValueError("The game unit must load the configured game_env through EnvironmentFile=. See docs/NATIVE.md.")
        addon = self.properties("roleweaver")
        if not re.search(r'(?:^|[\s"])' + re.escape(self.cfg["addon_config"]) + r'(?:[\s";}]|$)', addon.get("ExecStart", "")):
            raise ValueError("The selected Addon unit must identify its config.json in ExecStart.")
        if self.probe("from roleweaver.dashboard_auth import probe_headers, DashboardAuth, set_password\nprint('ready')") != "ready":
            raise ValueError("The selected Addon interpreter cannot load its administration interfaces.")
        if data["ActiveState"] == "active":
            self.verify_game({"module": ("", "", "-module"), "home": ("", "", "-userdirectory")},
                             {"module": self.cfg["module"], "home": self.cfg["game_home"]})

    def state(self, service):
        p = self.properties(service)
        status = {"active": "running", "activating": "restarting", "failed": "dead", "inactive": "exited"}.get(p["ActiveState"], "unknown")
        # systemd's monotonic start avoids locale-dependent timestamp parsing.
        boot = next(int(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines() if line.startswith("btime "))
        started_at = boot + int(p.get("ExecMainStartTimestampMonotonic") or "0") / 1e6
        started = datetime.datetime.fromtimestamp(max(0, started_at), datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        ident = hashlib.sha256((p["Id"] + p.get("FragmentPath", "") + p.get("ExecMainStartTimestampMonotonic", "")).encode()).hexdigest()
        return dict(status=status, started=started, restarts=int(p.get("NRestarts") or 0), health="none",
                    id=ident, exit=int(p.get("ExecMainStatus") or 0), policy=p.get("Restart", "no"))

    def action(self, service, action):
        if action not in ("start", "stop", "restart"):
            raise ValueError("Unknown service action")
        self.properties(service)
        self.systemctl(service, action, mutate=True)

    def logs(self, since, until=None, tail=30000, timestamps=True):
        unit = self.cfg["units"]["nwserver"]
        def boundary(value):
            text = str(value)
            if re.fullmatch(r"\d+(?:\.\d+)?", text):
                return "@" + text
            return text.replace("T", " ").replace("Z", " UTC")
        cmd = ["journalctl", *(["--user"] if unit["scope"] == "user" else []), "--unit", unit["name"],
               "--no-pager", "--output=json", "--lines", str(tail), "--since", boundary(since)]
        if until is not None:
            cmd.extend(["--until", boundary(until)])
        rows = []
        for line in install.run(cmd).splitlines():
            item = json.loads(line)
            message = item.get("MESSAGE")
            if not isinstance(message, str):
                continue
            stamp = datetime.datetime.fromtimestamp(int(item["__REALTIME_TIMESTAMP"]) / 1e6, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
            rows.extend((stamp + " " if timestamps else "") + part for part in message.splitlines())
        return rows

    def send_console(self, line):
        path = self.cfg.get("console_fifo")
        if not path:
            raise ValueError("Configure a dedicated NWServer console FIFO to use moderation or maintenance announcements.")
        p = Path(path)
        if p.resolve() != p or not stat.S_ISFIFO(p.stat().st_mode) or p.stat().st_uid != os.getuid() or p.stat().st_mode & 0o077:
            raise ValueError("The console must be an owner-only FIFO for this world.")
        fd = os.open(p, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            data = (line.rstrip("\n") + "\n").encode()
            if len(data) > 512 or os.write(fd, data) != len(data):
                raise ValueError("Console write was incomplete.")
        finally:
            os.close(fd)

    def probe(self, script):
        prefix = "import os\nos.environ['RW_PROBE_CONFIG']=" + repr(self.cfg["addon_config"]) + "\nos.environ['RW_PROBE_PORT']=" + repr(str(self.cfg["addon_port"])) + "\n"
        source = self.source_path()
        if source:
            prefix += "import sys\nsys.path.insert(0, " + repr(source) + ")\n"
        return install.run([self.cfg["addon_python"], "-B", "-"], payload=(prefix + script).encode(), timeout=15)

    def source_path(self):
        source = self.cfg.get("addon_pythonpath") or self.properties("roleweaver").get("WorkingDirectory", "")
        if source:
            install.check_path(source)
        return source

    def environment(self):
        # A deliberately small subset common to systemd EnvironmentFile and Compose.
        values = {}
        for line in Path(self.cfg["game_env"]).read_text().splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            match = re.fullmatch(r"([A-Z][A-Z0-9_]*)=(?:'([^']*)'|\"([^\"\\]*)\"|([^\s'\"\\]*))", line)
            if not match:
                raise ValueError("Use one NAME='value' entry per line in the native game environment file.")
            if match[1] in values:
                raise ValueError("Duplicate game environment setting.")
            values[match[1]] = next(x for x in match.groups()[1:] if x is not None)
        return values

    def validate_recovery(self, values):
        from control_protocol import require
        require("unless-stopped" not in [values[k] for k in ("game", "addon", "redis")],
                "For systemd choose Always, bounded retries, boot only, manual or existing policy.")
        require(self.cfg["manage_redis"] or values["redis"] == "inherit", "Redis is shared; retain its existing policy.")
        require(values["frequency"] == "off" or bool(self.cfg.get("console_fifo")),
                "Configure the game console FIFO before scheduling in-game maintenance announcements.")

    def policies(self, values):
        from system_control import apply_policy
        self.validate_recovery(values)
        for key, service in (("game", "nwserver"), ("addon", "roleweaver"), ("redis", "redis")):
            if service == "redis" and not self.cfg["manage_redis"]:
                continue
            self.properties(service)
            item = self.cfg["units"][service]
            if item["scope"] == "system":
                # Inheritance needs no privileged action until this installation has opted into controls.
                helper = Path("/usr/local/libexec/rwsa-" + self.cfg["project"] + "-control")
                if values[key] == "inherit" and not helper.exists():
                    continue
                install.run(["sudo", "-n", str(helper), service, "policy", values[key], values["tries"]])
            else:
                apply_policy(item["name"], "user", values[key], values["tries"], install.BASE / "native-policies",
                             Path.home() / ".config/systemd/user", self.cfg["project"])

    def verify_game(self, fields, updates):
        props = self.properties("nwserver")
        group = props.get("ControlGroup", "")
        if not group.startswith("/") or ".." in group.split("/"):
            raise ValueError("Cannot identify the game service control group.")
        candidates = []
        for f in (Path("/sys/fs/cgroup") / group.lstrip("/")).rglob("cgroup.procs"):
            candidates.extend(f.read_text().splitlines())
        for pid in set(candidates):
            try:
                proc = Path("/proc") / pid
                if proc.stat().st_uid != os.getuid() or not (proc / "exe").resolve().name.startswith("nwserver"):
                    continue
                args = (proc / "cmdline").read_bytes().decode().split("\0")
                if all(any(args[i] == fields[k][2] and args[i+1] == v for i in range(len(args)-1)) for k, v in updates.items()):
                    return
            except (OSError, UnicodeError):
                continue
        raise ValueError("NWServer did not confirm the requested settings. Check that its launcher reads the game environment file.")
