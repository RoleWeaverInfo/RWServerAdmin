# RWServerAdmin — standalone release 1.0.0

Optional administration for an existing Neverwinter Nights: Enhanced Edition persistent world using the Role Weaver Server Addon. Install this package separately from the game and Addon. Each installation manages one world. Multiple installations can use different world IDs and private ports.

Includes monitoring, player activity and moderation, dashboard users and roles, game settings and passwords, service controls, verified private backups, startup rules, crash policies and scheduled maintenance. The `rw-admin` owner console is included under `helpers/`; no Frozen North files, accounts or addresses are required.

**Validation:** automated tests and a real HTTP login/access check pass. Live Linux Docker/systemd, reboot, sudo and Apache acceptance checks remain pending. Test your configuration on staging before connecting a production world. See [VALIDATION.md](docs/VALIDATION.md).

## Requirements

- Linux, Python 3.11 or newer with SQLite and standard-library modules, and an existing working Addon/world.
- The normal account that owns the world and Addon files. Do not run setup as root. Sudo is requested only for explicitly selected system integration.
- Docker Compose v2 with three configured services, **or** systemd units for the native game, Addon and Redis. Docker is not required for the systemd backend or for RWServerAdmin itself.
- A launcher that consumes the documented `NWN_*` environment settings. Custom launchers need this integration before game settings can be managed. [Native setup](docs/NATIVE.md) explains the contract and optional console connection.
- English NWServer log messages. Moderation needs a writable game-console pipe and readable logs; monitoring does not reconstruct missing history.

Python dependencies are included as hash-checked wheels. Installation does not download Python packages or run package installers, and does not install NWN, NWNX, Docker, Redis or the Addon.

## Install as the world owner

Extract the archive to a new directory **outside** your world, for example `~/RWServerAdmin`. Keep that directory at its final location.

```sh
cd "$HOME/RWServerAdmin"
chmod 700 .
chmod 700 rwsa setup.sh
bash setup.sh
```

Setup asks for the server display name, backend, world directory and module, service names, private ports and existing configuration paths. It verifies the selected deployment, installs the owner helpers, creates RWServerAdmin's own account database, and prompts for the first administrator's username and password. There is no default login. Existing game services are not restarted during installation.

Use the actual Compose project working directory and original Compose file; an unrelated copy is rejected. Service names can differ from `nwserver`, `roleweaver` and `redis`. Each must map to one existing container. Persistent storage uses host bind mounts. Multiple Compose files, replicas and remote Docker contexts are not supported by this release.

For repeatable installation, edit a copy of [compose.json](examples/compose.json) or [systemd.json](examples/systemd.json), then run:

```sh
bash setup.sh --config /path/to/my-world.json --startup cron
```

Select additional backup inputs such as custom game launchers, plugin directories or a dedicated Redis data directory. Do not include the RWServerAdmin directory or a parent of it. Shared Redis is monitored but is never stopped, restarted or backed up by this package.

The display name labels RWServerAdmin. Change the actual NWN server name through **Controls → Game settings**; that change restarts a running game after confirmation.

## Private use without sudo

The dashboard listens only on `127.0.0.1`. On the Linux host:

```sh
./rwsa connect --ssh game@your-server
```

It prints the SSH command and browser URL with your selected port. Run that SSH command on your own computer and leave it open. The default is:

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18763:127.0.0.1:18763 game@your-server
```

Open `http://127.0.0.1:18763/`. If that local port is busy, change only the first port in the forwarding rule and use the matching browser URL.

Choose one startup method:

```sh
./rwsa service --scope cron
# or, if this account has a working systemd user manager:
./rwsa service --scope user
```

Cron adds only a marked block to this user's existing crontab, saves a private backup, starts the supervisor at boot and checks it each minute. It requires the host's cron service and permission to use crontab. User systemd services need account lingering to run without a login; a host administrator can enable it with `sudo loginctl enable-linger ACCOUNT`. A host that forcibly ends user processes and offers neither cron nor lingering requires help from its owner.

