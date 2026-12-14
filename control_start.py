"""Called by deploy.py when the host owner enables controls."""

import fcntl
import subprocess
import sys
import time
from pathlib import Path
import control_protocol


def start():
    base = Path(__file__).resolve().parent.parent
    if not (base / "rw-admin.sha256").is_file():
        return
    with (base / "control.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
    with (base / "control.log").open("ab") as log:
        proc = subprocess.Popen(
            [sys.executable, "-B", str(base / "app" / "control_agent.py")],
            cwd=base,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        (base / "control.pid").write_text(str(proc.pid))
    for _ in range(60):
        if proc.poll() is not None:
            raise RuntimeError(
                "Controller startup failed. Check the approved rw-admin script and project."
            )
        if (base / "metrics" / "controls.sock").is_socket():
            try:
                if control_protocol.request(base / "metrics", {"action": "status"}).get(
                    "revision"
                ):
                    return
            except OSError:
                pass
        time.sleep(0.5)
    raise RuntimeError("Controller did not become ready")
