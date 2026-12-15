"""Host-only recovery worker. Docker owns crash retries. No browser-supplied commands."""

import copy
import http.client
import json
import os
from pathlib import Path
import re
import threading
import tempfile
import time
import uuid

from control_protocol import require
from recovery_rules import (
    DEFAULT,
    LABELS,
    TARGETS,
    WARNINGS,
    upcoming,
    policy,
    validate,
    HOOK,
)

# Use the typed Docker field. The JSON alias Id forces a raw-map fallback
# where containers without a Health entry can fail template evaluation.
FORMAT = (
    '{{.ID}}|{{index .Config.Labels "com.docker.compose.project"}}|'
    '{{index .Config.Labels "com.docker.compose.project.working_dir"}}|'
    '{{index .Config.Labels "com.docker.compose.project.config_files"}}|'
    '{{index .Config.Labels "com.docker.compose.service"}}|'
    "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|"
    "{{.State.StartedAt}}|{{.RestartCount}}|{{.State.ExitCode}}|"
    "{{.HostConfig.RestartPolicy.Name}}|{{.HostConfig.RestartPolicy.MaximumRetryCount}}"
)


def inspect(admin, names):
    if getattr(admin, "NATIVE", None):
        return {key: admin.NATIVE.state(service) for key, service in names.items()}
    data = admin.run(
        [
            "docker",
            "inspect",
            "--format",
            FORMAT,
            *(admin.container(n) for n in names.values()),
        ],
        timeout=8,
    )
    rows = data.splitlines()
    require(len(rows) == len(names))
    result = {}
    for (key, service), row in zip(names.items(), rows):
        (
            ident,
            proj,
            root,
            file,
            name,
            status,
            health,
            started,
            count,
            exit_code,
            mode,
            retries,
        ) = row.split("|")
        require(
            (proj, root, file, name)
            == (admin.PROJECT, str(admin.ROOT), str(admin.COMPOSE), getattr(admin, "CFG", {}).get("services", {}).get(service, service))
        )
        require(re.fullmatch("[a-f0-9]{64}", ident))
        require(
            mode in ("no", "always", "unless-stopped", "on-failure")
            and retries.isdecimal()
        )
        actual = mode + (":" + retries if mode == "on-failure" and int(retries) else "")
        result[key] = dict(
            id=ident,
            status=status,
            health=health,
            started=started,
            restarts=int(count),
            exit=int(exit_code),
            policy=actual,
        )
    return result


