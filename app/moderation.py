"""Narrow interface to the selected world's NWServer console."""

import hashlib
import ipaddress
from pathlib import Path
import re
import time

import collector
import player_records
from control_protocol import Refused, require

# Exact account names only. No command delimiters, wildcard patterns or control characters.
NAME = re.compile(r"[\w .@+-]{1,64}")


def safe(name):
    return bool(
        NAME.fullmatch(name)
        and name == name.strip()
        and all(c.isprintable() for c in name)
    )


def banid(account):
    return hashlib.sha256(account.encode("utf8")).hexdigest()


def bans(lines):
    headers = [i for i, line in enumerate(lines) if line.strip().lower() == "ban list:"]
    if not headers:
        return None
    for i in range(headers[-1] + 1, len(lines)):
        match = re.fullmatch(r"\s*Player Names:\s*(\d+)\s*", lines[i], re.I)
        if not match:
            continue
        count = int(match[1])
        if count > 500:
            return None
        names = []
        for text in lines[i + 1 : i + 1 + count]:
            # NWServer prints one literal name per line, including any quote characters.
            name = text.strip()
            if not name or len(name) > 128 or not name.isprintable():
                return None
            names.append(name)
        if len(names) == count and len(set(names)) == count:
            return names
    return None


def clients(lines):
    # Parse only account and ID. Require a complete status table.
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if re.search(
                r"^\s*ID\s*\|\s*Player Name\s*\|\s*IP Address\s*\|", line, re.I
            )
        ),
        None,
    )
    if start is None:
        return None
    if len(lines) <= start + 1 or not re.fullmatch(r"\s*[-+]+\s*", lines[start + 1]):
        return None
    records = []
    for line in lines[start + 2 :]:
        if "|" not in line:
            break
        parts = [field.strip() for field in line.split("|")]
        if len(parts) != 5 or not re.fullmatch("[0-9]{1,9}", parts[0]):
            return None
        try:
            ipaddress.ip_address(parts[2])
        except ValueError:
            return None
        records.append((parts[1], parts[0]))
    return records


def send(admin, line):
    require(
        line in ("status", "listbans")
        or re.fullmatch(r"kick [0-9]{1,9}", line)
        or re.fullmatch(r"(?:banname|unbanname) [\w .@+-]{1,64}", line)
    )
    require(admin.running(admin.GAME), "Start the game before managing players.")
    if getattr(admin, "NATIVE", None):
        admin.NATIVE.send_console(line)
        return
    name = admin.container(admin.GAME)
    # Pass data over stdin. The shell command never contains a player-supplied string.
    admin.run(
        [
            "docker",
            "exec",
            "-i",
            name,
            "sh",
            "-c",
            "test -p /proc/1/fd/0 && cat > /proc/1/fd/0",
        ],
        payload=(line + "\n").encode("utf-8"),
        timeout=5,
    )


def read_console(admin, what):
    """Request fresh output, including on NWServer builds with piped stdout buffering."""
    parser = {"status": clients, "listbans": bans}[what]
    # The Linux console can deliver the previous command's text on the next
    # input line. Drain it before establishing a new time boundary.
    send(admin, "listbans")
    time.sleep(0.45)
    since = f"{time.time():.9f}"
    send(admin, what)
    end = time.monotonic() + 9
    polls = 0
    previous = None
    while time.monotonic() < end:
        time.sleep(0.55)
        polls += 1
        if polls in (1, 3, 6):
            # Never repeat a kick or a ban. Only request a read-only list.
            send(admin, "listbans")
        lines = collector.command(
            "logs",
            "--since",
            since,
            "--tail",
            "1800",
            admin.container(admin.GAME),
            logs=True,
        ).splitlines()
        if (
            what == "listbans"
            and sum(x.strip().lower() == "ban list:" for x in lines) < 2
        ):
            continue
        result = parser(lines)
        if result is not None and previous == result:
            return result
        previous = result
    raise Refused(
        "Could not confirm the NWN console response. Check the game before retrying."
    )


def list_accounts(admin):
    with admin.lock():
        return [
            {"account": name, "key": banid(name), "editable": safe(name)}
            for name in read_console(admin, "listbans")
        ]


def execute(admin, req, progress, identify):
    action = req["action"]
    token = req["changes"]["record"]
    if action != "unban":
        entry = player_records.observed(
            Path(__file__).resolve().parent.parent / "metrics", token, action == "kick"
        )
        require(
            entry,
            "Player record unavailable, protected DM or stale login. Refresh Players.",
        )
        account = entry["account"]
        require(safe(account), "This account name requires manual review in NWServer.")
        identify(account)
    if action == "kick":
        progress("Checking the active login")
        require(
            collector.inspect(admin.ROOT, admin.PROJECT, admin.GAME).get("started")
            == entry["epoch"],
            "The game restarted. Refresh Players.",
        )
        online = read_console(admin, "status")
        matches = [pid for name, pid in online if name == account]
        require(
            len(matches) == 1,
            "Cannot uniquely match the current player. Refresh Players.",
        )
        # Recheck for a leave or reconnect since the last collector sample.
        recent = collector.command(
            "logs",
            "--timestamps",
            "--since",
            token,
            "--tail",
            "30000",
            admin.container(admin.GAME),
            logs=True,
        ).splitlines()
        require(
            len(recent) < 30000
            and any(row.startswith(token + " ") for row in recent)
            and not any(
                event and event["account"] == account and event["stamp"] != token
                for event in map(collector.parse, recent)
            ),
            "This login has ended or changed. Refresh Players.",
        )
        send(admin, "kick " + matches[0])
        progress("Confirming disconnection")
        require(
            (account, matches[0]) not in read_console(admin, "status"),
            "Kick sent but disconnection was not verified.",
        )
        return
    previous = read_console(admin, "listbans")
    if action == "unban":
        account = next((a for a in previous if banid(a) == token), None)
        require(
            account and safe(account), "Ban no longer exists or requires manual review."
        )
        identify(account)
    else:
        require(
            not any(name.casefold() == account.casefold() for name in previous),
            "This account is already banned.",
        )
    progress("Verifying the account ban list")
    send(admin, action + "name " + account)
    after = read_console(admin, "listbans")
    require(
        (action == "ban")
        == any(name.casefold() == account.casefold() for name in after),
        "Command sent but change not confirmed. Check the NWN ban list before retrying.",
    )
