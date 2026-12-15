"""Exercise real loopback HTTP login and protected pages in a fresh source checkout."""
import http.cookiejar
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import threading
import urllib.parse
import urllib.request

BASE = Path(__file__).resolve().parents[1]


def main():
    if (BASE / "world.json").exists():
        raise SystemExit("Run this check in an unconfigured source copy, not an installed world.")
    sys.path[:0] = [str(BASE / "app"), str(BASE / "deps")]
    with tempfile.TemporaryDirectory(prefix="rwsa-http-") as temp:
        os.environ.update(DJANGO_SETTINGS_MODULE="console.settings", RWSA_DATA=str(Path(temp)/"data"),
                          RWSA_METRICS=str(Path(temp)/"metrics"), RWSA_WORLD="Example Persistent World")
        import django
        django.setup()
        from django.core.management import call_command
        from django.contrib.auth.models import User
        from django.core.wsgi import get_wsgi_application
        from django.test import override_settings
        from console import roles
        from waitress import create_server
        call_command("migrate", verbosity=0)
        password = secrets.token_urlsafe(24)
        user = User.objects.create_user("sampleowner", password=password, is_staff=True)
        roles.assign(user, roles.ADMIN)
        server = create_server(get_wsgi_application(), host="127.0.0.1", port=0, threads=2)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        origin = "http://127.0.0.1:" + str(server.effective_port)
        jar = http.cookiejar.CookieJar()
        client = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
        try:
            login = client.open(origin + "/login/", timeout=5).read().decode()
            token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', login)[1]
            body = urllib.parse.urlencode(dict(username="sampleowner", password=password, csrfmiddlewaretoken=token)).encode()
            response = client.open(urllib.request.Request(origin + "/login/", body), timeout=5)
            home = response.read().decode()
            assert "Example Persistent World" in home and "sampleowner" in home
            assert "default-src 'self'" in response.headers["Content-Security-Policy"]
            assert any(cookie.name == "rwsa_session" for cookie in jar)
            controls = client.open(origin + "/controls/", timeout=5).read().decode()
            assert "Game settings" in controls
            with override_settings(BACKEND="systemd"):
                recovery = client.open(origin + "/recovery/", timeout=5).read().decode()
                assert "Start at boot only" in recovery and 'value="unless-stopped"' not in recovery
            anonymous = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            redirect = anonymous.open(origin + "/controls/", timeout=5)
            assert redirect.url.endswith("/login/")
        finally:
            server.close()
            server.task_dispatcher.shutdown()
            from django.db import connections
            connections.close_all()
    print("Real HTTP smoke check passed: login, session, world name, protected pages and native recovery labels.")


if __name__ == "__main__":
    main()
