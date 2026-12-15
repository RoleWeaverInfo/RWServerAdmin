# Using RWServerAdmin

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

The host owner can set the first account's role with `./rwsa manage setrole USERNAME Administrator`. Use the exact dashboard username. This ends that user's existing sessions. Sign back in. CLI invitations initially grant Viewer access.

Choose **Users → Invite user**, enter the intended username, select a role and confirm with your own password. Privately share the username and one-time code. The recipient needs their own private tunnel and must open `/setup/` within 20 minutes to set a password. Revoke unused codes from **Users**. Changing a role or disabling an account signs that person out and cancels their outstanding invitations. You cannot disable or demote yourself from this page. These roles are independent of player and DM access.

## Player moderation

Open **Players** and search **Online** or **Login history**. An administrator can use **Reveal** to inspect an IP when the server's connection and join records can be matched. Missing or ambiguous records are shown as unavailable. Times on this page use UTC.

- **Kick** disconnects the selected current login. The controller checks for a stale session, verifies the account against a fresh server status table and sends the numeric client ID.
- **Ban** blocks future connections under that exact account name. Kick separately to end an active session. A ban does not block other accounts using a shared IP.
- **Account bans → Unban** removes an exact name from the running world's ban list. Existing IP, key and wildcard restrictions remain under the owner's control.
- **Moderation log** shows the responsible dashboard user, time, account and outcome. If an operation cannot be verified, check the live roster or ban list before retrying.

These operations require the owner controller, the attached NWServer running with piped console input, and supported English [NWServer commands](https://nwn.wiki/pages/viewpage.action?pageId=53672645). The dashboard declines wildcard names, unsupported account characters, observed DM sessions and ambiguous targets. Do not grant untrusted users host or Docker access.

## Managing a world

Open **Controls** to see the observed player count, service states and current game settings. Setup creates the first Administrator account; administrators grant access through Users. Accounts without this permission keep their monitoring access.

1. Choose **Start**, **Stop** or **Restart** beside the game, the add-on or **All services**. Starting either application also starts a dedicated managed Redis if needed. Shared Redis is monitored only and must already be available. Stopping one application leaves Redis running. The administrator dashboard stays available when the world stops.
2. For game changes, edit the server name, listing, slots, minimum and maximum levels, [difficulty and PvP](https://nwn.wiki/pages/viewpage.action?navigatingVersions=true&pageId=153452616), autosave interval or pause policy. **Review game settings** shows the differences. Save related changes together. A running game restarts once and disconnects players. A stopped game reads the changes on its next start. Requesting a public NWN listing leaves both dashboards private.
3. Under **Passwords**, select players, Dungeon Masters, the Role Weaver Addon dashboard or all three. Enter each new password twice. Game password changes affect the game like other settings. Changing the add-on password ends previous add-on dashboard logins. To change your own RWServerAdmin login, use **Account → Change my RWServerAdmin password**.
4. **Private backup** temporarily stops the attached game services, creates an archive on the host under RWServerAdmin's `backups/` directory, restores previously running services and verifies the archive. It contains private configuration and player data. Keep it private.
5. Before any interruption, ask players to save and leave. A roster based on logs can be incomplete. Check the target and impact in the review window, tick the acknowledgement and enter your personal RWServerAdmin password. Follow progress in **Recent operations**. If the connection drops, check the outcome there before retrying.

Only one operation runs at a time. Close any open terminal `rw-admin` menu first. The controller checks the selected deployment and the settings again before applying a change. The installed owner console handles configuration backups and recovery. Confirm service health if a change fails.


## Startup and recovery

Use Startup & Recovery to choose service policies and scheduled maintenance. The controls differ for Docker Compose and systemd; see [native integration](NATIVE.md). Existing policies are retained initially. Maintenance requires a working game console and enough time for in-game warnings. Confirm every change with your own RWServerAdmin password.

## Monitoring limitations

Player history is reconstructed from standard English join/departure logs. Missing or ambiguous records remain unavailable. Graphs and player events retain seven days of history; dashboard account activity is pruned after 30 days. Raw chat and connection keys are not stored. Read the [installation guide](../README.md) for startup, backups, HTTPS and host commands.
