"""Owner-only bootstrap for the collector and controller, independent of SSH."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

import deploy

BASE = deploy.BASE
BEGIN = "# BEGIN RWServerAdmin private monitor"
END = "# END RWServerAdmin private monitor"


def edit_table(table, command):
    lines = table.splitlines(keepends=True)
    markers = [i for i, line in enumerate(lines) if line.rstrip("\r\n") in (BEGIN, END)]
    if markers:
        if (
            len(markers) != 2
            or lines[markers[0]].strip() != BEGIN
            or markers[1] - markers[0] != 3
            or any(
                "watchdog.py" not in line for line in lines[markers[0] + 1 : markers[1]]
            )
        ):
            raise ValueError("Review the existing RWServerAdmin cron block first.")
        del lines[markers[0] : markers[1] + 1]
    result = "".join(lines)
    if command:
        if result and not result.endswith("\n"):
            result += "\n"
        result += f"{BEGIN}\n@reboot {command}\n* * * * * {command}\n{END}\n"
    return result


def crontab(*args, data=None):
    p = subprocess.run(
        ["crontab", *args],
        input=data,
        capture_output=True,
        text=True,
        timeout=10,
        env=dict(os.environ, LC_ALL="C"),
    )
    if p.returncode:
        if args == ("-l",) and p.returncode == 1 and "no crontab for" in p.stderr:
            return ""
        raise RuntimeError("Cannot manage this account's crontab.")
    return p.stdout


def configure(enable):
    command = None
    if enable:
        path = Path(__file__).resolve()
        if any(re.search(r"[%\r\n]", x) for x in [sys.executable, str(path)]):
            raise ValueError("Unsupported cron path.")
        command = (
            "umask 077 && PATH=/usr/local/bin:/usr/bin:/bin "
            + shlex.join([sys.executable, "-B", str(path), "check"])
            + " >/dev/null 2>&1"
        )
    existing = crontab("-l")
    updated = edit_table(existing, command)
    if updated == existing:
        return
    with (BASE / f"crontab-{time.time_ns()}.bak").open("x") as backup:
        backup.write(existing)
    if crontab("-l") != existing:
        raise RuntimeError("Crontab changed. Try again.")
    crontab("-", data=updated)
    if crontab("-l") != updated:
        raise RuntimeError("Verify your user crontab.")


def check():
    import control_start

    result = {"checked": int(time.time())}
    for name, start in (
        ("collector", deploy.start_collector),
        ("controller", control_start.start),
    ):
        try:
            start()
            result[name] = True
        except Exception:
            result[name] = False
    temp = BASE / "watchdog.tmp"
    temp.write_text(json.dumps(result))
    temp.replace(BASE / "watchdog.json")
    if not all(result.values()):
        raise RuntimeError("Check the collector and controller logs.")


def main():
    import fcntl

    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("enable", "disable", "check"))
    args = parser.parse_args()
    if (
        not os.getuid()
        or BASE.stat().st_uid != os.getuid()
        or not (BASE / "world.json").is_file()
        or not (BASE / "rw-admin.sha256").is_file()
    ):
        raise ValueError("Run as the configured dashboard owner with controls enabled.")
    with (BASE / "watchdog.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if args.action == "check":
                return
            raise
        if args.action != "check":
            configure(args.action == "enable")
        if args.action != "disable":
            check()


if __name__ == "__main__":
    main()
