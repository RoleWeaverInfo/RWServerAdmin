"""Run only inside the selected Role Weaver service as an authenticated local health probe."""

import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from roleweaver.dashboard_auth import probe_headers
from roleweaver import __version__

request = Request(
    "http://127.0.0.1:" + os.environ.get("RW_PROBE_PORT", "8743") + "/api/health", headers=probe_headers(Path(os.environ.get("RW_PROBE_CONFIG", "/data/config.json")))
)
with urlopen(request, timeout=5) as response:
    components = json.load(response)["components"]

bridge = components["bridge"]
workers = components.get("workers", {})
provider = components.get("provider", {})
expected = bridge.get("expected_protocols")
print(
    json.dumps(
        {
            "version": __version__,
            "states": {
                name: components.get(name, {}).get("state")
                for name in ("bridge", "workers", "redis", "database", "translations")
            },
            "heartbeat": bridge.get("heartbeat_age_seconds"),
            "plugins": {k: v is True for k, v in (bridge.get("plugins") or {}).items()},
            "protocols": (
                expected == bridge.get("observed_protocols") if expected else None
            ),
            "active": workers.get("active_replies"),
            "queue": workers.get("pending_commands"),
            "capacity": workers.get("ai_work_capacity"),
            "translations": components.get("translations", {}).get("queued"),
            "attempts": provider.get("attempts_last_hour"),
            "failures": provider.get("failures_last_hour"),
            "latency": provider.get("mean_duration_ms"),
        },
        allow_nan=False,
    )
)