def save(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def notify(url, text):
    require(HOOK.fullmatch(url))
    # Fixed origin, no redirects. Never include user, account or world data.
    conn = http.client.HTTPSConnection("discord.com", timeout=5)
    try:
        conn.request(
            "POST",
            url.removeprefix("https://discord.com"),
            json.dumps(
                {
                    "content": "RWServerAdmin · " + text,
                    "allowed_mentions": {"parse": []},
                }
            ),
            {"Content-Type": "application/json", "User-Agent": "RWServerAdmin"},
        )
        return 200 <= conn.getresponse().status < 300
    finally:
        conn.close()


class Recovery:
    def __init__(self, controller, base, boot_id):
        self.control = controller
        self.admin = a = controller.admin
        self.names = {"game": a.GAME, "addon": a.ADDON, "redis": a.REDIS}
        self.path = base / "recovery.json"
        self.lock = threading.RLock()
        self.boot_id = boot_id
        self.busy = False
        self.checked = 0
        self.failed = False
        self.states = {}
        self.last_notice = -60
        self.delivery_failed = False
        self.data = dict(
            revision=uuid.uuid4().hex,
            values=DEFAULT.copy(),
            baseline={},
            done=None,
            skip=None,
            boot=boot_id,
            warning={},
            events=[],
            webhook="",
        )
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text()))
        else:
            save(self.path, self.data)

    def event(self, text, level="info", actor="", alert=False):
        with self.lock:
            d = self.data
            d["events"] = [
                dict(at=int(time.time()), message=text, level=level, actor=actor),
                *d["events"][:99],
            ]
            save(self.path, d)
            if alert and d["webhook"] and time.monotonic() - self.last_notice >= 60:
                self.last_notice = time.monotonic()
                threading.Thread(
                    target=self.send, args=(d["webhook"], text), daemon=True
                ).start()

    def send(self, url, text):
        try:
            if notify(url, text):
                return
        except Exception:
            pass
        with self.lock:
            self.delivery_failed = True

    def status(self):
        with self.lock:
            d = self.data
            try:
                watch = json.loads((self.path.parent / "watchdog.json").read_text())
            except (OSError, ValueError):
                watch = {}
            return dict(
                values=d["values"].copy(),
                revision=d["revision"],
                alerts=bool(d["webhook"]),
                next=upcoming(d["values"], time.time(), d["done"]),
                skip=d["skip"],
                services={
                    k: {
                        field: info[field]
                        for field in ("status", "health", "restarts", "policy", "exit")
                    }
                    for k, info in self.states.items()
                },
                busy=self.busy,
                checked=self.checked,
                failed=self.failed,
                watchdog=watch,
                events=d["events"][:35],
                countdown=d["warning"].get("stage"),
            )

    def handle(self, msg):
        if msg == {"action": "recovery"}:
            return self.status()
        validate(msg)
        with self.lock:
            require(not self.busy, "A recovery operation is in progress.")
            d = self.data
            require(
                msg["revision"] == d["revision"],
                "Recovery settings changed. Reload and review them.",
            )
            op = msg["op"]
            values = msg["values"]
            before = copy.deepcopy(d)
            if op == "save":
                if getattr(self.admin, "NATIVE", None):
                    self.admin.NATIVE.validate_recovery(values)
                if getattr(self.admin, "CFG", {}).get("manage_redis") is False:
                    require(values["redis"] == "inherit", "Redis is shared; retain its existing policy.")
                require(values != d["values"], "No changes to save.")
                if any(
                    values[k] != d["values"][k]
                    for k in DEFAULT
                    if k not in (*LABELS, "tries")
                ):
                    d.update(skip=None, warning={})
                d["values"] = values.copy()
                text = "Saved startup and restart rules. Checking service policies."
            elif op == "alerts":
                d["webhook"] = values["webhook"]
                text = (
                    "Discord alerts enabled."
                    if d["webhook"]
                    else "Discord alerts disabled."
                )
            else:
                stamp = upcoming(d["values"], time.time(), d["done"])
                require(
                    stamp and str(stamp) == msg.get("slot", ""),
                    "The next restart changed. Refresh first.",
                )
                require(
                    (d["skip"] == stamp) == (op == "resume"),
                    "Schedule already changed.",
                )
                d.update(skip=stamp if op == "skip" else None, warning={})
                text = (
                    "Next restart skipped."
                    if op == "skip"
                    else "Next restart restored."
                )
            d["revision"] = uuid.uuid4().hex
            try:
                self.event(text, actor=msg["actor"])
            except Exception:
                self.data = before
                raise
            return self.status()

    def sample(self, states, now):
        with self.lock:
            if self.delivery_failed:
                self.event(
                    "Discord delivery failed. Check the webhook and network.", "warning"
                )
                self.delivery_failed = False
            old = self.states
            self.states = states
            self.checked = now
            for key, info in states.items():
                prev = old.get(key, {})
                label = LABELS[key]
                if prev.get("id") == info["id"] and prev["restarts"] < info["restarts"]:
                    self.event(
                        f"{label} · Docker restart count reached {info['restarts']}.",
                        "warning",
                        alert=True,
                    )
                if (
                    info["status"] in ("exited", "dead")
                    and info["exit"]
                    and prev.get("status") != info["status"]
                ):
                    self.event(
                        f"{label} exited with code {info['exit']}. Review Controls.",
                        "error",
                        alert=True,
                    )
                if info["health"] == "unhealthy" and prev.get("health") != "unhealthy":
                    self.event(
                        f"{label} is unhealthy. Check logs before restarting.",
                        "error",
                        alert=True,
                    )
                if (
                    (
                        prev.get("health") == "unhealthy"
                        or prev.get("status") == "restarting"
                    )
                    and info["status"] == "running"
                    and info["health"] in ("healthy", "none")
                ):
                    self.event(f"{label} is running again.", "ok")

    def policies(self, states):
        if getattr(self.admin, "NATIVE", None):
            self.admin.NATIVE.policies(self.data["values"])
            self.data["native_applied"] = {k: self.data["values"][k] for k in (*LABELS, "tries")}
            save(self.path, self.data)
            return
        d = self.data
        v = d["values"]
        for key, info in states.items():
            if v[key] == "inherit":
                desired = d["baseline"].get(key)
                if not desired:
                    continue
            else:
                if key == "redis" and getattr(self.admin, "CFG", {}).get("manage_redis") is False:
                    continue
                desired = policy(v[key], v["tries"])
                if key not in d["baseline"]:
                    d["baseline"][key] = info["policy"]
                    save(self.path, d)
            if desired != info["policy"]:
                require(
                    re.fullmatch(
                        r"(no|always|unless-stopped|on-failure(:[0-9]+)?)", desired
                    )
                )
                self.admin.run(
                    ["docker", "update", "--restart=" + desired, info["id"]], timeout=10
                )
                with self.lock:
                    info["policy"] = desired
                    self.event(f"{LABELS[key]} · restart policy set to {desired}.", "ok")
            if v[key] == "inherit":
                del d["baseline"][key]
                save(self.path, d)

    def boot(self, states):
        d = self.data
        if d["boot"] == self.boot_id:
            return
        # Consume once before starting so a worker restart cannot undo a manual stop.
        d["boot"] = self.boot_id
        save(self.path, d)
        services = [
            self.names[k]
            for k in LABELS
            if d["values"][k] == "boot" and states[k]["status"] in ("created", "exited")
        ]
        if services:
            self.event("Host reboot detected. Starting selected services.")
            try:
                self.admin.start(services)
            except Exception:
                self.event(
                    "Boot startup failed. Review service health in Controls.",
                    "error",
                    alert=True,
                )
                return
            self.event("Boot startup and health checks completed.", "ok")
        else:
            self.event("Host reboot detected. Checked service status.")

    def schedule(self, states, now):
        d = self.data
        v = d["values"]
        stamp = upcoming(v, now, d["done"])
        if stamp is None or stamp - now > WARNINGS[0]:
            if d["warning"] and d["warning"]["slot"] + 20 <= now:
                d["warning"] = {}
                self.event("Maintenance window missed. No late restart.", "warning")
            return
        if d["skip"] == stamp:
            if now >= stamp:
                d.update(done=stamp, warning={}, skip=None)
                self.event("Skipped scheduled restart as requested.")
            return
        targets = TARGETS[v["target"]]
        running = {
            k: states[k]["started"] for k in targets if states[k]["status"] == "running"
        }
        warning = d["warning"]
        left = stamp - now
        if left > 0:
            if not running:
                return
            stage = min(s for s in WARNINGS if s >= left)
            if warning.get("slot") != stamp or warning.get("running") != running:
                warning = {
                    "slot": stamp,
                    "running": running,
                    "first": now,
                    "stage": 9999,
                }
            if warning["stage"] <= stage:
                return
            if states["game"]["status"] == "running":
                what = {
                    "both": "Game and Role Weaver",
                    "game": "Game server",
                    "addon": "Role Weaver",
                }[v["target"]]
                amount = f"{(left+59)//60} min" if left >= 60 else f"{left} sec"
                line = f"say {what} restart in about {amount}. Please prepare for maintenance.\n"
                try:
                    if getattr(self.admin, "NATIVE", None):
                        self.admin.NATIVE.send_console(line)
                    else:
                        self.admin.run(
                            [
                                "docker",
                                "exec",
                                "-i",
                                states["game"]["id"],
                                "sh",
                                "-c",
                                "test -p /proc/1/fd/0 && cat > /proc/1/fd/0",
                            ],
                            payload=line.encode("ascii"),
                            timeout=5,
                        )
                except Exception:
                    d.update(done=stamp, warning={})
                    self.event(
                        "Player warning failed. Cancelled scheduled restart.",
                        "error",
                        alert=True,
                    )
                    return
            warning.update(stage=stage, last=now)
            d["warning"] = warning
            self.event(f"Restart countdown · {left} seconds remaining.")
            return
        # Persist the consumed slot before touching services. Never retry a partial stop.
        d.update(done=stamp, warning={}, skip=None)
        save(self.path, d)
        if not running:
            self.event("Scheduled services already stopped. Nothing restarted.")
            return
        if (
            warning.get("slot") != stamp
            or warning.get("running") != running
            or warning["first"] > stamp - 60
            or warning["last"] < stamp - 20
        ):
            self.event(
                "Restart skipped. Countdown incomplete or service changed.",
                "warning",
                alert=True,
            )
            return
        names = [self.names[k] for k in running]
        self.event(
            "Scheduled restart started for "
            + ", ".join(LABELS[k] for k in running)
            + "."
        )
        try:
            self.admin.stop(names)
            self.admin.start(names)
        except Exception:
            self.event(
                "Scheduled restart failed. Check for stopped services in Controls.",
                "error",
                alert=True,
            )
            return
        self.event("Scheduled restart and health checks completed.", "ok", alert=True)

    def cycle(self, now):
        started = time.monotonic()
        ctrl = self.control
        with ctrl.mutex:
            if ctrl.busy:
                return
            with self.lock:
                self.busy = True
            ctrl.busy = True
        try:
            states = inspect(self.admin, self.names)
            self.sample(states, now)
            d = self.data
            v = d["values"]
            stamp = upcoming(v, now, d["done"])
            due = stamp is not None and stamp - now <= WARNINGS[0]
            changes = any(
                (
                    k in d["baseline"]
                    if v[k] == "inherit"
                    else (
                        k not in d["baseline"]
                        or states[k]["policy"] != policy(v[k], v["tries"])
                    )
                )
                for k in LABELS
            )
            if getattr(self.admin, "NATIVE", None):
                changes = d.get("native_applied") != {k: v[k] for k in (*LABELS, "tries")}
                expected = {"no": "no", "boot": "no", "always": "always", "bounded": "on-failure"}
                changes = changes or any(v[k] in expected and states[k]["policy"] != expected[v[k]] for k in LABELS)
            if changes or d["boot"] != self.boot_id or due or d["warning"]:
                with self.admin.lock():
                    if changes or d["boot"] != self.boot_id:
                        self.admin.preflight()
                        self.policies(states)
                        self.boot(states)
                    if due and now >= stamp:
                        self.admin.preflight()
                        states = inspect(self.admin, self.names)
                    self.schedule(states, now + int(time.monotonic() - started))
            with self.lock:
                if self.failed:
                    self.event("Recovery monitoring resumed.", "ok")
                    self.failed = False
        finally:
            with ctrl.mutex:
                ctrl.busy = False
                with self.lock:
                    self.busy = False

    def run(self):
        while True:
            delay = 15
            try:
                now = int(time.time())
                self.cycle(now)
                with self.lock:
                    d = self.data
                    slot = upcoming(d["values"], now, d["done"])
                    if slot and slot - now <= 75 and slot != d["skip"]:
                        delay = 2
            except Exception:
                with self.lock:
                    if not self.failed:
                        self.failed = True
                        try:
                            self.event(
                                "Recovery check or operation failed. Verify the service manager, rw-admin and service status.",
                                "error",
                                alert=True,
                            )
                        except OSError:
                            print("Unable to write recovery history.", flush=True)
                delay = 30
            time.sleep(delay)


def start(ctrl, base):
    worker = Recovery(
        ctrl, base, Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    )
    ctrl.recovery = worker
    threading.Thread(target=worker.run, daemon=True, name="recovery").start()
