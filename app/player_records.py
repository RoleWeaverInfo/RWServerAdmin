"""Correlate standard NWServer messages without retaining raw connection records."""

import ipaddress
import re
import sqlite3
import time
from contextlib import closing

PREFIX = r"^(\d{4}-\d\d-\d\dT[0-9:.]+Z) \[(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\w+\s+\d+\s+\d+:\d+:\d+(?: \d{4})?\]\s+"
CONNECTED = re.compile(
    PREFIX + r"([^()\[\]\x00-\x1f]{1,100}?) \([^()]*\) joined as player \d+\.?\s*$",
    re.I,
)
ADDRESS = re.compile(PREFIX + r"Connecting IP:\s*(\S+)\s*$", re.I)


def sanitize(rows, now):
    from collector import parse, stamp

    retained = {}
    for row in rows:
        match = CONNECTED.fullmatch(row)
        if match:
            row = row[: match.end(2)] + " (omitted) joined as player 0"
        elif not ADDRESS.fullmatch(row) and not parse(row):
            continue
        when = row.partition(" ")[0]
        if stamp(when) >= now - 190:
            retained[when] = row
    return list(retained.values())[-2048:]


def index(con, rows, now):
    # Process an overlapping window to handle log records split across polls.
    from collector import parse, stamp

    waiting = None
    pending = {}
    conflict_until = 0
    for row in rows:
        match = CONNECTED.fullmatch(row)
        if match:
            at = stamp(match[1])
            if waiting and at - waiting[0] <= 4:
                conflict_until = at + 5
            waiting = (at, match[2].strip())
            pending.pop(waiting[1], None)
            continue
        match = ADDRESS.fullmatch(row)
        if match:
            at = stamp(match[1])
            if waiting and 0 <= at - waiting[0] <= 4 and at > conflict_until:
                try:
                    ip = ipaddress.ip_address(match[2])
                    if (
                        not ip.is_unspecified
                        and not ip.is_multicast
                        and "%" not in str(ip)
                    ):
                        pending[waiting[1]] = (at, str(ip))
                except ValueError:
                    pass
            waiting = None
            continue
        e = parse(row)
        if not e:
            continue
        prev = pending.pop(e["account"], None)
        if waiting and waiting[1] == e["account"]:
            waiting = None
        if (
            prev
            and e["kind"] == "joined"
            and 0 <= e["at"] - prev[0] <= 180
            and e["at"] >= now - 604800
        ):
            con.execute(
                "INSERT OR IGNORE INTO addresses(stamp,at,ip) VALUES(?,?,?)",
                (e["stamp"], e["at"], prev[1]),
            )
    con.execute("DELETE FROM addresses WHERE at<?", (now - 604800,))


def connect(folder):
    conn = sqlite3.connect(
        (folder / "monitor.sqlite3").as_uri() + "?mode=ro", uri=True, timeout=3
    )
    conn.row_factory = sqlite3.Row
    return conn


def listings(folder, online, show_ip, query, page, limit=50):
    since = int(time.time()) - 604800
    with closing(connect(folder)) as con:
        cols = "e.stamp,e.at,e.account,e.character,e.role"
        join = ""
        if (
            show_ip
            and con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='addresses'"
            ).fetchone()
        ):
            cols += ",a.ip"
            join = " LEFT JOIN addresses a ON a.stamp=e.stamp"
        expr = " FROM events e" + join + " WHERE e.kind='joined' AND e.at>=?"
        if online:
            expr += " AND EXISTS(SELECT 1 FROM roster r WHERE r.account=e.account AND r.joined=e.at AND r.character=e.character)"
        params = [since]
        if query:
            expr += " AND (instr(lower(e.account),lower(?)) OR instr(lower(e.character),lower(?))"
            params.extend([query, query])
            if join:
                expr += " OR instr(a.ip,?)"
                params.append(query)
            expr += ")"
        rows = con.execute(
            "SELECT "
            + cols
            + expr
            + " ORDER BY e.at DESC,e.stamp DESC LIMIT ? OFFSET ?",
            (*params, limit + 1, (page - 1) * limit),
        ).fetchall()
        results = []
        for row in rows[:limit]:
            item = dict(row)
            if not online:
                leave = con.execute(
                    """SELECT at,duration,kind FROM events WHERE account=? AND stamp>? ORDER BY stamp LIMIT 1""",
                    (item["account"], item["stamp"]),
                ).fetchone()
                if leave and leave["kind"] == "left" and leave["duration"] is not None:
                    item["left"] = leave["at"]
                    item["duration"] = leave["duration"]
            results.append(item)
        return results, len(rows) > limit


def observed(folder, token, live):
    with closing(connect(folder)) as con:
        row = con.execute(
            "SELECT * FROM events WHERE stamp=? AND kind='joined' AND at>=?",
            (token, int(time.time()) - 604800),
        ).fetchone()
        if not row or row["role"] != "Player":
            return None
        if con.execute(
            "SELECT 1 FROM events WHERE account=? COLLATE NOCASE AND role='DM' LIMIT 1",
            (row["account"],),
        ).fetchone():
            return None
        if live:
            current = con.execute(
                "SELECT 1 FROM roster WHERE account=? AND character=? AND joined=?",
                (row["account"], row["character"], row["at"]),
            ).fetchone()
            last = con.execute("SELECT epoch,since,partial FROM cursor").fetchone()
            if (
                not current
                or not last
                or last["partial"]
                or time.time() - last["since"] > 60
            ):
                return None
            return dict(row, epoch=last["epoch"])
        return dict(row)
