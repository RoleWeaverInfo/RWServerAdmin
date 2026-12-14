from django.db import models


class Invitation(models.Model):
    digest = models.CharField(max_length=64, primary_key=True)
    expires = models.DateTimeField()


class LoginEvent(models.Model):
    when = models.DateTimeField(auto_now_add=True)
    username = models.CharField(max_length=150)
    action = models.CharField(max_length=40)


class Authenticator(models.Model):
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE)
    secret = models.CharField(max_length=64)
    counter = models.BigIntegerField()
