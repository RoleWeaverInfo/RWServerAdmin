# RWServerAdmin

A private, read-only dashboard for a Neverwinter Nights: Enhanced Edition persistent world running with the Role Weaver Server Addon. The first deployment targets The Frozen North. Each installation monitors one Docker Compose project.

## Using the dashboard

- **Overview** shows game uptime, restarts, player count, CPU, memory, disk space, game heartbeat and the status of NWN, Role Weaver and Redis. Select a metric for its graph. Use the arrow keys or point at the graph to inspect a sample.
- **Players** lists observed characters, accounts, roles, join times and session lengths. Search by character or account.
- **Role Weaver** shows the game bridge, workers, translation queue, NWNX plugins and provider activity. The time metric is the provider's reported mean request duration over the last hour.
- **Activity** shows the latest 250 join and departure events in the selected window. Filter by name or event type. The counts include every retained event in that range.
- **Account** opens from your name in the header. Review your own recent sign-ins or add a time-based authenticator.

The collector runs every 15 seconds. The browser refreshes while visible. Graphs cover one hour, six hours, one day or seven days. Longer ranges use peak player counts and mean measurements per interval. New installations start with empty graphs. The dashboard flags samples older than a minute.

Stage one provides monitoring. Game controls, configuration changes, moderation, IP tracking and backups are outside this version.

## First installation

Use a Linux host with Python 3.11 or newer, pip, Docker, the `ss` command and a running Role Weaver Compose deployment. Run as the world operator with Docker access. The installer checks the project label, working directory and service names before starting anything. It expects the standard Compose names `PROJECT-nwserver-1`, `PROJECT-roleweaver-1` and `PROJECT-redis-1`, the add-on's local health endpoint and English NWN server messages in Docker logs.

Choose a new, private directory separate from the world. Replace the three example values with your Compose directory, project name and world title.

```sh
umask 077
mkdir -m 700 "$HOME/RWServerAdmin"
cd "$HOME/RWServerAdmin"
git clone https://github.com/RoleWeaverInfo/RWServerAdmin.git app
python3 -m pip download --only-binary=:all: --require-hashes -r app/requirements.txt -d wheels
python3 -B app/deploy.py install --root /path/to/world --project exampleworld --world "Example World"
docker exec rwserveradmin-web python3 -B manage.py invite
```

The last command prints a one-use invitation valid for 20 minutes. Give each administrator a separate invitation privately. There is no default account.

### Connect privately

From your own computer, open an SSH session with local forwarding. Replace the SSH account and host.

```sh
ssh -o ExitOnForwardFailure=yes -L 127.0.0.1:18763:127.0.0.1:18763 user@your-server
```

Keep the session open. Visit [account setup](http://127.0.0.1:18763/setup/) in your browser and enter the code, a username and a unique password of at least 12 characters. Use the [dashboard](http://127.0.0.1:18763/) for future visits. Sessions expire after four hours. Sign out before closing the SSH window.

The installer publishes the dashboard on the server's loopback interface only. HTTP on loopback is intended for a private SSH tunnel. Keep it off the public web. Do not forward the port through a router or proxy it from a public site.

## Operations

Run these from the server under the same Docker account.

```sh
cd "$HOME/RWServerAdmin"
docker ps --filter name=rwserveradmin-web
python3 -B app/deploy.py monitor
docker exec rwserveradmin-web python3 -B manage.py invite
docker exec rwserveradmin-web python3 -B manage.py changepassword USERNAME
docker exec rwserveradmin-web python3 -B manage.py revoke USERNAME
```

Use the command for the task you need. `monitor` starts a detached collector if one is not running. `revoke` disables that administrator, invalidates their sessions and removes password access. If an authenticator is lost, revoke the old account and invite a new one. The operator can stop and start the dashboard with `docker stop rwserveradmin-web` and `docker start rwserveradmin-web`. This leaves the collector and game alone.

The web container uses Docker's `unless-stopped` restart policy. The host collector runs separately. After a host reboot, or if the host stops user processes on logout, run `monitor` again. The installer leaves host startup policy unchanged. For continuous collection the host owner can supervise the collector with an existing service manager using the following foreground command and the correct account and paths.

```sh
python3 -B "$HOME/RWServerAdmin/app/collector.py" --root /path/to/world --project exampleworld --metrics "$HOME/RWServerAdmin/metrics"
```

Only one collector can hold the metrics directory lock. To switch to supervision, first check that the PID in `collector.pid` still belongs to that collector and stop only that process. If samples become stale, check `collector.log`, Docker availability and the Compose labels. If only the game bridge is unavailable, check the Role Weaver service and its health endpoint.

## Data and boundaries

The host collector checks Docker status, reads the host's CPU, RAM and filesystem statistics and asks the add-on for selected health fields. It never sends game commands. The dashboard uses the installed add-on image as a Python runtime in an independent container with a separate Docker network, read-only application and metrics mounts and its own writable account directory. It has no Docker socket or world directory mounted.

Player presence is reconstructed from standard join and departure messages in the current server run. It can differ from the game's roster if logs are rotated, incomplete or localized. Initial reads cover up to 30,000 log lines. When a gap is detected, the roster is marked partial and the count is withheld until the server confirms an empty world or a fresh game starts. Player events can predate the first monitoring sample. Missing history cannot be reconstructed from CPU or heartbeat values.

The metrics database retains seven days of samples and player events plus current sessions. Account activity is pruned to 30 days on account events and invitations. Protect the installation directory, especially `data/`, `metrics/` and `world.json`. Keep them outside Git. The dashboard retains no raw game log, chat, player IPs or connection keys. The repository contains no game module, player records or deployment configuration.

## Local development

In a Python 3.11+ virtual environment from the checkout, run

```sh
python -m pip install --require-hashes -r requirements.txt
python manage.py test
python manage.py migrate
python manage.py invite
python manage.py serve
```

Visit the setup URL above. The local server binds to loopback. It shows a waiting state until a collector supplies samples. `RWSA_DATA`, `RWSA_METRICS` and `RWSA_WORLD` override the account directory, metrics directory and displayed title. The default directories are under `~/.rwserveradmin/`. Reserve `RWSA_CONTAINER` for the installer's isolated container configuration.
