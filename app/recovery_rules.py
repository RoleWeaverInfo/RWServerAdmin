"""The complete set of settings accepted by both ends of the control socket."""

from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from control_protocol import require, Refused

LABELS = {"game": "Game server", "addon": "Role Weaver", "redis": "Redis"}
TARGETS = {"game": ("game",), "addon": ("addon",), "both": ("addon", "game")}
DEFAULT = dict(
    game="inherit",
    addon="inherit",
    redis="inherit",
    tries="3",
    frequency="off",
    weekday="0",
    at="05:00",
    zone="UTC",
    target="both",
)
MODES = {"inherit", "no", "always", "unless-stopped", "bounded", "boot"}
WARNINGS = (900, 600, 300, 60, 30, 10)
HOOK = re.compile(
    r"https://discord\.com/api/webhooks/[0-9]{15,23}/[A-Za-z0-9_-]{40,180}"
)


def zone(name):
    if name == "UTC":
        return timezone.utc
    require(
        re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+){1,2}", name)
        and len(name) <= 64,
        "Enter an IANA time zone such as America/Edmonton or UTC.",
    )
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise Refused("Unknown time zone on the server.") from None


def validate(message, host=True):
    require(type(message) is dict)
    keys = {"action", "op", "revision", "actor", "values"}
    if message.get("op") in ("skip", "resume"):
        keys.add("slot")
        require(
            type(message.get("slot")) is str
            and re.fullmatch("[0-9]{1,12}", message["slot"])
        )
    require(set(message) == keys)
    action, op, rev, actor, values = (
        message[k] for k in ("action", "op", "revision", "actor", "values")
    )
    require(action == "recovery" and op in ("save", "skip", "resume", "alerts"))
    require(type(rev) is str and re.fullmatch("[a-f0-9]{32}", rev))
    require(type(actor) is str and actor.isprintable() and 0 < len(actor) <= 150)
    require(type(values) is dict and all(type(v) is str for v in values.values()))
    if op == "alerts":
        require(
            set(values) == {"webhook"}
            and (not values["webhook"] or HOOK.fullmatch(values["webhook"])),
            "Use a Discord HTTPS webhook URL without query parameters.",
        )
    elif op == "save":
        require(values.keys() == DEFAULT.keys())
        require(all(values[k] in MODES for k in LABELS))
        require(values["tries"] in map(str, range(1, 11)), "Choose 1 to 10 attempts.")
        require(
            values["target"] in TARGETS
            and values["frequency"] in ("off", "daily", "weekly")
        )
        require(values["weekday"] in "0123456" and len(values["weekday"]) == 1)
        require(
            re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", values["at"]),
            "Use a 24-hour time.",
        )
        require(0 < len(values["zone"]) <= 64)
        if host:
            zone(values["zone"])
    else:
        require(not values)


def upcoming(values, now, done=None):
    """One slot per local date. Skip missing DST times and repeated wall hours."""
    if values["frequency"] == "off":
        return None
    tz = zone(values["zone"])
    local = datetime.fromtimestamp(now, tz)
    hour, minute = map(int, values["at"].split(":"))
    for offset in range(16):
        when = (local + timedelta(days=offset)).replace(
            hour=hour, minute=minute, second=0, microsecond=0, fold=0
        )
        if values["frequency"] == "weekly" and when.weekday() != int(values["weekday"]):
            continue
        stamp = int(when.timestamp())
        if (
            stamp == done
            or stamp + 20 <= now
            or datetime.fromtimestamp(stamp, tz) != when
        ):
            continue
        return stamp
    return None


def policy(mode, tries):
    if mode in ("boot", "bounded"):
        return "on-failure:" + tries
    require(mode in ("no", "always", "unless-stopped"))
    return mode
