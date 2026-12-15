"""Create the initial administrator from the owner's terminal."""
import getpass
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from console import roles

class Command(BaseCommand):
    help = "Create the first RWServerAdmin account interactively"

    def handle(self, **kwargs):
        if User.objects.filter(is_staff=True, is_active=True).exists():
            raise CommandError("An account already exists. Use Users in the dashboard or setrole from this terminal.")
        username = input("First administrator username: ").strip()
        user = User(username=username, is_staff=True)
        try:
            user.full_clean(exclude=["password"])
            password = getpass.getpass("Password (at least 12 characters): ")
            if password != getpass.getpass("Repeat password: "):
                raise CommandError("Passwords did not match.")
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from None
        with transaction.atomic():
            user.set_password(password)
            user.save()
            roles.assign(user, roles.ADMIN)
        self.stdout.write("Administrator created. Sign in to RWServerAdmin.")
