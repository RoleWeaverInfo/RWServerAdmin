"""Owner-side adapter to an explicitly approved rw-admin installation."""

import hashlib
import moderation
import recovery
import json
import os
from pathlib import Path
import socketserver
import stat
import threading
import time
from types import SimpleNamespace

from control_protocol import (
    ACTIONS,
    MODERATION,
    FIELDS,
    LIMIT,
    Refused,
    encode,
    receive,
    require,
    validate,
)


def trusted_script(root, project, digest, path=None):
    path = Path(path) if path is not None else root / "rw-admin"
    require(root.resolve() == root and root.stat().st_uid == os.getuid())
    require(
        path.resolve() == path and path.is_file() and path.stat().st_uid == os.getuid()
    )
    require(not path.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH))
    source = path.read_bytes()
    require(
        hashlib.sha256(source).hexdigest() == digest,
        "The approved rw-admin script has changed.",
    )
    # Load the reviewed functions without running its interactive CLI.
    module = {"__name__": "rw_admin", "__file__": str(path)}
    exec(compile(source, str(path), "exec"), module)
    admin = SimpleNamespace(**module)
    require(
        admin.ROOT == root
        and admin.PROJECT == project
        and set(admin.DISPLAY) == FIELDS,
        "The administrator console belongs to another installation.",
    )
    return admin


def snapshot(admin):
    env = admin.config()[admin.GAME]["environment"]
    # Never include passwords, the environment, the command line, or their digests.
    fields = {key: str(env[admin.FIELDS[key][0]]) for key in sorted(FIELDS)}
    services = {
        key: admin.state(name)[0]
        for key, name in (
            ("game", admin.GAME),
            ("addon", admin.ADDON),
            ("redis", admin.REDIS),
        )
    }
    public = {"settings": fields, "services": services}
    return dict(
        public,
        revision=hashlib.sha256(encode(public)).hexdigest(),
        checked=int(time.time()),
    )


def dispatch(admin, req, progress, identify=lambda account: None):
    validate(req)
    admin.preflight()
    with admin.lock():
        current = snapshot(admin)
        require(
            current["revision"] == req["revision"],
            "Settings or services changed. Reload and review before trying again.",
        )
        action, target, values = req["action"], req["target"], req["changes"]
        if action in MODERATION:
            return moderation.execute(admin, req, progress, identify)
        if action in ACTIONS:
            services = admin.TARGETS[target]
            if action != "start":
                progress("Stopping services")
                admin.stop(services)
            if action != "stop":
                progress("Starting services and checking health")
                admin.start(services)
        elif action == "backup":
            progress("Backing up, restoring services and checking archive")
            admin.backup()
        else:
            if action == "settings":
                fields = current["settings"]
                require(
                    any(fields[k] != v for k, v in values.items()),
                    "Settings already match.",
                )
                require(
                    int(values.get("min", fields["min"]))
                    <= int(values.get("max", fields["max"])),
                    "Minimum level cannot exceed maximum level.",
                )
            try:
                admin.validate(values, admin.config()[admin.GAME]["environment"])
            except admin.Problem:
                raise Refused(
                    "Invalid settings. Check level limits and use different player and DM passwords."
                ) from None
            progress("Saving a private backup and applying changes")
            admin.apply_settings(values)


