"""Single writer. Run on the Docker host, outside of the web process."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from datetime import datetime
from pathlib import Path
import player_records
import installation

DEPLOYMENT = installation.read()

def native():
    from native_backend import Native
    return Native(DEPLOYMENT)


INTERVAL = 15
TAIL = 30000
WEEK = 7 * 86400
# Only standard server lines. Never retain chat, connection keys or redirector duplicates.
LOG = re.compile(
    r"^(?P<stamp>\d{4}-\d\d-\d\dT[0-9:.]+Z) \[(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\w+\s+\d+\s+\d+:\d+:\d+(?: \d{4})?\]\s+"
    r"(?P<account>[^()\[\]\x00-\x1f]{1,100}?) \((?P<character>[^\x00-\x1f]{1,100})\) has "
    r"(?:entered the game as (?:an? )?(?P<role>player|DM|dungeon master)|(?P<leave>left the game))\.?\s*$",
    re.I,
)


EMPTY = re.compile(
    r"^(\d{4}-\d\d-\d\dT[0-9:.]+Z) \[(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\w+\s+\d+\s+\d+:\d+:\d+(?: \d{4})?\]\s+"
    r"[^()\[\]\x00-\x1f]{1,100}? left as (?:an? )?(?:player|DM|dungeon master) \(0 players? left\)\.?\s*$",
    re.I,
)


def stamp(value):
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def parse(line):
    match = LOG.fullmatch(line)
    if match is None:
        return None
    fields = match.groupdict()
    try:
        at = stamp(fields["stamp"])
    except ValueError:
        return None
    return dict(
        at=at,
        stamp=fields["stamp"],
        account=fields["account"].strip(),
        character=fields["character"].strip(),
        kind="left" if fields["leave"] else "joined",
        role=(
            "DM" if fields["role"] and fields["role"].lower() != "player" else "Player"
        ),
    )


def database(folder):
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    con = sqlite3.connect(folder / "monitor.sqlite3", timeout=5)
    con.executescript("""
       CREATE TABLE IF NOT EXISTS latest(id INTEGER PRIMARY KEY,payload TEXT);
       CREATE TABLE IF NOT EXISTS samples(at INTEGER PRIMARY KEY,players INTEGER,cpu REAL,
                                         memory REAL,heartbeat REAL,latency REAL);
       CREATE TABLE IF NOT EXISTS events(stamp TEXT PRIMARY KEY,at INTEGER,kind TEXT,account TEXT,
                                         character TEXT,role TEXT,duration INTEGER);
       CREATE INDEX IF NOT EXISTS events_at ON events(at);
       CREATE TABLE IF NOT EXISTS addresses(stamp TEXT PRIMARY KEY,at INTEGER,ip TEXT);
       CREATE INDEX IF NOT EXISTS dates_by_account ON events(account,stamp);
       CREATE TABLE IF NOT EXISTS cursor(id INTEGER PRIMARY KEY,epoch TEXT,since INTEGER,partial INTEGER);
       CREATE TABLE IF NOT EXISTS roster(account TEXT PRIMARY KEY,character TEXT,role TEXT,joined INTEGER);
    """)
    return con


def update_players(con, epoch, now, lines, truncated=False):
    cur = con.execute("SELECT epoch,since,partial FROM cursor").fetchone()
    fresh = not cur or cur[0] != epoch
    if fresh or truncated:
        con.execute("DELETE FROM roster")
    partial = bool(truncated or (not fresh and cur[2]))
    entries = list(filter(None, map(parse, lines)))
    # NWN can confirm a now empty world after an incomplete starting log.
    entries.extend(
        {"stamp": m[1], "kind": "empty", "at": stamp(m[1])}
        for row in lines
        if (m := EMPTY.fullmatch(row))
    )
    entries.sort(key=lambda e: e["stamp"])
    for e in entries:
        if e["at"] < max(stamp(epoch), now - WEEK):
            continue
        if e["kind"] == "empty":
            con.execute("DELETE FROM roster WHERE joined<=?", (e["at"],))
            partial = False
            continue
        if con.execute("SELECT 1 FROM events WHERE stamp=?", (e["stamp"],)).fetchone():
            continue
        old = con.execute(
            "SELECT character,role,joined FROM roster WHERE account=?", (e["account"],)
        ).fetchone()
        e["duration"] = None
        if e["kind"] == "joined":
            con.execute(
                "INSERT OR REPLACE INTO roster VALUES(:account,:character,:role,:at)", e
            )
        elif old and old[0] == e["character"]:
            e["duration"] = max(0, e["at"] - old[2])
            e["role"] = old[1]
            con.execute("DELETE FROM roster WHERE account=:account", e)
        else:
            partial = True
        con.execute(
            "INSERT INTO events VALUES(:stamp,:at,:kind,:account,:character,:role,:duration)",
            e,
        )
    con.execute(
        "INSERT OR REPLACE INTO cursor VALUES(1,?,?,?)", (epoch, now, int(partial))
    )
    return partial


def save(con, state):
    now = state["at"]
    rw = state.get("rw") or {}
    con.execute(
        "INSERT OR REPLACE INTO latest VALUES(1,?)",
        (json.dumps(state, allow_nan=False),),
    )
    con.execute(
        "INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?)",
        (
            now,
            state["players"],
            state["host"].get("cpu"),
            state["host"].get("memory"),
            rw.get("heartbeat"),
            rw.get("latency"),
        ),
    )
    for table in ("samples", "events"):
        con.execute(f"DELETE FROM {table} WHERE at<?", (now - WEEK,))


def command(*args, body=None, logs=False):
    if DEPLOYMENT:
        if args[0] == "logs" and DEPLOYMENT["backend"] == "systemd":
            def opt(name, default):
                return args[args.index(name)+1] if name in args else default
            return "\n".join(native().logs(opt("--since", "0"), opt("--until", None), int(opt("--tail", "30000")), "--timestamps" in args))
        if args[0] == "exec" and body and DEPLOYMENT["backend"] == "systemd":
            return native().probe(body)
        if DEPLOYMENT["backend"] == "compose":
            args = tuple(installation.container(DEPLOYMENT, key) if arg == DEPLOYMENT["project"] + "-" + key + "-1" else arg
                         for arg in args for key in [next((k for k in installation.SERVICES if arg == DEPLOYMENT["project"] + "-" + k + "-1"), "")])
            if args[0] == "exec" and body:
                prefix = "import os\nos.environ['RW_PROBE_CONFIG']=" + repr(DEPLOYMENT.get("addon_container_config", "/data/config.json")) + "\nos.environ['RW_PROBE_PORT']=" + repr(str(DEPLOYMENT["addon_port"])) + "\n"
                body = prefix + body
    proc = subprocess.run(
        ["docker", *args],
        input=body,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if logs else subprocess.PIPE,
        timeout=10,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout


def cpu_ticks():
    raw = Path("/proc/stat").read_text().splitlines()[0].split()
    values = list(map(int, raw[1:9]))
    return sum(values), values[3] + values[4]


def host(root, previous):
    total, idle = cpu_ticks()
    delta = total - previous[0]
    cpu = (
        round(max(0, min(100, 100 * (1 - (idle - previous[1]) / delta))), 1)
        if delta > 0
        else None
    )
    mem = {
        row.split(":")[0]: int(row.split()[1])
        for row in Path("/proc/meminfo").read_text().splitlines()
    }
    disk = shutil.disk_usage(root)
    return dict(
        cpu=cpu,
        memory=round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1),
        ram_gb=round(mem["MemTotal"] / 1048576, 1),
        disk=round(disk.used * 100 / disk.total, 1),
        free_gb=round(disk.free / 2**30, 1),
        load=round(os.getloadavg()[0], 2),
    ), (total, idle)


def inspect(root, project, service):
    if DEPLOYMENT and DEPLOYMENT["backend"] == "systemd":
        try:
            return native().state(service)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return {"status": "unknown"}
    name = installation.container(DEPLOYMENT, service) if DEPLOYMENT else f"{project}-{service}-1"
    label_service = DEPLOYMENT["services"][service] if DEPLOYMENT else service
    fmt = '{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.project.working_dir"}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.State.Status}}|{{.State.StartedAt}}|{{.RestartCount}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}'
    try:
        proj, path, label, status, start, count, health = (
            command("inspect", "--format", fmt, name).strip().split("|")
        )
        if proj == project and path == str(root) and label == label_service:
            return dict(
                status=status, started=start, restarts=int(count), health=health or None
            )
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
    return {"status": "unknown"}


def read_log(con, project, epoch, now):
    cur = con.execute("SELECT epoch,since FROM cursor").fetchone()
    since = str(cur[1]) if cur and cur[0] == epoch else epoch
    rows = command(
        "logs",
        "--timestamps",
        "--until",
        str(now),
        "--tail",
        str(TAIL),
        "--since",
        since,
        f"{project}-nwserver-1",
        logs=True,
    ).splitlines()
    old = not (cur and cur[0] == epoch) and stamp(epoch) < now - WEEK
    return rows, old or len(rows) >= TAIL


def sample(con, root, project, previous, recent=None):
    now = int(time.time())
    host_info, ticks = host(root, previous)
    services = {
        s: inspect(root, project, s) for s in ("nwserver", "roleweaver", "redis")
    }
    game = services["nwserver"]
    state = dict(
        at=now,
        services=services,
        host=host_info,
        rw=None,
        players=None,
        roster=[],
        coverage="unavailable",
    )
    if services["roleweaver"]["status"] == "running":
        try:
            script = Path(__file__).with_name("probe.py").read_text()
            state["rw"] = json.loads(
                command(
                    "exec",
                    "-i",
                    project + "-roleweaver-1",
                    "python3",
                    "-B",
                    "-",
                    body=script,
                )
            )
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            pass
    log = None
    if game["status"] == "running":
        try:
            log = read_log(con, project, game["started"], now)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            pass
    with con:
        if log is not None:
            partial = update_players(con, game["started"], now, *log)
            # Keep only sanitized connection metadata for a bounded time across polls.
            if recent is not None:
                if recent.get("epoch") != game["started"]:
                    recent.clear()
                    rows = command(
                        "logs",
                        "--timestamps",
                        "--tail",
                        str(TAIL),
                        "--since",
                        game["started"],
                        "--until",
                        str(now),
                        f"{project}-nwserver-1",
                        logs=True,
                    ).splitlines()
                    recent["epoch"] = game["started"]
                else:
                    rows = recent["rows"] + log[0]
                recent["rows"] = player_records.sanitize(rows, now)
                player_records.index(con, rows, now)
            else:
                player_records.index(con, log[0], now)
            state["coverage"] = "partial" if partial else "observed"
            state["roster"] = [
                dict(zip(("account", "character", "role", "joined"), r))
                for r in con.execute(
                    "SELECT account,character,role,joined FROM roster ORDER BY joined"
                )
            ]
            if not partial:
                state["players"] = len(state["roster"])
        elif game["status"] in ("exited", "dead", "created"):
            state.update(players=0, coverage="offline")
            con.execute("DELETE FROM roster")
            con.execute("DELETE FROM cursor")
        save(con, state)
    return ticks


def main():
    import fcntl

    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument(
        "--metrics", type=Path, default=Path.home() / ".rwserveradmin" / "metrics"
    )
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", args.project):
        parser.error("Invalid Compose project")
    root = args.root.resolve(strict=True)
    args.metrics.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (args.metrics / "collector.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        con = database(args.metrics)
        recent = {}
        previous = cpu_ticks()
        time.sleep(0.3)
        while True:
            start = time.monotonic()
            try:
                previous = sample(con, root, args.project, previous, recent)
            except Exception as exc:
                if args.once:
                    raise
                print("Sampling failed", type(exc).__name__, flush=True)
            if args.once:
                return
            time.sleep(max(1, INTERVAL - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
