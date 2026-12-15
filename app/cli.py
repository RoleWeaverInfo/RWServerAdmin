"""Standalone Linux installer and host management entry point."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import deploy
import hosting
import installation as install


def ask(label, default=""):
    return input(label + (f" [{default}]" if default else "") + ": ").strip() or default


def wizard():
    print("RWServerAdmin: attach to an existing world. Game services are not restarted during setup.")
    backend = ask("Service manager (compose/systemd)", "compose")
    world = ask("Server display name", "My Persistent World")
    project = ask("World ID / Compose project name", "myworld")
    root = ask("World / Compose working directory", str(Path.home() / project))
    cfg = dict(version=1, backend=backend, world=world, project=project, root=root,
               port=int(ask("RWServerAdmin private port", "18763")), addon_port=int(ask("Addon dashboard port", "8743")),
               module=ask("Module name (without .mod)"),
               game_home=ask("NWN server home / userdirectory", root + "/data/nwn"),
               addon_config=ask("Addon config.json on the host", root + "/data/roleweaver/config.json"),
               game_env=ask("Game environment file used by the launcher", root + "/runtime.env"),
               manage_redis=ask("Is this Redis dedicated to this world, and owned by this account? (yes/no)", "no") == "yes",
               hostname="", backup_paths=[])
    if backend == "compose":
        cfg["compose_file"] = ask("Compose file", root + "/compose.yaml")
        cfg["services"] = {key: ask(key + " Compose service", key) for key in install.SERVICES}
        cfg["addon_container_config"] = ask("Addon config path inside its container", "/data/config.json")
        cfg["game_container_home"] = ask("NWN home path inside its container", "/nwn/home")
    elif backend == "systemd":
        print("Native game settings use the EnvironmentFile interface documented in docs/NATIVE.md.")
        cfg["addon_python"] = ask("Existing Addon Python interpreter (its virtual environment)")
        cfg["addon_pythonpath"] = ask("Addon source directory, if its service sets PYTHONPATH (optional)")
        cfg["console_fifo"] = ask("Dedicated game-console FIFO (optional; required for moderation and announcements)")
        cfg["units"] = {}
        for key, default in (("nwserver", "nwn-" + project), ("roleweaver", "roleweaver-" + project), ("redis", "redis-server")):
            cfg["units"][key] = dict(name=ask(key + " unit", default + ".service"), scope=ask(key + " scope (user/system)", "system" if key == "redis" else "user"))
    while True:
        extra = ask("Additional directory/file to include in backups (blank to finish)")
        if not extra:
            break
        cfg["backup_paths"].append(extra)
    return install.validate(cfg)


def admin():
    from control_agent import trusted_script
    cfg = install.validate(install.read())
    digest = (install.BASE / "rw-admin.sha256").read_text().strip()
    return trusted_script(Path(cfg["root"]), cfg["project"], digest, install.BASE / "helpers/rw-admin")


def connect(cfg, target="user@your-server"):
    port = cfg["port"]
    if cfg.get("hostname"):
        print("Open https://" + cfg["hostname"] + "/")
    else:
        print("On your own computer, run and leave open:")
        print(f"ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:{port}:127.0.0.1:{port} {target}")
        print(f"Then open http://127.0.0.1:{port}/")


def setup(args):
    if (install.BASE / "world.json").exists():
        raise ValueError("Already configured. Use ./rwsa check, start, account or service.")
    cfg = install.validate(json.loads(args.config.read_text()) if args.config else wizard())
    if len(os.fsencode(str(install.BASE / "metrics/controls.sock"))) >= 104:
        raise ValueError("Use a shorter installation directory so the local control socket fits Linux's path limit.")
    if cfg.get("hostname"):
        raise ValueError("Start with private hosting. Use ./rwsa https to configure public HTTPS after account setup.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", cfg["port"]))
    deploy.dependencies()
    for name in ("data", "metrics"):
        (install.BASE / name).mkdir(mode=0o700, exist_ok=True)
    script = install.BASE / "helpers/rw-admin"
    script.chmod(0o700)
    (install.BASE / "rw-admin.sha256").write_text(hashlib.sha256(script.read_bytes()).hexdigest() + "\n")
    install.save(cfg)
    try:
        admin().preflight()
        deploy.manage("migrate", "--noinput")
        deploy.manage("check")
    except Exception:
        # No game service has been changed. Preserve dependencies/data for a retry.
        (install.BASE / "world.json").unlink()
        raise
    print("World connection checked. rw-admin helpers installed.")
    if not args.skip_account:
        deploy.manage("bootstrap")
    if args.startup != "manual":
        hosting.install_service(args.startup, cfg)
    else:
        deploy.start()
    for attempt in range(30):
        try:
            check(cfg, report=False)
            break
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            if attempt == 29:
                raise RuntimeError("Installation is saved, but readiness checks failed. Run ./rwsa check and review web.log, collector.log and controller.log.") from None
            time.sleep(1)
    connect(cfg)
    print("Use ./rwsa check to verify web, collector and controller readiness.")


def check(cfg, report=True):
    admin().preflight()
    if report:
        print("Selected world, service identities, paths and settings: OK")
    deploy.manage("check", capture=not report)
    if not deploy.supervisor_pid():
        raise RuntimeError("RWServerAdmin is stopped. Run ./rwsa start.")
    import control_protocol
    status = control_protocol.request(install.BASE / "metrics", {"action": "status"})
    if not status.get("revision"):
        raise RuntimeError("Controller is not ready. Check controller.log.")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(f"http://127.0.0.1:{cfg['port']}/login/", headers={"X-RWSA-Proto": "https"} if cfg.get("hostname") else {})
    with opener.open(req, timeout=5) as response:
        if response.status != 200:
            raise RuntimeError("Dashboard is not ready.")
    import sqlite3
    try:
        with sqlite3.connect(install.BASE / "metrics/monitor.sqlite3") as con:
            sample = con.execute("SELECT MAX(at) FROM samples").fetchone()[0]
    except sqlite3.Error:
        raise RuntimeError("Monitoring database is not ready. Check collector.log.") from None
    if not sample or time.time() - sample > 60:
        raise RuntimeError("Collector data is stale. Check collector.log.")
    if report:
        print("Dashboard, controller and recent monitoring sample: OK")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    init = sub.add_parser("setup")
    init.add_argument("--config", type=Path)
    init.add_argument("--skip-account", action="store_true")
    init.add_argument("--startup", choices=("manual", "cron", "user", "system"), default="manual")
    for name in ("start", "stop", "restart", "check", "account", "system-controls"):
        sub.add_parser(name)
    conn = sub.add_parser("connect")
    conn.add_argument("--ssh", default="user@your-server")
    svc = sub.add_parser("service")
    svc.add_argument("--scope", choices=("cron", "user", "system"), required=True)
    web = sub.add_parser("https")
    web.add_argument("--hostname", required=True)
    web.add_argument("--certificate", required=True)
    web.add_argument("--key", required=True)
    web.add_argument("--apply", action="store_true")
    host = sub.add_parser("manage")
    host.add_argument("arguments", nargs=argparse.REMAINDER)
    console = sub.add_parser("admin")
    console.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    deploy.owner()
    if args.cmd == "setup":
        setup(args)
        return
    cfg = install.validate(install.read())
    if args.cmd in ("start", "stop", "restart"):
        hosting.lifecycle(args.cmd, cfg)
    elif args.cmd == "check":
        check(cfg)
    elif args.cmd == "connect":
        connect(cfg, args.ssh)
    elif args.cmd == "account":
        deploy.manage("bootstrap")
    elif args.cmd == "manage":
        deploy.manage(*args.arguments)
    elif args.cmd == "admin":
        subprocess.run([sys.executable, "-B", str(install.BASE / "helpers/rw-admin"), *args.arguments], check=True)
    elif args.cmd == "service":
        hosting.install_service(args.scope, cfg)
    elif args.cmd == "https":
        hosting.https(cfg, args.hostname, args.certificate, args.key, args.apply)
    elif args.cmd == "system-controls":
        hosting.install_system_controls(cfg)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print("RWServerAdmin:", str(exc), file=sys.stderr)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. Completed setup steps are retained; use ./rwsa account or start to continue.")
        sys.exit(130)
