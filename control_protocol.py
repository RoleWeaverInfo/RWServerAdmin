"""Small shared vocabulary for the web client and the optional host controller."""

import json
import re
import socket

LIMIT = 16384
OPERATORS = "Server operators"
BOUNDS = {
    "public": (0, 1),
    "slots": (1, 96),
    "min": (1, 40),
    "max": (1, 40),
    "difficulty": (1, 4),
    "pvp": (0, 2),
    "autosave": (0, 1440),
    "pause": (0, 1),
}
FIELDS = {"name", *BOUNDS}
PASSWORDS = {"player", "dm", "dashboard"}
SERVICES = {"game", "addon", "all"}
ACTIONS = {"start", "stop", "restart"}
MODERATION = {"kick", "ban", "unban"}


class Refused(Exception):
    """Safe explanation that never includes supplied values or tool output."""


def require(condition, message="Unrecognized server action."):
    if not condition:
        raise Refused(message)


def validate(req):
    require(
        type(req) is dict
        and set(req) == {"action", "target", "changes", "revision", "id", "actor"}
    )
    for k in ("action", "target", "revision", "id", "actor"):
        require(type(req[k]) is str)
    require(re.fullmatch("[0-9a-f]{32}", req["id"]))
    require(
        re.fullmatch("[0-9a-f]{64}", req["revision"]),
        "Refresh the current service settings before making changes.",
    )
    require(0 < len(req["actor"]) <= 150 and req["actor"].isprintable())
    action, target, changes = req["action"], req["target"], req["changes"]
    require(
        type(changes) is dict
        and all(type(k) is str and type(v) is str for k, v in changes.items())
    )
    if action in MODERATION:
        require(target == "player" and set(changes) == {"record"})
        require(
            re.fullmatch(
                (
                    r"[0-9a-f]{64}"
                    if action == "unban"
                    else r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z"
                ),
                changes["record"],
            )
        )
    elif action in ACTIONS:
        require(target in SERVICES and not changes)
    elif action == "backup":
        require(target == "all" and not changes)
    elif action == "settings":
        require(
            target == "game" and changes and set(changes) <= FIELDS,
            "Select at least one game setting.",
        )
        for k, v in changes.items():
            if k == "name":
                require(
                    v.isprintable()
                    and v == v.strip()
                    and 1 <= len(v.encode()) <= 64
                    and not any(c in v for c in "'\\"),
                    "Use a name of 1–64 bytes without surrounding spaces, single quotes or backslashes.",
                )
            else:
                lo, hi = BOUNDS[k]
                require(
                    re.fullmatch(r"0|[1-9][0-9]{0,3}", v) and lo <= int(v) <= hi,
                    f"Choose a whole number from {lo} to {hi} for {k}.",
                )
        if "min" in changes and "max" in changes:
            require(
                int(changes["min"]) <= int(changes["max"]),
                "Minimum level cannot exceed maximum level.",
            )
    elif action == "password":
        require(
            target in PASSWORDS | {"all"}
            and set(changes) == (PASSWORDS if target == "all" else {target})
        )
        for k, v in changes.items():
            if k == "dashboard":
                require(
                    v.isprintable() and 8 <= len(v) <= 256,
                    "Use 8–256 printable characters for the Role Weaver dashboard.",
                )
            else:
                require(
                    re.fullmatch(r"[!-~]{1,32}", v)
                    and not any(c in v for c in "'\\\""),
                    "Game passwords need 1–32 printable ASCII characters without spaces, quotes or backslashes.",
                )
        if target == "all":
            require(
                changes["player"] != changes["dm"],
                "Player and DM passwords must differ.",
            )
    else:
        raise Refused("Unrecognized server action.")


def receive(reader, limit):
    raw = reader.readline(limit + 1)
    require(len(raw) <= limit and raw.endswith(b"\n"))
    return json.loads(raw)


def encode(message):
    return (
        json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    )


def request(folder, message):
    # Connect only to the appliance socket in the read-only metrics mount.
    if not hasattr(socket, "AF_UNIX"):
        raise OSError("Host controls unavailable")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(15)
        connection.connect(str(folder / "controls.sock"))
        connection.sendall(encode(message))
        with connection.makefile("rb") as reader:
            return receive(reader, 131072)
