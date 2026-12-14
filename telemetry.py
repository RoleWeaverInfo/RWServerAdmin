"""Read-only queries shared by the dashboard and the collector tests."""

import json
import sqlite3
import time

RANGES = {
    "1h": (3600, 15),
    "6h": (21600, 90),
    "24h": (86400, 300),
    "7d": (604800, 1800),
}
FIELDS = ("players", "cpu", "memory", "heartbeat", "latency")


def read(folder, window):
    now = int(time.time())
    duration, step = RANGES[window]
    uri = (folder / "monitor.sqlite3").as_uri() + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=2)
        con.row_factory = sqlite3.Row
        try:
            con.execute("BEGIN")
            row = con.execute("SELECT payload FROM latest").fetchone()
            if not row:
                return None
            state = json.loads(row[0])
            state["age"] = max(0, now - state["at"])
            state["stale"] = state["age"] > 60
            # Retain peaks in the population series. Other metrics are sample means.
            history = con.execute(
                """SELECT max(at),max(players),round(avg(cpu),1),
                round(avg(memory),1),round(avg(heartbeat),1),round(avg(latency))
                FROM samples WHERE at BETWEEN ? AND ? GROUP BY at / ? ORDER BY max(at)""",
                (now - duration, now, step),
            )
            state["points"] = [list(r) for r in history]
            state["step"] = step
            state["fields"] = ["time", *FIELDS]
            state["now"] = now
            state["events"] = [
                dict(r)
                for r in con.execute(
                    "SELECT at,kind,account,character,role,duration FROM events WHERE at>=? ORDER BY at DESC,rowid DESC LIMIT 250",
                    (now - duration,),
                )
            ]
            state["counts"] = dict(
                con.execute(
                    "SELECT kind,count(*) FROM events WHERE at>=? GROUP BY kind",
                    (now - duration,),
                )
            )
            return state
        finally:
            con.close()
    except (sqlite3.Error, OSError, ValueError):
        return None
