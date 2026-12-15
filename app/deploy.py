"""Owner-only process setup for the standalone distribution."""
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import zipfile
from installation import BASE, read, owned

APP = BASE / "app"
METRICS = BASE / "metrics"

def dependencies():
    target = BASE / "deps"
    target.mkdir(mode=0o700, exist_ok=True)
    for line in (APP / "requirements.txt").read_text().splitlines():
        if not line.strip():
            continue
        req, digest = line.split(" --hash=sha256:")
        name, version = req.split("==")
        matches = [p for p in (BASE / "wheels").glob("*.whl") if p.name.lower() in
                   {f"{name.lower()}-{version}-{tag}-none-any.whl" for tag in ("py3", "py2.py3")}]
        if len(matches) != 1 or hashlib.sha256(matches[0].read_bytes()).hexdigest() != digest:
            raise ValueError(f"Missing or invalid bundled wheel: {req}")
        with zipfile.ZipFile(matches[0]) as archive:
            for item in archive.infolist():
                path = target / item.filename
                if target.resolve() not in path.resolve().parents or "\\" in item.filename or (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Invalid wheel entry")
            archive.extractall(target)

def owner():
    if sys.platform != "linux" or sys.version_info < (3, 11):
        raise ValueError("Install on Linux with Python 3.11 or newer.")
    if os.getuid() == 0:
        raise ValueError("Run as the normal world owner. The service/HTTPS commands request sudo only when needed.")
    owned(BASE, directory=True)

def environment():
    env = dict(os.environ, RWSA_DATA=str(BASE / "data"), RWSA_METRICS=str(METRICS),
               PYTHONPATH=str(BASE / "deps"), PYTHONUNBUFFERED="1")
    if hasattr(os, "getuid"):
        env.setdefault("XDG_RUNTIME_DIR", "/run/user/" + str(os.getuid()))
        env.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=" + env["XDG_RUNTIME_DIR"] + "/bus")
    return env

def manage(*args, capture=False):
    return subprocess.run([sys.executable, "-B", str(APP / "manage.py"), *args], cwd=BASE,
                          env=environment(), check=True, capture_output=capture, text=True)

def supervisor_pid():
    try:
        pid = int((BASE / "supervisor.pid").read_text())
        proc = Path("/proc") / str(pid)
        args = (proc / "cmdline").read_bytes().split(b"\0")
        if proc.stat().st_uid == os.getuid() and str(APP / "supervisor.py").encode() in args:
            return pid
    except (ValueError, OSError):
        pass
    return None

def start_collector():
    start()

def start():
    owner()
    if supervisor_pid():
        return
    with (BASE / "supervisor.log").open("ab") as log:
        process = subprocess.Popen([sys.executable, "-B", str(APP / "supervisor.py")], cwd=BASE,
            env=environment(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(30):
        if supervisor_pid():
            return
        if process.poll() is not None:
            raise RuntimeError("Host supervisor could not start. See supervisor.log.")
        time.sleep(0.1)
    raise RuntimeError("Host supervisor did not become ready.")

def ensure_idle():
    if supervisor_pid():
        import control_protocol
        try:
            status = control_protocol.request(METRICS, {"action": "status"})
            if status.get("busy"):
                raise RuntimeError("Wait for the current server operation to finish before stopping RWServerAdmin.")
        except OSError:
            pass

def stop():
    pid = supervisor_pid()
    if pid:
        ensure_idle()
        os.kill(pid, signal.SIGTERM)
        for _ in range(100):
            if not supervisor_pid():
                return
            time.sleep(0.1)
        raise RuntimeError("Supervisor is still stopping. Check status before continuing.")

if __name__ == "__main__":
    if sys.argv[1:] == ["monitor"]:
        start()
    else:
        raise SystemExit("Use ./rwsa setup, start, stop or check.")
