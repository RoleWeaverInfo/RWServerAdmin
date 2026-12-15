# Validation and release status

Standalone preview prepared on December 15, 2026. The original Frozen North application and live server were not modified.

## Completed locally

- 67 Django application tests: existing authentication, account roles, invitations, player moderation, server controls and recovery behavior, plus initial-administrator setup, secure HTTPS configuration and loopback binding.
- 23 standalone tests: both configuration schemas; configurable Compose identity; native unit routing; shared Redis protection; journal parsing; stable service-start identity; native recovery restoration and failed-policy rollback; bounded systemd restart settings; marked cron blocks; Apache configuration generation; dependency hash validation; removal of Frozen North-specific application identifiers.
- Real HTTP smoke check through Waitress: login with CSRF and a session cookie, configurable world title, authenticated Controls and native Recovery pages, and anonymous access redirecting to login.
- Python syntax parsing, CLI help, bundled wheel SHA-256 verification and a release archive built from source/dependency folders only.

Tests ran with Python 3.12.10 on Windows. Docker/systemd operations in adapter tests are simulated; these results do not establish that real Linux installation, sudo policies, reboot recovery or Apache deployment work on every host.

Reproduce the portable checks in a fresh extracted source copy:

```sh
python3 -B test.py
python3 -B tests/http_smoke.py
python3 -B build.py
```

## Required staging acceptance before a stable release

Use disposable copies of worlds with no active players. Test a Docker Compose host and a native systemd host, each with normal-user and sudo-assisted hosting. Do not use the working production world as the first installation target.

1. Install with a different account, server name, module, paths, service names and ports. Confirm no live game service restarts during setup, and no inherited account or server data appears.
2. Verify login, every role, invitations, two-factor setup, CSRF/session handling and hostname rejection. Confirm the listening socket is loopback-only.
3. Confirm observed service identities and game roster before using controls. Start/stop/restart only the selected world; verify another world remains unchanged. Shared Redis must remain running.
4. Change the game name, settings and passwords on a disposable copy. Verify the actual game command line and changed Addon login. Induce a launcher mismatch and verify the previous configuration is restored.
5. Back up a stopped and a running world, verify the checksum and manifest, and perform a manual restore into a separate location.
6. Verify native journal permissions, service environment-file integration, selected Addon interpreter/source directory, console FIFO, kick/ban/unban and warning delivery. Missing or ambiguous console records must refuse actions.
7. Exercise policy changes and inheritance restoration, service crashes, deliberate stops, host reboot, lost SSH sessions, cron/user-service/system-service startup and user-manager lingering. Test native system controls only with root-owned unit definitions and the restricted helper.
8. Exercise HTTPS on a dedicated hostname with a real certificate, external HTTP redirect, login and authenticated actions. Check existing Apache sites and certificate renewal. Test configuration failure and rollback on a disposable host.
9. Remove the integration and verify game files, existing startup jobs, other services and other websites remain intact.

This preview has no automated upgrade/migration or uninstall command. The README documents manual preservation/removal. Broader Compose layouts (multiple configuration files, named volumes instead of required host bind mounts, replicas or remote contexts), arbitrary native launchers and non-systemd service managers require additional adapters or integration.
