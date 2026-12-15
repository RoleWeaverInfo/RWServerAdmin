import hashlib
import secrets
from datetime import timedelta

from django.contrib.auth.models import User
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from . import roles
from .models import Invitation, LoginEvent, StaffEvent
from .views import limited, page, throttle


class Invalid(Exception):
    pass


def change(actor, fields):
    now = timezone.now()
    action = fields.get("action", "")
    level = fields.get("level", "")
    if roles.role(actor) != roles.ADMIN:
        raise Invalid("Administrator access required.")
    Invitation.objects.filter(expires__lte=now).delete()
    if action in {"invite", "role"} and level not in roles.ROLES:
        raise Invalid("Choose a valid role.")
    result = {}
    if action == "invite":
        username = User.normalize_username(fields.get("username", "").strip())
        try:
            UnicodeUsernameValidator()(username)
        except ValidationError:
            raise Invalid("Enter a username using letters, numbers or @ . + - _.")
        if not username or len(username) > 150:
            raise Invalid("Enter a username of up to 150 characters.")
        if (
            User.objects.filter(username__iexact=username).exists()
            or Invitation.objects.filter(requested_user__iexact=username).exists()
        ):
            raise Invalid("This username already has an account or pending invitation.")
        code = secrets.token_urlsafe(18)
        Invitation.objects.create(
            digest=hashlib.sha256(code.encode()).hexdigest(),
            requested_user=username,
            level=level,
            issued_by=actor,
            expires=now + timedelta(minutes=20),
        )
        result = {"invitation_code": code, "invited": username}
        message = "Invited as " + level
    elif action == "cancel":
        invitation = Invitation.objects.filter(digest=fields.get("target", "")).first()
        if not invitation:
            raise Invalid("Invitation expired or already used.")
        username = invitation.requested_user or "Unassigned"
        invitation.delete()
        message = "Invitation revoked"
    elif action in {"role", "disable", "enable"}:
        target = fields.get("target", "")
        if not target.isascii() or not target.isdecimal() or len(target) > 12:
            raise Invalid("Unknown account.")
        user = User.objects.filter(pk=int(target), is_staff=True).first()
        if not user or user.pk == actor.pk or user.is_superuser:
            raise Invalid("You cannot change your own access or a protected account.")
        username = user.username
        if action == "role":
            if roles.role(user) == level or not user.is_active:
                raise Invalid("Choose a new role for an active account.")
            roles.assign(user, level)
            message = "Role changed to " + level
        else:
            activate = action == "enable"
            if user.is_active == activate:
                raise Invalid("Account state has changed. Reload and check it.")
            if activate and not user.has_usable_password():
                raise Invalid("The host owner must restore this revoked account.")
            user.is_active = activate
            user.save(update_fields=["is_active"])
            message = "Account enabled" if activate else "Account disabled"
        roles.end_sessions(user)
        Invitation.objects.filter(issued_by=user).delete()
        LoginEvent.objects.create(username=username, action=message)
    else:
        raise Invalid("Choose a valid action.")
    StaffEvent.objects.create(actor=actor.username, target=username, action=message)
    StaffEvent.objects.filter(when__lt=now - timedelta(days=90)).delete()
    return result


@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
def users(request):
    if not request.user.is_authenticated:
        return redirect("/login/")
    if roles.role(request.user) != roles.ADMIN:
        return HttpResponseForbidden("Administrator access required.")
    result = {}
    if request.method == "POST":
        if limited("accounts:" + str(request.user.pk), 20):
            return throttle()
        form = request.POST
        if form.get("confirm") != "YES" or not request.user.check_password(
            form.get("current_password", "")
        ):
            result = {
                "error": "Confirm the action and enter your own RWServerAdmin password."
            }
        else:
            try:
                with transaction.atomic():
                    actor = User.objects.get(pk=request.user.pk)
                    if actor.password != request.user.password:
                        raise Invalid("Sign in again.")
                    result = change(actor, form)
                if not result:
                    return redirect("/users/")
            except Invalid as exc:
                result = {"error": str(exc)}
    members = (
        User.objects.filter(is_staff=True)
        .order_by("username")
        .prefetch_related("groups")
    )
    for member in members:
        member.level = roles.role(member) or "Disabled"
    return page(
        request,
        "users",
        members=members,
        levels=roles.ROLES,
        pending=Invitation.objects.filter(expires__gt=timezone.now()).order_by(
            "-expires"
        ),
        actions=StaffEvent.objects.order_by("-when")[:20],
        **result,
    )
