"""Private, single-world Linux installation. No changes to the game stack."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import time
import urllib.request
import zipfile

import collector

APP = Path(__file__).resolve().parent
BASE = APP.parent
WEB = "rwserveradmin-web"
NETWORK = "rwserveradmin-private"
PORT = 18763
METRICS = BASE / "metrics"


def run(*args):
    return sp.run(
        args, check=True, stdout=sp.PIPE, stderr=sp.PIPE, text=True, timeout=75
    ).stdout.strip()


def verify(root, project):
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,62}", project):
        raise ValueError("Unexpected project name")
    for service in ("nwserver", "roleweaver", "redis"):
        if collector.inspect(root, project, service)["status"] == "unknown":
            raise ValueError(f"Cannot verify {service} Compose identity")


def dependencies():
    # This lock contains only pure Python wheels. Do not execute installers as the host account.
    wheels = list((BASE / "wheels").glob("*.whl"))
    target = BASE / "deps"
    target.mkdir(mode=0o700, exist_ok=True)
    for line in (APP / "requirements.txt").read_text().splitlines():
        if not line.strip():
            continue
        req, digest = line.split(" --hash=sha256:")
        name, version = req.split("==")
        matches = [
            f
            for f in wheels
            if f.name.lower()
            in {
                f"{name.lower()}-{version}-{tag}-none-any.whl"
                for tag in ("py3", "py2.py3")
            }
        ]
        if (
            len(matches) != 1
            or hashlib.sha256(matches[0].read_bytes()).hexdigest() != digest
        ):
            raise ValueError(f"Missing or invalid dependency {req}")
        with zipfile.ZipFile(matches[0]) as archive:
            archive.extractall(target)


def start_collector():
    import fcntl

    config = json.loads((BASE / "world.json").read_text())
    root = Path(config["root"])
    project = config["project"]
    METRICS.mkdir(mode=0o700, exist_ok=True)
    with (METRICS / "collector.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
    cmd = [
        sys.executable,
        "-B",
        str(APP / "collector.py"),
        "--root",
        str(root),
        "--project",
        project,
        "--metrics",
        str(METRICS),
    ]
    with (BASE / "collector.log").open("ab") as log:
        proc = sp.Popen(
            cmd,
            stdin=sp.DEVNULL,
            stdout=log,
            stderr=sp.STDOUT,
            start_new_session=True,
            cwd=BASE,
        )
        (BASE / "collector.pid").write_text(str(proc.pid))
    for _ in range(45):
        if proc.poll() is not None:
            raise RuntimeError("Collector failed to start")
        if (METRICS / "monitor.sqlite3").exists():
            return
        time.sleep(1)
    raise RuntimeError("No monitoring database yet")


def install(root, project, world):
    if APP.name != "app" or os.getuid() == 0:
        raise ValueError("Run from a dedicated app directory as the Docker operator")
    verify(root, project)
    if run("ss", "-H", "-ltn", "sport", "=", f":{PORT}"):
        raise RuntimeError("Dashboard port is occupied")
    if (
        WEB in run("docker", "ps", "-a", "--format", "{{.Names}}").splitlines()
        or NETWORK
        in run("docker", "network", "ls", "--format", "{{.Name}}").splitlines()
    ):
        raise RuntimeError("Dashboard already provisioned")
    if (BASE / "world.json").exists():
        raise RuntimeError("World is already configured")
    dependencies()
    data = BASE / "data"
    data.mkdir(mode=0o700, exist_ok=True)
    METRICS.mkdir(mode=0o700, exist_ok=True)
    image = run("docker", "inspect", "-f", "{{.Image}}", project + "-roleweaver-1")
    opts = [
        "--read-only",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--security-opt",
        "no-new-privileges",
        "--cap-drop=ALL",
        "--pids-limit=64",
        "--memory=384m",
        "--tmpfs",
        "/tmp:rw,nosuid,noexec,size=16m",
        "--workdir",
        "/srv/app",
        "--entrypoint",
        "python3",
        "-e",
        "PYTHONPATH=/srv/deps",
        "-e",
        "RWSA_DATA=/srv/data",
        "-e",
        "RWSA_METRICS=/srv/metrics",
        "-e",
        "RWSA_CONTAINER=1",
        "-e",
        "RWSA_WORLD=" + world,
    ]
    for source, target in (
        (APP, "app"),
        (BASE / "deps", "deps"),
        (data, "data"),
        (METRICS, "metrics"),
    ):
        opts.extend(
            [
                "--mount",
                f"type=bind,src={source},dst=/srv/{target}"
                + ("" if target == "data" else ",readonly"),
            ]
        )
    run(
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        *opts,
        image,
        "-B",
        "manage.py",
        "migrate",
        "--noinput",
    )
    run("docker", "network", "create", NETWORK)
    run(
        "docker",
        "run",
        "-d",
        "--name",
        WEB,
        "--network",
        NETWORK,
        "--restart",
        "unless-stopped",
        "--publish",
        f"127.0.0.1:{PORT}:8080",
        *opts,
        image,
        "-B",
        "manage.py",
        "serve",
    )
    if run("docker", "port", WEB, "8080/tcp") != f"127.0.0.1:{PORT}":
        run("docker", "stop", WEB)
        raise RuntimeError("Private port verification failed")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(20):
        try:
            with opener.open(f"http://127.0.0.1:{PORT}/login/", timeout=3) as resp:
                if resp.status == 200 and b"Sign in" in resp.read():
                    break
        except OSError:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Web startup failed")
    (BASE / "world.json").write_text(
        json.dumps({"root": str(root), "project": project})
    )
    start_collector()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    init = sub.add_parser("install")
    init.add_argument("--root", type=Path, required=True)
    init.add_argument("--project", required=True)
    init.add_argument("--world", required=True)
    sub.add_parser("monitor")
    args = parser.parse_args()
    if args.cmd == "install":
        install(args.root.resolve(strict=True), args.project, args.world)
    else:
        start_collector()
        if (BASE / "rw-admin.sha256").is_file():
            import control_start

            control_start.start()


if __name__ == "__main__":
    main()
