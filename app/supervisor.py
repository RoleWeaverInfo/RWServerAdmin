"""One owner process supervises web, collection and controls in either hosting mode."""
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
import deploy

def main():
    deploy.owner()
    os.umask(0o077)
    base = deploy.BASE
    cfg = deploy.read()
    stopping = False
    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    jobs = {
        "web": [str(deploy.APP / "manage.py"), "serve"],
        "collector": [str(deploy.APP / "collector.py"), "--root", cfg["root"], "--project", cfg["project"], "--metrics", str(deploy.METRICS)],
        "controller": [str(deploy.APP / "control_agent.py")],
    }
    processes = {}
    with (base / "supervisor.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        (base / "supervisor.pid").write_text(str(os.getpid()))
        try:
            while not stopping:
                for name, args in jobs.items():
                    if name not in processes or processes[name].poll() is not None:
                        path = base / (name + ".log")
                        if path.exists() and path.stat().st_size > 5 * 1024**2:
                            path.replace(path.with_suffix(".log.1"))
                        with path.open("ab") as log:
                            processes[name] = subprocess.Popen([sys.executable, "-B", *args], cwd=base,
                                env=deploy.environment(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
                snapshot = dict(checked=int(time.time()), **{key: proc.poll() is None for key, proc in processes.items()})
                temp = base / "watchdog.tmp"
                temp.write_text(json.dumps(snapshot))
                temp.replace(base / "watchdog.json")
                for _ in range(30):
                    if stopping:
                        break
                    time.sleep(0.1)
        finally:
            for proc in processes.values():
                if proc.poll() is None:
                    proc.terminate()
            for proc in processes.values():
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            (base / "supervisor.pid").unlink(missing_ok=True)

if __name__ == "__main__":
    main()
