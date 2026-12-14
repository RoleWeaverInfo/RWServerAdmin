from django.conf import settings
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.http import JsonResponse
from django.shortcuts import redirect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST, require_http_methods

import control_protocol as protocol
from .views import allowed, audit, limited, page, throttle


def operator(request):
    return (
        allowed(request)
        and request.user.groups.filter(name=protocol.OPERATORS).exists()
    )


def error(message, status):
    return JsonResponse({"error": message}, status=status)


def forbidden(request):
    return error("Server operator access required.", 403 if allowed(request) else 401)


@require_GET
def controls(request):
    if not allowed(request):
        return redirect("/login/")
    return page(request, "controls", operator=operator(request))


def ask(message):
    try:
        result = protocol.request(settings.METRICS, message)
        if "error" in result:
            return error(result["error"], 409)
        return JsonResponse(result, status=202 if "accepted" in result else 200)
    except (OSError, ValueError, protocol.Refused):
        return error(
            "Controller unavailable. Check the host service before retrying.", 503
        )


@require_GET
def status(request):
    if not operator(request):
        return forbidden(request)
    return ask({"action": "status"})


def command(request):
    form = request.POST
    rule = protocol.require
    rule(all(len(v) == 1 for _, v in form.lists()))
    rule(form.get("confirm") == "YES", "Confirm the operation first.")
    action, target = form.get("action"), form.get("target")
    valid = {
        "action",
        "target",
        "csrfmiddlewaretoken",
        "confirm",
        "revision",
        "current_password",
        "id",
    }
    changes = {}
    if action == "settings":
        for k in protocol.FIELDS:
            if k in form:
                changes[k] = form[k]
        valid.update(protocol.FIELDS)
    if action == "password":
        keys = protocol.PASSWORDS if target == "all" else {target}
        rule(keys <= protocol.PASSWORDS)
        for k in keys:
            valid.update({k, "repeat_" + k})
            rule(
                form.get(k) and form.get(k) == form.get("repeat_" + k),
                "New passwords must match.",
            )
            changes[k] = form[k]
    rule(set(form) <= valid)
    msg = dict(
        action=action,
        target=target,
        revision=form.get("revision"),
        changes=changes,
        id=form.get("id"),
        actor=request.user.username,
    )
    protocol.validate(msg)
    return msg


@sensitive_post_parameters()
@require_POST
def change(request):
    if not operator(request):
        return forbidden(request)
    if limited("operate:" + str(request.user.pk), 20):
        return error("Too many attempts. Wait five minutes before retrying.", 429)
    try:
        msg = command(request)
    except protocol.Refused as exc:
        return error(str(exc), 400)
    if not request.user.check_password(request.POST.get("current_password", "")):
        return error("Check your own RWServerAdmin password.", 403)
    return ask(msg)


@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def password(request):
    if not allowed(request):
        return redirect("/login/")
    form = PasswordChangeForm(
        request.user, request.POST if request.method == "POST" else None
    )
    if request.method == "POST":
        if limited("pw:" + str(request.user.pk), 8):
            return throttle()
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            audit(user, "Personal password changed")
            return redirect("/account/")
    return page(request, "password", form=form)
