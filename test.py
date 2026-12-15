"""Run portable regression/adapter tests without touching a server."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / "app"))
import deploy
deploy.dependencies()
sys.path.insert(0, str(BASE / "deps"))

with tempfile.TemporaryDirectory(prefix="rwsa-tests-") as temp:
    os.environ.update(DJANGO_SETTINGS_MODULE="console.settings", RWSA_DATA=str(Path(temp)/"data"), RWSA_METRICS=str(Path(temp)/"metrics"))
    import django
    django.setup()
    from django.test.runner import DiscoverRunner
    failures = DiscoverRunner(verbosity=1).run_tests(["console"])
    suite = unittest.defaultTestLoader.discover(str(BASE / "tests"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(bool(failures) or not result.wasSuccessful())
