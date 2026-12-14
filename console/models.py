from django.db import models


class Invitation(models.Model):
    digest = models.CharField(max_length=64, primary_key=True)
    expires = models.DateTimeField()
    requested_user = models.CharField(max_length=150, default="")
    level = models.CharField(max_length=20, default="Viewer")
    issued_by = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, null=True, blank=True
    )


class StaffEvent(models.Model):
    when = models.DateTimeField(auto_now_add=True)
    actor = models.CharField(max_length=150)
    target = models.CharField(max_length=150)
    action = models.CharField(max_length=60)


class LoginEvent(models.Model):
    when = models.DateTimeField(auto_now_add=True)
    username = models.CharField(max_length=150)
    action = models.CharField(max_length=40)


class Authenticator(models.Model):
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE)
    secret = models.CharField(max_length=64)
    counter = models.BigIntegerField()
