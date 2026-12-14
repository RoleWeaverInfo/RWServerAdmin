import os
from django.core.management.base import BaseCommand
from django.core.wsgi import get_wsgi_application
from waitress import serve


class Command(BaseCommand):
    help = "Start the private dashboard"

    def handle(self, **kwargs):
        # Container use requires loopback-only port publishing on a dedicated network.
        host, port = (
            ("0.0.0.0", 8080)
            if os.getenv("RWSA_CONTAINER") == "1"
            else ("127.0.0.1", 18763)
        )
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
