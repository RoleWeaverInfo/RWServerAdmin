"""Build a distributable from an explicit source allowlist, never installation state."""
import hashlib
from pathlib import Path
import tarfile
import zipfile

BASE = Path(__file__).resolve().parent
VERSION = (BASE / "VERSION").read_text().strip()
ROOT = "RWServerAdmin"


def sources():
    names = ["README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "VERSION", "rwsa", "setup.sh", "test.py", "build.py"]
    files = [BASE / name for name in names]
    for folder in ("app", "helpers", "docs", "examples", "tests", "wheels"):
        files += [p for p in (BASE/folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts
                  and p.suffix not in (".pyc", ".pyo") and not p.name.startswith(".")]
    for p in files:
        if p.is_symlink():
            raise ValueError("Do not ship symlinks")
        name = p.relative_to(BASE).as_posix()
        allowed = p.suffix in (".py", ".md", ".json", ".example", ".html", ".css", ".js", ".svg", ".png", ".txt", ".whl") or name in names or name == "helpers/rw-admin"
        if not allowed:
            raise ValueError("Review unrecognized distribution input: " + name)
    return sorted(set(files))


def main():
    dest = BASE / "dist"
    dest.mkdir(exist_ok=True)
    archive = dest / ("RWServerAdmin-" + VERSION + ".tar.gz")
    files = sources()
    with tarfile.open(archive, "w:gz") as tar:
        for p in files:
            name = ROOT + "/" + p.relative_to(BASE).as_posix()
            info = tar.gettarinfo(str(p), arcname=name)
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o700 if p.name in ("rwsa", "setup.sh", "rw-admin", "native-launch.py") else 0o600
            with p.open("rb") as stream:
                tar.addfile(info, stream)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(digest + "  " + archive.name + "\n")
    with tarfile.open(archive, "r:gz") as tar:
        actual = tar.getnames()
        assert len(actual) == len(files)
        assert all(not any(part in name.split("/") for part in ("data", "metrics", "deps", "backups", "dist", "generated")) for name in actual)
    print(archive)
    print("Files:", len(files), "SHA256:", digest)


if __name__ == "__main__":
    main()
