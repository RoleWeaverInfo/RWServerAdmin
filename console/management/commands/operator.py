from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User, Group
from control_protocol import OPERATORS
from console.views import audit
from console import roles


class Command(BaseCommand):
    help = "Grant or remove server control access for an existing administrator"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--remove", action="store_true")

    def handle(self, username, remove, **kwargs):
        try:
            user = User.objects.get(username=username, is_staff=True, is_active=True)
        except User.DoesNotExist:
            raise CommandError("Unknown active administrator")
        if roles.role(user) not in (roles.OP, roles.VIEW):
            raise CommandError("Use setrole to assign a different role.")
        group, _ = Group.objects.get_or_create(name=OPERATORS)
        if remove:
            user.groups.remove(group)
        else:
            user.groups.add(group)
        audit(user, "Server control removed" if remove else "Server control granted")
        self.stdout.write("Operator access updated")
