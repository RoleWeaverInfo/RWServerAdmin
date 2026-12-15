"""Generated startup and Apache integration, installed only on explicit CLI request."""
import getpass
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import deploy
import installation as install


def call(args):
    subprocess.run([str(x) for x in args], check=True)


def generated():
    path = install.BASE / "generated"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def unit_text(cfg, scope):
    base = str(install.BASE)
    install.check_path(base)
    install.check_path(sys.executable)
    user = getpass.getuser()
    if not re.fullmatch(r"[a-z_][a-z0-9_-]*[$]?", user):
        raise ValueError("Unsupported Unix account name.")
    return (f"[Unit]\nDescription=RWServerAdmin ({cfg['project']})\nAfter=network.target\n\n[Service]\nType=simple\n"
            + (f"User={user}\n" if scope == "system" else "")
            + f'WorkingDirectory="{base}"\nExecStart="{sys.executable}" -B "{base}/app/supervisor.py"\n'
            + 'Restart=on-failure\nRestartSec=10\nUMask=0077\nTimeoutStopSec=30\nKillMode=control-group\n\n[Install]\nWantedBy='
            + ("multi-user.target\n" if scope == "system" else "default.target\n"))


def lifecycle(action, cfg):
    if action in ("stop", "restart"):
        deploy.ensure_idle()
    mode = cfg.get("startup", "manual")
    if mode in ("user", "system"):
        call([*( ["sudo"] if mode == "system" else []), "systemctl", *(["--user"] if mode == "user" else []),
              action, "rwserveradmin-" + cfg["project"] + ".service"])
    else:
        if action in ("stop", "restart"):
            deploy.stop()
        if action in ("start", "restart"):
            deploy.start()


def cron_block(table, command, project):
    begin, end = f"# BEGIN RWServerAdmin {project}", f"# END RWServerAdmin {project}"
    lines = table.splitlines()
    positions = [i for i, row in enumerate(lines) if row in (begin, end)]
    if positions:
        if len(positions) != 2 or lines[positions[0]] != begin or lines[positions[1]] != end:
            raise ValueError("Review the existing RWServerAdmin crontab block.")
        del lines[positions[0]:positions[1]+1]
    if command:
        lines += [begin, "@reboot " + command, "* * * * * " + command, end]
    return "\n".join(lines) + ("\n" if lines else "")


def install_service(scope, cfg):
    if cfg.get("startup", "manual") not in ("manual", scope):
        raise ValueError("Remove the existing startup integration before selecting another mode; see README.md.")
    if scope == "cron":
        from watchdog import crontab
        cmd = shlex.join([sys.executable, "-B", str(install.BASE / "app/deploy.py"), "monitor"])
        if "%" in cmd:
            raise ValueError("Cron paths cannot contain percent characters.")
        command = "umask 077; PATH=/usr/local/bin:/usr/bin:/bin " + cmd + " >/dev/null 2>&1"
        old = crontab("-l")
        (generated() / f"crontab-{time.time_ns()}.bak").write_text(old)
        new = cron_block(old, command, cfg["project"])
        if crontab("-l") != old:
            raise ValueError("Crontab changed; retry.")
        crontab("-", data=new)
        if crontab("-l") != new:
            raise RuntimeError("Could not verify startup jobs.")
        cfg["startup"] = "cron"
        install.save(cfg)
        deploy.start()
        return
    name = "rwserveradmin-" + cfg["project"] + ".service"
    source = generated() / name
    source.write_text(unit_text(cfg, scope))
    target = (Path("/etc/systemd/system") if scope == "system" else Path.home() / ".config/systemd/user") / name
    if target.exists() and target.read_text() != source.read_text():
        raise ValueError("A different service already uses this name. Review it before installing.")
    if scope == "system":
        call(["sudo", "install", "-o", "root", "-g", "root", "-m", "644", str(source), str(target)])
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o644)
    command = [*( ["sudo"] if scope == "system" else []), "systemctl", *(["--user"] if scope == "user" else [])]
    call([*command, "daemon-reload"])
    if scope == "system" and cfg["backend"] == "systemd" and any(x["scope"] == "user" for x in cfg["units"].values()):
        print("Enabling the account's user manager at boot for its existing native user services.")
        call(["sudo", "loginctl", "enable-linger", getpass.getuser()])
        call(["sudo", "systemctl", "start", "user@" + str(os.getuid()) + ".service"])
    deploy.stop()
    call([*command, "enable", "--now", name])
    cfg["startup"] = scope
    install.save(cfg)
    if scope == "user":
        print("For user services to survive logout and run at boot, the account needs lingering. Otherwise use cron. See README.md.")


