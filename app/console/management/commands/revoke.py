from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User
from console.models import LoginEvent


class Command(BaseCommand):
    help = "Disable an administrator account and invalidate its sessions"

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, username, **kwargs):
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            raise CommandError("Unknown account")
        user.is_active = False
        user.set_unusable_password()
        user.save()
        LoginEvent.objects.create(username=user.username, action="Account disabled")
