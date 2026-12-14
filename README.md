# RWServerAdmin

A private monitoring and administration dashboard for a Neverwinter Nights: Enhanced Edition persistent world running with the Role Weaver Server Addon. The first deployment targets The Frozen North. Each installation monitors one Docker Compose project.

## Using the dashboard

- **Overview** shows game uptime, restarts, player count, CPU, memory, disk space, game heartbeat and the status of NWN, Role Weaver and Redis. Select a metric for its graph. Use the arrow keys or point at the graph to inspect a sample.
- **Players** lists current characters, account names and seven days of logins and departures. Search by character or account. Moderation controls and IP addresses depend on your role.
- **Users** lets administrators invite, disable or re-enable dashboard users, change access levels and review access changes.
- **Role Weaver** shows the game bridge, workers, translation queue, NWNX plugins and provider activity. The time metric is the provider's reported mean request duration over the last hour.
- **Activity** shows the latest 250 join and departure events in the selected window. Filter by name or event type. The counts include every retained event in that range.
- **Controls** lets server operators manage the game, Role Weaver and private backups. Each action requires confirmation and your own RWServerAdmin password.
- **Startup & Recovery** lets operators configure boot and crash policies, plan maintenance with in-game warnings and review recovery history.
- **Account** opens from your name in the header. Review recent sign-ins, change your own password or add a time-based authenticator.

The collector runs every 15 seconds. The browser refreshes while visible. Graphs cover one hour, six hours, one day or seven days. Longer ranges use peak player counts and mean measurements per interval. New installations start with empty graphs. The dashboard flags samples older than a minute.

## Users and access

| Role | Monitoring | Kick, ban, unban | Services and settings | Login IPs and user management |
| --- | --- | --- | --- | --- |
| Viewer | Yes | — | — | — |
| Moderator | Yes | Yes | — | — |
| Operator | Yes | — | Yes | — |
| Administrator | Yes | Yes | Yes | Yes |

The host owner can set the first account's role with `docker exec rwserveradmin-web python3 -B manage.py setrole USERNAME Administrator`. Use the exact dashboard username. This ends that user's existing sessions. Sign back in. CLI invitations initially grant Viewer access.

Choose **Users → Invite user**, enter the intended username, select a role and confirm with your own password. Privately share the username and one-time code. The recipient needs their own private tunnel and must open `/setup/` within 20 minutes to set a password. Revoke unused codes from **Users**. Changing a role or disabling an account signs that person out and cancels their outstanding invitations. You cannot disable or demote yourself from this page. These roles are independent of player and DM access.

## Player moderation

Open **Players** and search **Online** or **Login history**. An administrator can use **Reveal** to inspect an IP when the server's connection and join records can be matched. Missing or ambiguous records are shown as unavailable. Times on this page use UTC.

- **Kick** disconnects the selected current login. The controller checks for a stale session, verifies the account against a fresh server status table and sends the numeric client ID.
- **Ban** blocks future connections under that exact account name. Kick separately to end an active session. A ban does not block other accounts using a shared IP.
- **Account bans → Unban** removes an exact name from the running world's ban list. Existing IP, key and wildcard restrictions remain under the owner's control.
- **Moderation log** shows the responsible dashboard user, time, account and outcome. If an operation cannot be verified, check the live roster or ban list before retrying.

