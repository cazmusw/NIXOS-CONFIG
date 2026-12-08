"""Launch Windows applications with Proton under the desktop user's account."""

import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
        raise ValueError(f"Invalid application data directory: {path}")
    if metadata.st_mode & 0o077:
        raise ValueError(f"Application data directory must be private: {path}")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("setpriv", type=Path)
    parser.add_argument("umu", type=Path)
    parser.add_argument("proton", type=Path)
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    if os.getuid() == 0 or os.geteuid() == 0:
        raise ValueError("Launch Windows applications as a regular user")

    exe = args.executable.resolve(strict=True)
    if not exe.is_file() or exe.suffix.casefold() != ".exe" or not os.access(exe, os.R_OK):
        raise ValueError("Choose a readable local .exe file")

    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    root = private_dir(data / "mosaic-shell/windows-proton")
    key = hashlib.sha256(os.fsencode(exe)).hexdigest()
    prefix = private_dir(root / key)
    lock = private_dir(root / ".locks") / key
    with os.fdopen(os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "rb") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("This Windows application is already running") from error

        env = dict(os.environ, WINEPREFIX=str(prefix), PROTONPATH=str(args.proton),
                   GAMEID="umu-default", STORE="none")
        if env.get("WAYLAND_DISPLAY") and not env.get("DISPLAY"):
            env.setdefault("PROTON_ENABLE_WAYLAND", "1")
        if exe.name.casefold() == "loliland.exe":
            # Use JBR's TCP loopback fallback for the bundled launcher.
            option = r"-Djdk.net.unixdomain.tmpdir=C:\mosaic-no-unix-sockets"
            env["JAVA_TOOL_OPTIONS"] = " ".join(
                value for value in (env.get("JAVA_TOOL_OPTIONS"), option) if value
            )
        return subprocess.call([args.setpriv, "--no-new-privs", "--",
                                args.umu, exe], cwd=exe.parent, env=env)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as error:
        print(f"mosaic-umu-run: {error}", file=sys.stderr)
        raise SystemExit(1)
