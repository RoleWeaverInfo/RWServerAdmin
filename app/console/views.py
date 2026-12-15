import hashlib
import time
from datetime import timedelta
import pyotp
from django import forms
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.forms import UserCreationForm
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from . import roles
import telemetry
from .models import Authenticator, Invitation, LoginEvent


class PrivateHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        return response


def page(request, name, **kwargs):
    level = roles.role(request.user)
    return render(
        request,
        name + ".html",
        {
            "world": settings.WORLD,
            "backend": settings.BACKEND,
            "shared_redis": settings.CONFIG.get("manage_redis", True) is False,
            "level": level,
            "can_admin": level == roles.ADMIN,
            "can_moderate": level in (roles.ADMIN, roles.MOD),
            "can_operate": level in (roles.ADMIN, roles.OP),
            **kwargs,
        },
    )


@require_GET
def asset(request, name):
    if name not in {
        "style.css",
        "console.js",
        "controls.js",
        "controls.css",
        "recovery.css",
        "recovery.js",
        "manage.css",
        "manage.js",
        "range.svg",
        "mark.svg",
        "rwserveradmin-splash.png",
    }:
        raise Http404()
    return FileResponse(
        (settings.BASE_DIR / "assets" / name).open("rb"),
        content_type={
            "css": "text/css",
            "js": "application/javascript",
            "svg": "image/svg+xml",
            "png": "image/png",
        }[name.split(".")[-1]],
    )


def allowed(request):
    return request.user.is_authenticated and request.user.is_staff


def audit(user, action):
    now = timezone.now()
    LoginEvent.objects.create(username=user.username, action=action)
    LoginEvent.objects.filter(when__lt=now - timedelta(days=30)).delete()
    Session.objects.filter(expire_date__lte=now).delete()


def limited(label, limit, seconds=300):
    # One Waitress process. A fixed-window counter for each form and principal.
    key = hashlib.sha256(label.encode()).hexdigest()
    if cache.add(key, 1, timeout=seconds):
        return False
    try:
        return cache.incr(key) > limit
    except ValueError:
        return False


def throttle():
    return HttpResponse(
        "Too many attempts. Please wait five minutes and try again.", status=429
    )


def verify(secret, code):
    return (
        len(code) == 6
        and code.isascii()
        and code.isdigit()
        and pyotp.TOTP(secret).verify(code)
    )


def correct_code(user, code):
    auth = Authenticator.objects.filter(user=user).first()
    if not auth:
        return True
    step = int(time.time()) // 30
    return (
        verify(auth.secret, code)
        and Authenticator.objects.filter(pk=auth.pk, counter__lt=step).update(
            counter=step
        )
        == 1
    )


@require_http_methods(["GET", "POST"])
def signin(request):
    if allowed(request):
        return redirect("/")
    error = ""
    if request.method == "POST":
        username = request.POST.get("username", "").strip()[:150]
        if limited("signin", 60) or limited("user:" + username.casefold(), 10):
            return throttle()
        user = authenticate(
            request, username=username, password=request.POST.get("password", "")
        )
        if (
            user
            and user.is_staff
            and correct_code(user, request.POST.get("code", "").strip())
        ):
            login(request, user)
            audit(user, "Signed in")
            return redirect("/")
        error = "Check your username, password and any authenticator code."
    return page(request, "auth", error=error)


class SetupForm(UserCreationForm):
    invitation = forms.CharField(max_length=64, widget=forms.PasswordInput)

    def clean_invitation(self):
        digest = hashlib.sha256(self.cleaned_data["invitation"].encode()).hexdigest()
        if not Invitation.objects.filter(
            pk=digest, expires__gt=timezone.now()
        ).exists():
            raise forms.ValidationError("This invitation has expired or is invalid.")
        return digest


@require_http_methods(["GET", "POST"])
def setup(request):
    if allowed(request):
        return redirect("/")
    form = SetupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if limited("invite", 20):
            return throttle()
        if form.is_valid():
            with transaction.atomic():
                invite = (
                    Invitation.objects.select_related("issued_by")
                    .filter(
                        pk=form.cleaned_data["invitation"], expires__gt=timezone.now()
                    )
                    .first()
                )
                if (
                    invite
                    and (
                        not invite.requested_user
                        or invite.requested_user == form.cleaned_data["username"]
                    )
                    and (
                        (not invite.issued_by_id and invite.level == roles.VIEW)
                        or (
                            invite.issued_by_id
                            and roles.role(invite.issued_by) == roles.ADMIN
                        )
                    )
                ):
                    invite.delete()
                    user = form.save(commit=False)
                    user.is_staff = True
                    user.save()
                    roles.assign(user, invite.level)
                    login(request, user)
                    audit(user, "Account created")
                    return redirect("/")
                form.add_error(
                    "invitation",
                    "Check your invitation code and the assigned username.",
                )
    return page(request, "auth", setup=True, form=form)


@require_POST
def signout(request):
    if allowed(request):
        audit(request.user, "Signed out")
    logout(request)
    return redirect("/login/")


@require_http_methods(["GET", "POST"])
def account(request):
    if not allowed(request):
        return redirect("/login/")
    enabled = Authenticator.objects.filter(user=request.user).exists()
    error = ""
    if not enabled:
        if "seed" not in request.session:
            request.session["seed"] = pyotp.random_base32()
        if request.method == "POST":
            if limited("totp:" + request.user.username, 8):
                return throttle()
            seed = request.session["seed"]
            if request.user.check_password(request.POST.get("password", "")) and verify(
                seed, request.POST.get("code", "").strip()
            ):
                Authenticator.objects.get_or_create(
                    user=request.user,
                    defaults=dict(secret=seed, counter=int(time.time()) // 30),
                )
                del request.session["seed"]
                audit(request.user, "Authenticator enabled")
                return redirect("/account/")
            error = "Check your password and the current six-digit code."
    return page(
        request,
        "account",
        enabled=enabled,
        error=error,
        seed=request.session.get("seed") if not enabled else None,
        logins=LoginEvent.objects.filter(username=request.user.username).order_by(
            "-when"
        )[:10],
    )


@require_GET
def home(request):
    if not allowed(request):
        return redirect("/login/")
    return page(request, "home")


@require_GET
def snapshot(request):
    if not allowed(request):
        return JsonResponse({"error": "Sign in required"}, status=401)
    window = request.GET.get("range", "1h")
    if window not in telemetry.RANGES:
        return JsonResponse({"error": "Unknown time range"}, status=400)
    state = telemetry.read(settings.METRICS, window)
    if state is None:
        return JsonResponse({"waiting": True}, status=503)
    return JsonResponse(state, json_dumps_params={"allow_nan": False})
