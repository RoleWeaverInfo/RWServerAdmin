"""Installation data shared by the CLI, collector and owner controller."""
import json
import os
from pathlib import Path
import re
import subprocess

BASE = Path(__file__).resolve().parent.parent
SERVICES = ("nwserver", "roleweaver", "redis")


def read(base=BASE):
    path = Path(base) / "world.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def check_path(value):
    if not isinstance(value, str) or not value.startswith("/") or any(c in value for c in '\r\n\0"%\\,$'):
        raise ValueError("Use an absolute Linux path without quotes, percent, comma, dollar or control characters.")
    if ".." in Path(value).parts:
        raise ValueError("Use a normalized absolute path.")
    return value


def validate(cfg):
    if cfg.get("version") != 1 or cfg.get("backend") not in ("compose", "systemd"):
        raise ValueError("Choose the compose or systemd backend (configuration version 1).")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,48}", cfg.get("project", "")):
        raise ValueError("Choose a lower-case world ID of at most 49 letters, digits, hyphens or underscores.")
    name = cfg.get("world", "")
    if not isinstance(name, str) or not 1 <= len(name.encode()) <= 64 or not name.isprintable():
        raise ValueError("Choose a printable world title of 1 to 64 bytes.")
    for key in ("root", "game_home", "addon_config", "game_env"):
        check_path(cfg[key])
    for key in ("port", "addon_port"):
        if type(cfg[key]) is not int or not 1024 <= cfg[key] <= 65535:
            raise ValueError("Choose ports between 1024 and 65535.")
    if cfg["port"] == cfg["addon_port"]:
        raise ValueError("RWServerAdmin and the Addon need different ports.")
    if not re.fullmatch(r"[\w .-]{1,64}", cfg.get("module", "")) or cfg["module"] in (".", ".."):
        raise ValueError("Enter the module name without its .mod extension or directory.")
    if type(cfg.get("manage_redis")) is not bool:
        raise ValueError("State whether Redis is dedicated to this world.")
    if cfg["backend"] == "compose":
        check_path(cfg["compose_file"])
        if set(cfg["services"]) != set(SERVICES):
            raise ValueError("Map all three Compose services.")
        if any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,80}", x) for x in cfg["services"].values()):
            raise ValueError("Invalid Compose service name.")
        if len(set(cfg["services"].values())) != 3:
            raise ValueError("Each service needs its own Compose identity.")
        check_path(cfg.get("addon_container_config", "/data/config.json"))
        check_path(cfg.get("game_container_home", "/nwn/home"))
    else:
        check_path(cfg["addon_python"])
        if cfg.get("addon_pythonpath"):
            check_path(cfg["addon_pythonpath"])
        if cfg.get("console_fifo"):
            check_path(cfg["console_fifo"])
        if set(cfg["units"]) != set(SERVICES):
            raise ValueError("Map the game, addon and Redis systemd services.")
        identities = []
        for item in cfg["units"].values():
            if item.get("scope") not in ("user", "system") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,120}\.service", item.get("name", "")):
                raise ValueError("Choose explicit user/system .service unit names.")
            identities.append((item["scope"], item["name"]))
        if len(set(identities)) != 3:
            raise ValueError("Each service needs its own systemd unit.")
    for value in cfg.get("backup_paths", []):
        check_path(value)
    hostname = cfg.get("hostname", "")
    if hostname and not valid_hostname(hostname):
        raise ValueError("Enter an exact DNS hostname, such as admin.example.org.")
    return cfg


def valid_hostname(value):
    return isinstance(value, str) and len(value) <= 253 and "." in value and all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in value.split(".")
    )


def save(cfg, base=BASE):
    validate(cfg)
    path = Path(base) / "world.json"
    if path.is_symlink():
        raise ValueError("Configuration must not be a symlink.")
    tmp = path.with_suffix(".tmp")
    with tmp.open("x", encoding="utf-8") as out:
        os.chmod(tmp, 0o600)
        json.dump(cfg, out, indent=2, ensure_ascii=False)
        out.write("\n")
    tmp.replace(path)


def run(args, *, payload=None, timeout=90, check=True):
    env = dict(os.environ)
    if hasattr(os, "getuid"):
        env.setdefault("XDG_RUNTIME_DIR", "/run/user/" + str(os.getuid()))
        env.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=" + env["XDG_RUNTIME_DIR"] + "/bus")
    result = subprocess.run([str(x) for x in args], input=payload, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout, env=env)
    if check and result.returncode:
        # Process errors can include credentials from a service environment.
        raise RuntimeError(f"{Path(args[0]).name} returned {result.returncode}. Check the selected services and permissions.")
    return result.stdout.decode("utf-8", "replace").strip() if not result.returncode else ""


def owned(path, *, directory=False):
    p = Path(path)
    if p.resolve() != p or (not p.is_dir() if directory else not p.is_file()):
        raise ValueError(f"Missing or linked path: {p}")
    if p.stat().st_uid != os.getuid() or p.stat().st_mode & 0o022:
        raise ValueError(f"Use an owner-controlled path without group/other write access: {p}")
    return p


def compose(cfg, *args, **kwargs):
    return run(["docker", "compose", "--project-directory", cfg["root"], "--env-file", cfg["game_env"],
                "--project-name", cfg["project"], "--file", cfg["compose_file"], *args], **kwargs)


def container(cfg, logical):
    service = cfg["services"][logical]
    ident = compose(cfg, "ps", "--all", "--quiet", service)
    if not re.fullmatch(r"[a-f0-9]{12,64}", ident):
        raise ValueError(f"Expected exactly one existing container for {service}.")
    return ident
