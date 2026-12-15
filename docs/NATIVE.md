# Native Linux/systemd integration

RWServerAdmin attaches to existing units. It does not convert or replace game services automatically. The game and Addon must run as the account installing RWServerAdmin. Redis may be a shared, root-managed service with `manage_redis: false`. This is a normal configuration.

## Connect the game settings

1. Copy `examples/game.env.example` to a private `game.env` in the world directory. Replace every example with the world's existing settings, module and distinct player/DM passwords. Use `chmod 600 game.env`. The file uses one `NAME='value'` line per setting; multiline values, shell expansion and duplicate settings are not supported.
2. Add `EnvironmentFile=/absolute/path/to/game.env` to the existing game service, through that service's usual configuration process. Keep its existing working directory, NWNX environment, permissions and other dependencies.
3. Adapt its existing launcher so the `NWN_*` values become the corresponding NWServer command-line arguments. The optional `helpers/native-launch.py` illustrates direct NWServer launch and a console FIFO. It is a sample for integration, not a replacement for every NWNX launcher. Preserve all NWNX-specific setup.
4. Reload the appropriate service manager and restart the game during an agreed maintenance window. Verify the world normally, then run RWServerAdmin setup. Settings changes are checked against the real NWServer command line inside the selected service's cgroup; a mismatch triggers restoration of the prior environment file.

The exact settings are `NWN_SERVERNAME`, `NWN_PUBLICSERVER`, `NWN_MAXCLIENTS`, `NWN_MINLEVEL`, `NWN_MAXLEVEL`, `NWN_DIFFICULTY`, `NWN_PVP`, `NWN_AUTOSAVEINTERVAL`, `NWN_PAUSEANDPLAY`, `NWN_PLAYERPASSWORD` and `NWN_DMPASSWORD`. `NWN_MODULE` identifies the attached world. The game must be represented by an existing unit even when stopped.

## Addon paths and logs

Use the Addon's actual `config.json` and the Python interpreter from its installed virtual environment. That interpreter must be able to import `roleweaver`. The current standalone Addon often keeps its state under `~/.local/share/roleweaver/WORLDID`; inspect its service's `ExecStart` rather than assuming a release directory. If its source is added through `PYTHONPATH`, set optional `addon_pythonpath` in RWServerAdmin's configuration to that source directory.

The selected game unit must send its NWServer output to the journal, with the standard English messages. The account must be allowed to read that unit's journal. If it cannot, service health can be observed but player history/moderation cannot be verified. Do not make the complete system journal public.

## Moderation and maintenance announcements

Set `console_fifo` to a private named pipe connected to this world's NWServer standard input. It must belong to the installing account with mode 600. The sample launcher creates and opens this pipe. Existing launchers can provide the same interface. RWServerAdmin never writes to a guessed terminal or another process's input.

Without a console FIFO, monitoring and service/settings/backup controls work; kick/ban/unban and warned maintenance schedules are unavailable. The adapter refuses these operations. A write to the pipe does not prove every player received a message; moderation additionally verifies fresh console responses.

## System units and sudo

User units can be managed without sudo. Native system units require explicit setup by an account with sudo:

```sh
./rwsa system-controls
```

This installs three root-owned files for the selected world:

- `/usr/local/libexec/rwsa-WORLDID-control`: a standalone helper accepting only configured service start/stop/restart and enumerated recovery-policy operations.
- `/etc/rwserveradmin/WORLDID.json`: the allowed system units and world-owner identity.
- `/etc/sudoers.d/rwsa-WORLDID`: permission for that account to invoke only this helper without a password. It is checked with `visudo` before installation.

The helper verifies the invoking account and each service's `User=`. Unit files, drop-ins and their parent directories must be root-controlled. It cannot manage root-running game/Addon services or arbitrary unit names. It does not grant unrestricted systemctl, shell, file-editing or root access. The browser application remains a normal-user process.

On removal, first restore **Existing service policy** in RWServerAdmin, then remove only these three files. Native system policy restoration records live in `/var/lib/rwserveradmin/WORLDID`; user-policy records live in the installation's `native-policies/`. Preserve these until all overrides have been restored. The managed drop-in is named `90-rwserveradmin-WORLDID.conf`; other service overrides are retained.

## Native recovery rules

- Existing: preserve service settings, or remove this installation's override and restore the saved enablement.
- Always: enable at boot and `Restart=always` with a five-second restart delay.
- Retry crashes: `Restart=on-failure`, limited to the selected retry count within five minutes; boot enablement is disabled by this rule.
- Start at boot only: enable boot startup with `Restart=no`.
- Manual: disable boot enablement and automatic restart.

Systemd has no exact equivalent to Docker's “unless stopped” persistence across reboots; that choice is omitted for native installations. Unit dependencies can still activate a disabled unit. Masked, static or unusual service configurations may require host-owner review. No service is killed solely for failing a health check.