class Controller:
    def __init__(self, admin, folder):
        self.admin = admin
        self.path = folder / "control-history.json"
        self.mutex = threading.Lock()
        self.current = None
        self.history = json.loads(self.path.read_text()) if self.path.exists() else []
        if self.history and self.history[0]["state"] == "running":
            self.history[0].update(
                state="unknown",
                message="Controller interrupted. Verify service status before retrying.",
            )
            self.persist()
        self.busy = False
        self.refresh()

    def persist(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(encode(self.history))
        tmp.replace(self.path)

    def refresh(self):
        self.current = snapshot(self.admin)

    def status(self):
        with self.mutex:
            if not self.busy and (
                not self.current or time.time() - self.current["checked"] > 12
            ):
                self.refresh()
            return {
                **(self.current or {}),
                "busy": self.busy,
                "history": [row.copy() for row in self.history[:15]],
            }

    def player_status(self, include_bans):
        with self.mutex:
            result = {
                "busy": self.busy,
                "history": [
                    row.copy() for row in self.history if row["action"] in MODERATION
                ][:30],
            }
            if include_bans and not self.busy:
                result["bans"] = moderation.list_accounts(self.admin)
            return result

    def submit(self, req):
        validate(req)
        with self.mutex:
            require(not self.busy, "A server operation is already running.")
            require(
                not any(row["id"] == req["id"] for row in self.history),
                "This operation has already been submitted.",
            )
            require(
                self.current and req["revision"] == self.current["revision"],
                "Server state changed. Reload and review.",
            )
            job = {k: req[k] for k in ("id", "action", "target", "actor")}
            job.update(
                fields=sorted(req["changes"]),
                started=int(time.time()),
                state="running",
                message="Checking server and settings",
            )
            self.history = [job, *self.history[:99]]
            self.persist()
            self.busy = True
            threading.Thread(target=self.execute, args=(req, job), daemon=False).start()
            return {"accepted": job["id"]}

    def execute(self, req, job):
        def progress(message):
            with self.mutex:
                job["message"] = message

        state, message = "done", "Completed"
        try:

            def identify(account):
                with self.mutex:
                    job["account"] = account

            dispatch(self.admin, req, progress, identify)
            if req["action"] == "backup":
                message = "Private backup verified"
            if req["action"] == "settings" or (
                req["action"] == "password" and req["target"] != "dashboard"
            ):
                if self.current["services"]["game"] != "running":
                    message = "Saved for the next game start"
        except Refused as exc:
            state, message = "declined", str(exc)
        except self.admin.Problem as exc:
            state, message = (
                "failed",
                "rw-admin reported a failure. Check service health and settings before retrying.",
            )
            if str(exc).startswith("Another admin session"):
                state, message = (
                    "declined",
                    "Close the active rw-admin terminal menu and try again.",
                )
        except Exception:
            state, message = (
                "failed",
                "Operation failed. Check the server before retrying.",
            )
        finally:
            req["changes"].clear()
            with self.mutex:
                job.update(state=state, message=message, finished=int(time.time()))
                self.busy = False
                try:
                    self.refresh()
                except Exception:
                    self.current = None
                self.persist()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(3)
        try:
            msg = receive(self.rfile, LIMIT)
            controller = self.server.controller
            if isinstance(msg, dict) and msg.get("action") == "recovery":
                result = controller.recovery.handle(msg)
            elif msg in ({"action": "players"}, {"action": "bans"}):
                result = controller.player_status(msg["action"] == "bans")
            else:
                result = (
                    controller.status()
                    if msg == {"action": "status"}
                    else controller.submit(msg)
                )
        except Refused as exc:
            result = {"error": str(exc)}
        except Exception:
            result = {
                "error": "Host controls unavailable. Check rw-admin and the selected deployment."
            }
        self.wfile.write(encode(result))


class LocalServer(getattr(socketserver, "UnixStreamServer", object)):
    def handle_error(self, *_):
        # Do not put request content in logs.
        print("Control connection ended", flush=True)


def main():
    import fcntl

    os.umask(0o077)
    base = Path(__file__).resolve().parent.parent
    cfg = json.loads((base / "world.json").read_text())
    pin = (base / "rw-admin.sha256").read_text().strip()
    admin = trusted_script(Path(cfg["root"]), cfg["project"], pin, base / "helpers" / "rw-admin")
    path = base / "metrics" / "controls.sock"
    with (base / "control.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        admin.preflight()
        ctrl = Controller(admin, base)
        if path.is_socket():
            path.unlink()
        with LocalServer(str(path), Handler) as server:
            server.controller = ctrl
            recovery.start(ctrl, base)
            path.chmod(0o600)
            server.serve_forever()


if __name__ == "__main__":
    main()