These operations require the owner controller, the attached NWServer running with piped console input, and supported English [NWServer commands](https://nwn.wiki/pages/viewpage.action?pageId=53672645). The dashboard declines wildcard names, unsupported account characters, observed DM sessions and ambiguous targets. Do not grant untrusted users host or Docker access.

## Managing a world

Open **Controls** to see the observed player count, service states and current game settings. The host owner grants control access separately. Accounts without this permission keep their monitoring access.

1. Choose **Start**, **Stop** or **Restart** beside the game, the add-on or **All services**. Starting either application also starts Redis if needed. Stopping one leaves Redis running. The administrator dashboard stays available when the world stops.
2. For game changes, edit the server name, listing, slots, minimum and maximum levels, [difficulty and PvP](https://nwn.wiki/pages/viewpage.action?navigatingVersions=true&pageId=153452616), autosave interval or pause policy. **Review game settings** shows the differences. Save related changes together. A running game restarts once and disconnects players. A stopped game reads the changes on its next start. Requesting a public NWN listing leaves both dashboards private.
3. Under **Passwords**, select players, Dungeon Masters, the Role Weaver Addon dashboard or all three. Enter each new password twice. Game password changes affect the game like other settings. Changing the add-on password ends previous add-on dashboard logins. To change your own RWServerAdmin login, use **Account → Change my RWServerAdmin password**.
4. **Private backup** temporarily stops the attached game services, creates an archive on the host under the world's `backups/` directory, restores previously running services and verifies the archive. It contains private configuration and player data. Keep it private.
5. Before any interruption, ask players to save and leave. A roster based on logs can be incomplete. Check the target and impact in the review window, tick the acknowledgement and enter your personal RWServerAdmin password. Follow progress in **Recent operations**. If the connection drops, check the outcome there before retrying.

Only one operation runs at a time. Close any open terminal `rw-admin` menu first. The controller checks the selected deployment and the settings again before applying a change. The installed owner console handles configuration backups and recovery. Confirm service health if a change fails.

### Enable the optional controller

The private installation works in monitoring mode by default. Controls require the compatible Python `rw-admin` owner console on the host. This repository does not contain the deployment-specific console. Its reviewed version must support the service, validation, lock, settings and backup routines in `control_agent.py`. Check the owner, script contents, target world, project and SHA-256 digest independently before enabling it.

On the server, from the installation directory, replace the placeholders with the approved digest and administrator username.

```sh
cd "$HOME/RWServerAdmin"
umask 077
printf '%s\n' APPROVED_SHA256 > rw-admin.sha256
python3 -B app/deploy.py monitor
docker exec rwserveradmin-web python3 -B manage.py operator USERNAME
```

Repeat the last command with `--remove` to return an account to monitoring only. Normal invitations grant monitoring access. The helper runs separately as the world owner, accepts a fixed set of operations through an owner-only local socket and keeps the last 100 operation records in `control-history.json`. The page displays the latest 15. Records contain the initiating account, action, field names, time and result. Password values are omitted. Protect host access, the controller socket, application source, backups and account data.

Without the optional watchdog, run `python3 -B app/deploy.py monitor` after reboot to start the collector and any enabled controller. The local tunnel launcher for the test installation does this automatically. A changed owner console requires review and a new approved digest before restarting its controller. Check `control.log` if control access is unavailable. The controller is separate from the SSH terminal menu.

## Startup & Recovery

Operators and administrators can review each service's live Docker policy, restart count, host monitor, next restart and recent recovery events. Review changes and enter your own password. Settings take effect on the next controller check. A new installation leaves existing policies untouched, with no schedule or alerts.

### Start monitoring after a reboot

After enabling the controller, run these commands from the directory containing `app` as the same Linux account that runs the world. This requires a running cron service and permission to edit that account's crontab.

```sh
python3 -B app/watchdog.py enable
crontab -l
```

The watchdog backs up the previous user crontab privately, runs at boot and checks every minute. It starts missing collector and controller processes using their normal locks. An early check may run before Docker is ready. Check **Host monitor** again after two minutes. To remove just the managed jobs, run `python3 -B app/watchdog.py disable`. This leaves running processes and saved rules intact. Without user cron, start the helpers manually with `python3 -B app/deploy.py monitor`.

Docker must be running. The web container uses `unless-stopped`. If someone deliberately stopped the dashboard, the host operator can run `docker start rwserveradmin-web`. With the web and controller online, use **Controls** to start a stopped game or addon. A host power failure or stopped Docker daemon requires the server owner.

### Choose a service rule

| Rule | What happens |
| --- | --- |
| Existing Docker policy | Leaves Docker alone. Returning to this option restores the policy recorded before the first override. |
| Resume unless stopped | Restarts on exit and resumes at Docker startup unless deliberately stopped. |
| Always restart | Restarts on exit and comes back at Docker startup even after a manual stop. |
| Retry crashes only | Retries nonzero exits up to the selected limit, between 1 and 10. |
| Start at boot + retry crashes | Same retry limit. The controller also starts the service once per new Linux boot, even if previously stopped. This needs the host monitor. |
| Manual start only | No automatic starts or retries. |

Docker handles [crash retries](https://docs.docker.com/engine/containers/start-containers-automatically/). RWServerAdmin [updates the policy](https://docs.docker.com/reference/cli/docker/container/update/) on the selected container and reapplies managed policies after recreation. No Compose file is edited. A game or addon start can also start Redis. Check dependencies before choosing different startup modes. Unhealthy containers generate alerts without forcing a restart.

### Schedule maintenance

Choose daily or weekly, set a time and IANA zone such as `America/Edmonton`, and select the game, addon or both. The next restart uses the selected zone. History uses your browser time. Skip the next occurrence or restore it before the deadline. A skipped daylight-saving time is omitted and a repeated time runs once.

Scheduled restarts only affect running targets. An active game receives [server console announcements](https://nwn.wiki/pages/viewpage.action?pageId=53672645) at roughly 15, 10, 5 and 1 minute, then 30 and 10 seconds before maintenance. The controller cancels if a write fails, a target changes during the final countdown or too little warning was possible. This checks console writes, not individual player receipt. An open terminal `rw-admin` menu or another operation can prevent a restart. Check history and **Controls** after a missed window or incomplete restart.

Only administrators can add or remove a Discord webhook. Alerts cover detected failures, Docker retries and scheduled restart results, limited to one per minute. The host keeps the webhook in the private `recovery.json` alongside the last 100 events. Never share this file or crontab backups. Alerts cannot report a complete host or controller outage. Use external monitoring if needed.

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

### HTTPS planning

The private installation accepts localhost traffic. Keep the SSH tunnel until a dedicated HTTPS hostname is ready. For Apache, ask the site owner to confirm a trusted [TLS certificate and virtual host](https://httpd.apache.org/docs/2.4/ssl/ssl_howto.html), external HTTPS routing and permission to configure a [reverse proxy](https://httpd.apache.org/docs/2.4/howto/reverse_proxy.html) to `127.0.0.1:18763`. Keep the backend on loopback. A separate deployment change must set the exact allowed host, trusted proxy handling, secure cookies and cross-site request checks, then verify login and authenticated actions over HTTPS. Follow the [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/). Do not enter dashboard credentials over an unencrypted public HTTP connection.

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

The web container uses Docker's `unless-stopped` restart policy. The host collector runs separately. If the watchdog is disabled, run `monitor` again after a host reboot or when the host stops user processes on logout. The installer leaves host startup policy unchanged. For continuous collection the host owner can supervise the collector with an existing service manager using the following foreground command and the correct account and paths.

```sh
python3 -B "$HOME/RWServerAdmin/app/collector.py" --root /path/to/world --project exampleworld --metrics "$HOME/RWServerAdmin/metrics"
```

Only one collector can hold the metrics directory lock. To switch to supervision, first check that the PID in `collector.pid` still belongs to that collector and stop only that process. If samples become stale, check `collector.log`, Docker availability and the Compose labels. If only the game bridge is unavailable, check the Role Weaver service and its health endpoint.

## Data and boundaries

The read-only host collector checks Docker status, reads the host's CPU, RAM and filesystem statistics and asks the add-on for selected health fields. It never sends game commands. The dashboard uses the installed add-on image as a Python runtime in an independent container with a separate Docker network, read-only application and metrics mounts and its own writable account directory. It has no Docker socket or world directory mounted.

Player presence is reconstructed from standard join and departure messages in the current server run. It can differ from the game's roster if logs are rotated, incomplete or localized. Initial reads cover up to 30,000 log lines. When a gap is detected, the roster is marked partial and the count is withheld until the server confirms an empty world or a fresh game starts. Player events can predate the first monitoring sample. Missing history cannot be reconstructed from CPU or heartbeat values.

The metrics database retains seven days of samples and player events plus current sessions. Account activity is pruned to 30 days on account events and invitations. Protect the installation directory, especially `data/`, `metrics/` and `world.json`. Keep them outside Git. Login IPs are stored in the private metrics database for up to seven days and pruned during collection. The dashboard stores no raw game log, chat or connection keys. Staff changes are retained for 90 days with cleanup on subsequent changes. Dashboard account names and action outcomes appear in the private operation history. The repository contains no game module, player records or deployment configuration.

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
