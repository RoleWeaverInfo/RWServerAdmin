from django.core.management.base import BaseCommand
from django.core.wsgi import get_wsgi_application
from waitress import serve
from django.conf import settings


class Command(BaseCommand):
    help = "Start the private dashboard"

    def handle(self, **kwargs):
        host, port = "127.0.0.1", settings.CONFIG.get("port", 18763)
        serve(
            get_wsgi_application(),
            host=host,
            port=port,
            threads=4,
            max_request_body_size=16384,
            max_request_header_size=16384,
            expose_tracebacks=False,
            ident="RWServerAdmin",
        )
