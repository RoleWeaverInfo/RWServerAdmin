import os
import secrets
from pathlib import Path
import installation

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT = BASE_DIR.parent
CONFIG = installation.read()
DATA = Path(os.environ.get("RWSA_DATA", ROOT / "data")).resolve()
METRICS = Path(os.environ.get("RWSA_METRICS", ROOT / "metrics")).resolve()
WORLD = os.environ.get("RWSA_WORLD", CONFIG.get("world", "Persistent World"))
BACKEND = CONFIG.get("backend", "compose")
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
keyfile = DATA / "signing.key"
if not keyfile.exists():
    try:
        with keyfile.open("x") as out:
            out.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
SECRET_KEY = keyfile.read_text().strip()
if len(SECRET_KEY) < 50:
    raise RuntimeError("Invalid application signing key")
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
if CONFIG.get("hostname"):
    ALLOWED_HOSTS.append(CONFIG["hostname"])
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_RWSA_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
ROOT_URLCONF = "console.urls"
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "console",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "console.views.PrivateHeaders",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA / "accounts.sqlite3",
        "OPTIONS": {"timeout": 10, "transaction_mode": "IMMEDIATE"},
    }
}
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.request",
            ]
        },
    }
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + name + "Validator", **opts}
    for name, opts in [
        ("UserAttributeSimilarity", {}),
        ("MinimumLength", {"OPTIONS": {"min_length": 12}}),
        ("CommonPassword", {}),
        ("NumericPassword", {}),
    ]
]
SESSION_COOKIE_NAME = "rwsa_session"
CSRF_COOKIE_NAME = "rwsa_csrf"
SESSION_COOKIE_AGE = 4 * 60 * 60
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_HTTPONLY = CSRF_COOKIE_HTTPONLY = True
SECURE_REFERRER_POLICY = "same-origin"
DATA_UPLOAD_MAX_MEMORY_SIZE = 16384
TIME_ZONE = "UTC"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
