#!/usr/bin/python3 -I
"""Standalone, root-owned optional helper. No imports from the RWServerAdmin install."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def run(args, check=True):
    result = subprocess.run(args, capture_output=True, text=True, timeout=90)
    if check and result.returncode:
        raise RuntimeError("System service operation failed; check service permissions and journal.")
    return result.stdout.strip()


def atomic(path, text):
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise ValueError("Refusing a linked service configuration.")
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as out:
            out.write(text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def policy_text(mode, tries):
    if mode not in ("no", "always", "bounded", "boot") or not str(tries).isdigit() or not 1 <= int(tries) <= 10:
        raise ValueError("Unsupported native restart policy.")
    restart = {"no": "no", "always": "always", "bounded": "on-failure", "boot": "no"}[mode]
    limits = f"StartLimitIntervalSec=300\nStartLimitBurst={int(tries)+1}" if mode == "bounded" else "StartLimitIntervalSec=0"
    return f"# Managed by RWServerAdmin\n[Unit]\n{limits}\n[Service]\nRestart={restart}\nRestartSec=5\n"


def apply_policy(unit, scope, mode, tries, state_dir, unit_dir, project):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,120}\.service", unit):
        raise ValueError("Invalid unit")
    command = ["/usr/bin/systemctl", *(["--user"] if scope == "user" else [])]
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = state_dir / (unit + ".json")
    folder = unit_dir / (unit + ".d")
    dest = folder / ("90-rwserveradmin-" + project + ".conf")
    if mode == "inherit" and not state.exists():
        return
    text = None if mode == "inherit" else policy_text(mode, tries)
    enabled = run([*command, "is-enabled", unit], check=False)
    if enabled not in ("enabled", "disabled", "linked", "static", "indirect"):
        raise ValueError("Masked or unusual service enablement needs manual review.")
    if mode != "inherit" and enabled in ("static", "indirect"):
        raise ValueError("Static or indirect services retain their existing policy; review them with the host owner.")
    fragment = run([*command, "show", unit, "--property=FragmentPath", "--value"])
    def enablement(value):
        if value not in ("enabled", "disabled", "linked"):
            raise ValueError("Cannot automatically restore this enablement state.")
        run([*command, "enable" if value == "enabled" else "disable", unit])
        # disable also removes links to units stored outside the lookup directories.
        if value != "enabled" and fragment.startswith("/") and Path(fragment).parent != unit_dir:
            run([*command, "link", fragment])
    previous = dest.read_text() if dest.exists() else None
    original = json.loads(state.read_text()) if state.exists() else {"enabled": enabled}
    if not state.exists():
        if previous is not None:
            raise ValueError("A service override with this name already exists.")
        atomic(state, json.dumps(original))
    desired_enabled = original["enabled"] if mode == "inherit" else ("enabled" if mode in ("always", "boot") else "disabled")
    if text == previous and enabled == desired_enabled:
        if mode == "inherit":
            state.unlink(missing_ok=True)
        return
    folder.mkdir(mode=0o755, parents=True, exist_ok=True)
    try:
        if text is None:
            if previous is not None and not previous.startswith("# Managed by RWServerAdmin\n"):
                raise ValueError("Service override was replaced externally.")
            dest.unlink(missing_ok=True)
        else:
            atomic(dest, text)
            dest.chmod(0o644)
        run([*command, "daemon-reload"])
        if enabled != desired_enabled:
            enablement(desired_enabled)
        if mode == "inherit":
            state.unlink()
    except Exception:
        if previous is None:
            dest.unlink(missing_ok=True)
        else:
            atomic(dest, previous)
        run([*command, "daemon-reload"], check=False)
        if enabled in ("enabled", "disabled", "linked"):
            try:
                enablement(enabled)
            except RuntimeError:
                pass
        raise


def main():
    import fcntl
    os.umask(0o077)
    if os.getuid() != 0:
        raise ValueError("This installed helper is invoked through sudo.")
    match = re.fullmatch(r"rwsa-([a-z0-9][a-z0-9_-]{0,48})-control", Path(__file__).name)
    if not match:
        raise ValueError("Unexpected helper name")
    project = match[1]
    config = Path("/etc/rwserveradmin") / (project + ".json")
    if config.resolve() != config or config.stat().st_uid != 0 or config.stat().st_mode & 0o022:
        raise ValueError("Control configuration must be root-owned and private.")
    cfg = json.loads(config.read_text())
    args = sys.argv[1:]
    if len(args) not in (2, 4) or args[0] not in cfg["units"]:
        raise ValueError("Unknown service operation")
    service, action = args[:2]
    unit = cfg["units"][service]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,120}\.service", unit):
        raise ValueError("Invalid service")
    if os.environ.get("SUDO_UID") != str(cfg["uid"]):
        raise ValueError("Wrong world owner")
    details = run(["/usr/bin/systemctl", "show", unit, "--property=User,FragmentPath,DropInPaths"])
    props = dict(line.split("=", 1) for line in details.splitlines() if "=" in line)
    if props.get("User") not in (cfg["user"], str(cfg["uid"])):
        raise ValueError("Service ownership changed")
    # A privileged reload must never load a unit file that the invoking account can replace.
    sources = [props.get("FragmentPath", ""), *props.get("DropInPaths", "").split()]
    for source in sources:
        if not source.startswith("/"):
            raise ValueError("Cannot verify system service configuration")
        path = Path(source).resolve(strict=True)
        for part in (path, *path.parents):
            info = part.stat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError("System service configuration must be controlled by root")
    state = Path("/var/lib/rwserveradmin") / project
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if action in ("start", "stop", "restart") and len(args) == 2:
            run(["/usr/bin/systemctl", action, unit])
        elif action == "policy" and len(args) == 4:
            apply_policy(unit, "system", args[2], args[3], state, Path("/etc/systemd/system"), project)
        else:
            raise ValueError("Unknown service operation")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
