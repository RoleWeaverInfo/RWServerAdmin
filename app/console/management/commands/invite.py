import hashlib
import secrets
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.contrib.sessions.models import Session
from django.utils import timezone
from console.models import Invitation, LoginEvent


class Command(BaseCommand):
    help = "Create one administrator invitation valid for 20 minutes"

    def handle(self, **kwargs):
        now = timezone.now()
        Session.objects.filter(expire_date__lte=now).delete()
        LoginEvent.objects.filter(when__lt=now - timedelta(days=30)).delete()
        Invitation.objects.filter(expires__lte=now).delete()
        code = secrets.token_urlsafe(18)
        Invitation.objects.create(
            digest=hashlib.sha256(code.encode()).hexdigest(),
            expires=now + timedelta(minutes=20),
        )
        self.stdout.write(code)
