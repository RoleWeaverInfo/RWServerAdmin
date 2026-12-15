from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User
from django.db import transaction
from console import roles
from console.models import Invitation, StaffEvent


class Command(BaseCommand):
    help = "Assign a dashboard role to an existing active user"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("level", choices=roles.ROLES)

    @transaction.atomic
    def handle(self, username, level, **kwargs):
        try:
            user = User.objects.get(
                username=username, is_staff=True, is_active=True, is_superuser=False
            )
        except User.DoesNotExist:
            raise CommandError("Unknown or protected account")
        if roles.role(user) == level:
            return
        if roles.role(user) == roles.ADMIN and not any(
            roles.role(x) == roles.ADMIN
            for x in User.objects.filter(is_staff=True, is_active=True).exclude(
                pk=user.pk
            )
        ):
            raise CommandError("Promote another administrator first.")
        roles.assign(user, level)
        roles.end_sessions(user)
        Invitation.objects.filter(issued_by=user).delete()
        StaffEvent.objects.create(
            actor="Host console", target=username, action="Role changed to " + level
        )
        self.stdout.write("Role updated")
