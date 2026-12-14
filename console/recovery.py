from django.shortcuts import redirect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from control_protocol import require, Refused
from recovery_rules import validate, LABELS
from . import roles
from .controls import forbidden, operator, ask, error
from .views import page, allowed, limited


@require_GET
def dashboard(request):
    if not allowed(request):
        return redirect("/login/")
    if not operator(request):
        return forbidden(request)
    return page(request, "recovery", services=LABELS.items())


@require_GET
def status(request):
    if not operator(request):
        return forbidden(request)
    return ask({"action": "recovery"})


@sensitive_post_parameters()
@require_POST
def change(request):
    if not operator(request):
        return forbidden(request)
    if limited("operate:" + str(request.user.pk), 20):
        return error("Too many attempts. Wait five minutes before retrying.", 429)
    form = request.POST
    if form.get("op") == "alerts" and roles.role(request.user) != roles.ADMIN:
        return error("Administrator access required.", 403)
    try:
        require(all(len(v) == 1 for _, v in form.lists()))
        require(form.get("confirm") == "YES", "Confirm this change first.")
        meta = {
            "op",
            "revision",
            "current_password",
            "confirm",
            "csrfmiddlewaretoken",
            "slot",
        }
        msg = dict(
            action="recovery",
            op=form.get("op"),
            actor=request.user.username,
            revision=form.get("revision"),
            values={k: form[k] for k in form if k not in meta},
        )
        if "slot" in form:
            msg["slot"] = form["slot"]
        validate(msg, host=False)
    except Refused as exc:
        return error(str(exc), 400)
    if not request.user.check_password(form.get("current_password", "")):
        return error("Check your own RWServerAdmin password.", 403)
    return ask(msg)
