from datetime import datetime, timezone
import secrets
import sqlite3

from django.conf import settings
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

import control_protocol as protocol
import player_records, telemetry
from moderation import safe
from .roles import ADMIN, MOD, role
from .views import allowed, limited, page, throttle


def host(message):
    result = protocol.request(settings.METRICS, message)
    if result.get("error"):
        raise protocol.Refused(result["error"])
    return result


def submit(request):
    f = request.POST
    protocol.require(
        all(len(v) == 1 for _, v in f.lists())
        and set(f)
        <= {"action", "target", "confirm", "csrfmiddlewaretoken", "current_password"}
        and f.get("action") in protocol.MODERATION
        and f.get("confirm") == "YES",
        "Confirm the moderation action.",
    )
    protocol.require(
        request.user.check_password(f.get("current_password", "")),
        "Check your own RWServerAdmin password.",
    )
    message = dict(
        action=f["action"],
        target="player",
        changes={"record": f.get("target")},
        revision=host({"action": "status"})["revision"],
        id=secrets.token_hex(16),
        actor=request.user.username,
    )
    protocol.validate(message)
    return host(message)["accepted"]


def instant(at):
    return datetime.fromtimestamp(at, tz=timezone.utc)


@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
def players(request):
    if not allowed(request):
        return redirect("/login/")
    level = role(request.user)
    moderator = level in (ADMIN, MOD)
    tab = request.GET.get("view", "online")
    if tab not in ("online", "history", "bans", "actions"):
        tab = "online"
    if not moderator and (request.method == "POST" or tab in ("bans", "actions")):
        return HttpResponseForbidden("Moderation access required.")
    query = request.GET.get("q", "")[:100].strip()
    number = request.GET.get("p", "1")
    number = (
        max(1, int(number))
        if number.isascii() and number.isdecimal() and len(number) <= 6
        else 1
    )
    error = ""
    state = telemetry.read(settings.METRICS, "1h")
    live = bool(state and not state["stale"] and state["coverage"] == "observed")
    ready = False
    busy = False
    rows = []
    more = False
    try:
        if request.method == "POST":
            if limited("moderate:" + str(request.user.pk), 20):
                return throttle()
            try:
                job = submit(request)
                return redirect("/players/?view=actions&job=" + job)
            except protocol.Refused as exc:
                error = str(exc)
        if tab in ("online", "history"):
            rows, more = player_records.listings(
                settings.METRICS, tab == "online", level == ADMIN, query, number
            )
            for item in rows:
                item["at"] = instant(item["at"])
                if item.get("left"):
                    item["left"] = instant(item["left"])
                item["editable"] = item["role"] == "Player" and safe(item["account"])
        if moderator:
            info = host({"action": "bans" if tab == "bans" else "players"})
            busy = info["busy"]
            ready = not busy
            if tab == "bans":
                rows = info.get("bans", [])
            if tab == "actions":
                rows = info["history"]
                for r in rows:
                    r["started"] = instant(r["started"])
                    r["selected"] = r["id"] == request.GET.get("job")
    except protocol.Refused as exc:
        error = str(exc)
    except (OSError, ValueError, sqlite3.Error, KeyError):
        error = "Player data or controls unavailable. Check moderation history before retrying a change."
    return page(
        request,
        "players",
        tab=tab,
        rows=rows,
        more=more,
        number=number,
        query=query,
        error=error,
        busy=busy,
        ready=ready,
        live=live,
        sample=state,
    )
