#!/usr/bin/env python3
"""Example direct NWServer launcher. Preserve your existing NWNX integration when adapting it."""
import os
from pathlib import Path
import stat


def main():
    os.umask(0o077)
    fifo = Path(os.environ["NWN_CONSOLE_FIFO"])
    if not fifo.is_absolute() or fifo.parent.resolve() != fifo.parent:
        raise ValueError("Use an absolute owner-controlled console path")
    if not fifo.exists():
        os.mkfifo(fifo, mode=0o600)
    info = fifo.lstat()
    if not stat.S_ISFIFO(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Console path must be an owner-only FIFO")
    descriptor = os.open(fifo, os.O_RDWR | os.O_NOFOLLOW)
    os.dup2(descriptor, 0)
    if descriptor != 0:
        os.close(descriptor)
    fields = {
        "NWN_MODULE": "-module", "NWN_SERVERNAME": "-servername", "NWN_PORT": "-port",
        "NWN_MAXCLIENTS": "-maxclients", "NWN_MINLEVEL": "-minlevel", "NWN_MAXLEVEL": "-maxlevel",
        "NWN_DIFFICULTY": "-difficulty", "NWN_PVP": "-pvp", "NWN_AUTOSAVEINTERVAL": "-autosaveinterval",
        "NWN_PAUSEANDPLAY": "-pauseandplay", "NWN_PUBLICSERVER": "-publicserver",
        "NWN_PLAYERPASSWORD": "-playerpassword", "NWN_DMPASSWORD": "-dmpassword", "NWN_HOME": "-userdirectory",
    }
    executable = os.environ["NWN_EXECUTABLE"]
    if not Path(executable).is_absolute():
        raise ValueError("Use an absolute NWServer executable")
    args = [executable]
    for name, flag in fields.items():
        args.extend((flag, os.environ[name]))
    os.execv(executable, args)


if __name__ == "__main__":
    main()
