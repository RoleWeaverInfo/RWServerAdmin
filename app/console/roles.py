"""Dashboard roles are separate from NWN accounts and DM privileges."""

from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.utils import timezone
from control_protocol import OPERATORS

ADMIN = "Administrator"
MOD = "Moderator"
OP = "Operator"
VIEW = "Viewer"
GROUPS = {ADMIN: "Dashboard administrators", MOD: "Player moderators", OP: OPERATORS}
ROLES = (VIEW, MOD, OP, ADMIN)


def role(user):
    if not user.is_authenticated or not user.is_active or not user.is_staff:
        return None
    if user.is_superuser:
        return ADMIN
    names = {group.name for group in user.groups.all()}
    return next((key for key, value in GROUPS.items() if value in names), VIEW)


def assign(user, level):
    if level not in ROLES:
        raise ValueError("Unknown role")
    user.groups.remove(*Group.objects.filter(name__in=GROUPS.values()))
    if level != VIEW:
        group, _ = Group.objects.get_or_create(name=GROUPS[level])
        user.groups.add(group)


def end_sessions(user):
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if session.get_decoded().get("_auth_user_id") == str(user.pk):
            session.delete()
