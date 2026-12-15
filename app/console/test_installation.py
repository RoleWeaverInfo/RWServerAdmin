from io import StringIO
from unittest.mock import patch
from django.contrib.auth.models import User
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from console import roles
import importlib.util
import os
from pathlib import Path
from django.test import SimpleTestCase


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Bootstrap(TestCase):
    def test_first_owner_gets_admin_role_and_hashed_password(self):
        password = "violet-bridge-forest-4926"
        with patch("builtins.input", return_value="worldowner"), patch("getpass.getpass", return_value=password):
            call_command("bootstrap", stdout=StringIO())
        user = User.objects.get(username="worldowner")
        self.assertEqual(roles.role(user), roles.ADMIN)
        self.assertTrue(user.check_password(password))
        self.assertFalse(user.is_superuser)
        self.assertNotEqual(user.password, password)

    def test_does_not_reset_existing_accounts(self):
        User.objects.create_user("existing", password="original", is_staff=True)
        with self.assertRaises(CommandError):
            call_command("bootstrap", stdout=StringIO())
        self.assertTrue(User.objects.get(username="existing").check_password("original"))

    def test_password_mismatch_creates_nothing(self):
        with patch("builtins.input", return_value="worldowner"), patch("getpass.getpass", side_effect=["one", "two"]), self.assertRaises(CommandError):
            call_command("bootstrap", stdout=StringIO())
        self.assertFalse(User.objects.exists())


class HostingSettings(SimpleTestCase):
    @override_settings(CONFIG={"port": 19999})
    def test_standalone_listener_always_uses_loopback(self):
        with patch.dict(os.environ, RWSA_CONTAINER="1"), patch("console.management.commands.serve.serve") as serve:
            call_command("serve")
        self.assertEqual(serve.call_args.kwargs["host"], "127.0.0.1")
        self.assertEqual(serve.call_args.kwargs["port"], 19999)

    def test_public_mode_sets_exact_host_proxy_header_and_secure_cookies(self):
        path = Path(__file__).with_name("settings.py")
        spec = importlib.util.spec_from_file_location("standalone_test_settings", path)
        module = importlib.util.module_from_spec(spec)
        with patch("installation.read", return_value={"hostname": "admin.example.org", "world": "Another World"}):
            spec.loader.exec_module(module)
        self.assertEqual(module.WORLD, "Another World")
        self.assertEqual(module.ALLOWED_HOSTS, ["127.0.0.1", "localhost", "admin.example.org"])
        self.assertEqual(module.SECURE_PROXY_SSL_HEADER, ("HTTP_X_RWSA_PROTO", "https"))
        self.assertTrue(module.SESSION_COOKIE_SECURE)
        self.assertTrue(module.CSRF_COOKIE_SECURE)
        self.assertTrue(module.SECURE_SSL_REDIRECT)