The no-sudo mode can control services and files this account already owns. It does not grant new privileges. Shared/system Redis remains outside its control.

## Service hosting with sudo

```sh
./rwsa service --scope system
```

This installs a system service named `rwserveradmin-WORLDID.service`, running the dashboard, collector and controller as the normal world owner. It does not run the web application as root. If native user units are selected, it also enables lingering and starts that account's user service manager so they can be managed without an SSH login. To manage native system units, use the optional [restricted system controls](docs/NATIVE.md#system-units-and-sudo).

For public browser access, prepare a dedicated DNS hostname and a valid TLS certificate. On Debian/Ubuntu with Apache already installed:

```sh
./rwsa https --hostname admin.example.org \
  --certificate /etc/letsencrypt/live/admin.example.org/fullchain.pem \
  --key /etc/letsencrypt/live/admin.example.org/privkey.pem
```

Review the generated Apache site in `generated/`. Repeat the command with `--apply` to install and enable that separate site. It enables Apache's SSL/proxy modules, checks the Apache configuration, enables the exact hostname and secure cookies in RWServerAdmin, restarts RWServerAdmin, and reloads Apache. HTTP redirects to HTTPS. The backend stays on loopback. Existing virtual hosts are not replaced. An existing site with the same name is refused.

DNS, certificate issuance/renewal and firewall changes are managed by the host owner. Setup does not obtain a certificate or open ports. After enabling HTTPS, sign in through the HTTPS hostname; private HTTP cookies are no longer used. [HTTPS details and rollback](docs/HTTPS.md).

## Host commands

| Command | Purpose |
| --- | --- |
| `./rwsa check` | Verify world identity, web response, controller and recent monitoring data |
| `./rwsa start` / `stop` / `restart` | Manage RWServerAdmin, leaving game service state alone |
| `./rwsa account` | Finish initial administrator creation if setup was interrupted |
| `./rwsa admin` | Open the bundled interactive owner console |
| `./rwsa admin status` | Show game/Add-on/Redis health |
| `./rwsa admin backup` | Confirm and make a verified private world backup |
| `./rwsa manage invite` | Generate a Viewer invitation valid for 20 minutes |
| `./rwsa manage setrole USERNAME Administrator` | Promote an existing dashboard user |
| `./rwsa manage changepassword USERNAME` | Reset a dashboard password interactively |
| `./rwsa manage revoke USERNAME` | Revoke dashboard access |

Users can invite colleagues through the dashboard; RWServerAdmin does not send email. Share invitations privately through your own chosen channel. Each person gets their own account. [Dashboard guide](docs/USER_GUIDE.md).

## Private state, updates and removal

Keep the whole installation private. `data/` contains dashboard accounts and its signing key; `metrics/` contains telemetry and the controller socket. `world.json` contains installation paths. Logs, controller history, recovery rules and native policy restoration records live beside them. World backups are under `backups/owner-*`; each has an archive, SHA-256 checksum and a manifest mapping archive names to original locations. Backups exclude Docker images and shared Redis, and are not a substitute for off-host copies. Restore manually on staging first. RWServerAdmin's account/metrics databases need their own backup.

Setup refuses to reinstall over a configured directory. Preserve its private state and test updates separately; an automated upgrade/migration command is not included yet.

To remove startup integration, first disable the selected `rwserveradmin-WORLDID.service` with `systemctl --user disable --now` or `sudo systemctl disable --now`, or remove just the matching `# BEGIN RWServerAdmin WORLDID` cron block using `crontab -e`. Stop any manually launched instance with `./rwsa stop`. Delete only this package's service file, then run the matching daemon-reload. Remove only its Apache site and reload after `configtest`. For native policies, first select **Existing service policy** while controls still work; otherwise retain the saved restoration records. Remove optional sudo files as documented in NATIVE.md. Archive private state before deleting the installation. Game and Addon files remain in their own locations.

Reference behavior: [Django HTTPS proxy settings](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header), [Apache reverse proxy](https://httpd.apache.org/docs/2.4/howto/reverse_proxy.html), [systemd service rules](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html).
