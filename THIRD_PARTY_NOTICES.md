# Bundled dependencies

RWServerAdmin's code is distributed under the root LICENSE. The original licenses and notices for each dependency are preserved inside its wheel in `wheels/`, and are extracted to `deps/` during setup. Consult those files for the applicable terms.

| Dependency | Bundled version | License/notice location inside wheel |
| --- | --- | --- |
| asgiref | 3.13.0 | `asgiref-3.13.0.dist-info/licenses/LICENSE` |
| Django | 5.2.20 | `django-5.2.20.dist-info/licenses/LICENSE` and `LICENSE.python` |
| PyOTP | 2.12.5 | `pyotp-2.12.5.dist-info/licenses/LICENSE` |
| sqlparse | 0.6.1 | `sqlparse-0.6.1.dist-info/licenses/LICENSE` |
| typing_extensions | 4.16.0 | `typing_extensions-4.16.0.dist-info/licenses/LICENSE` |
| tzdata | 2026.6 | `tzdata-2026.6.dist-info/licenses/LICENSE` and `licenses/LICENSE_APACHE` |
| Waitress | 3.0.2 | `waitress-3.0.2.dist-info/LICENSE.txt` |

These are the pinned wheels from the existing RWServerAdmin build, verified against `app/requirements.txt`. This package contains no NWN game files, NWNX libraries, world module, HAKs, Addon installation, player database or server credentials.