def install_system_controls(cfg):
    if cfg["backend"] != "systemd":
        raise ValueError("System controls are only for native systemd services.")
    from native_backend import Native
    adapter = Native(cfg)
    units = {}
    for service, spec in cfg["units"].items():
        if spec["scope"] == "system" and (service != "redis" or cfg["manage_redis"]):
            adapter.properties(service)
            units[service] = spec["name"]
    if not units:
        raise ValueError("No managed system services were selected.")
    user = getpass.getuser()
    if not re.fullmatch(r"[a-z_][a-z0-9_-]*[$]?", user):
        raise ValueError("Unsupported Unix account name")
    project = cfg["project"]
    helper = "/usr/local/libexec/rwsa-" + project + "-control"
    policy = generated() / (project + "-controls.json")
    policy.write_text(json.dumps(dict(uid=os.getuid(), user=user, units=units)))
    sudoers = generated() / ("rwsa-" + project)
    sudoers.write_text(f"# Limited RWServerAdmin service operations for {project}\n{user} ALL=(root) NOPASSWD: {helper}\n")
    print("Installing a root-owned helper limited to these services:", ", ".join(units.values()))
    call(["sudo", "visudo", "-cf", sudoers])
    for dest in (helper, "/etc/rwserveradmin/" + project + ".json", "/etc/sudoers.d/rwsa-" + project):
        if Path(dest).exists():
            raise ValueError("System control files already exist. Review or remove the existing integration first.")
    call(["sudo", "install", "-d", "-m", "755", "/usr/local/libexec", "/etc/rwserveradmin"])
    call(["sudo", "install", "-o", "root", "-g", "root", "-m", "755", install.BASE / "app/system_control.py", helper])
    call(["sudo", "install", "-o", "root", "-g", "root", "-m", "600", policy, "/etc/rwserveradmin/" + project + ".json"])
    call(["sudo", "install", "-o", "root", "-g", "root", "-m", "440", sudoers, "/etc/sudoers.d/rwsa-" + project])


def apache_text(cfg, hostname, cert, key):
    if not install.valid_hostname(hostname):
        raise ValueError("Use a dedicated DNS hostname.")
    install.check_path(cert)
    install.check_path(key)
    return f'''# RWServerAdmin: {cfg['project']}
<VirtualHost *:80>
    ServerName {hostname}
    Redirect permanent / https://{hostname}/
</VirtualHost>
<VirtualHost *:443>
    ServerName {hostname}
    SSLEngine on
    SSLCertificateFile "{cert}"
    SSLCertificateKeyFile "{key}"
    ProxyRequests Off
    ProxyPreserveHost On
    RequestHeader unset X-RWSA-Proto
    RequestHeader set X-RWSA-Proto "https"
    <Location "/">
        Require expr "%{{HTTP_HOST}} in {{ '{hostname}', '{hostname}:443' }}"
    </Location>
    ProxyPass / http://127.0.0.1:{cfg['port']}/
    ProxyPassReverse / http://127.0.0.1:{cfg['port']}/
</VirtualHost>
'''


def https(cfg, hostname, cert, key, apply=False):
    text = apache_text(cfg, hostname, cert, key)
    name = "rwserveradmin-" + cfg["project"] + ".conf"
    source = generated() / name
    source.write_text(text)
    print("Generated:", source)
    if not apply:
        print("After DNS and an existing TLS certificate are ready, repeat with --apply to install the separate Apache site (Debian/Ubuntu).")
        return
    target = Path("/etc/apache2/sites-available") / name
    if target.exists() or cfg.get("hostname"):
        raise ValueError("HTTPS is already configured or this Apache site exists. Review it before changing it.")
    deploy.ensure_idle()
    old = dict(cfg)
    created = False
    enabled = False
    try:
        call(["sudo", "a2enmod", "ssl", "headers", "proxy", "proxy_http"])
        call(["sudo", "install", "-o", "root", "-g", "root", "-m", "644", source, target])
        created = True
        call(["sudo", "a2ensite", name])
        enabled = True
        call(["sudo", "apache2ctl", "configtest"])
        cfg["hostname"] = hostname
        install.save(cfg)
        lifecycle("restart", cfg)
        call(["sudo", "systemctl", "reload", "apache2"])
    except Exception:
        install.save(old)
        lifecycle("restart", old)
        if enabled:
            call(["sudo", "a2dissite", name])
        if created:
            call(["sudo", "rm", "--", target])
        raise
    print("HTTPS configured:", "https://" + hostname + "/")
