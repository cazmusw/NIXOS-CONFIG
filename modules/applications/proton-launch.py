"""Launch Windows applications under the desktop user's account."""

import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
        raise ValueError(f"Invalid application data directory: {path}")
    if metadata.st_mode & 0o077:
        raise ValueError(f"Application data directory must be private: {path}")
    return path


def try_lock(handle):
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def open_lock(path):
    return os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "rb")


def scope_active(systemctl, unit):
    return subprocess.run([systemctl, "--user", "is-active", "--quiet", unit],
                          timeout=5).returncode == 0


def start_application(args, exe, prefix, unit, wine_runner):
    env = dict(os.environ, WINEPREFIX=str(prefix))
    runner = wine_runner or args.umu
    if wine_runner is None:
        env.update(PROTONPATH=str(args.proton), GAMEID="umu-default", STORE="none")
        if env.get("WAYLAND_DISPLAY") and not env.get("DISPLAY"):
            env.setdefault("PROTON_ENABLE_WAYLAND", "1")
    if exe.name.casefold() == "loliland.exe":
        if wine_runner is not None:
            # LoliLand ships Java and Chromium and does not need Mono or Gecko.
            env.setdefault("WINEDLLOVERRIDES", "winemenubuilder.exe=d;mscoree,mshtml=")
        # Use JBR's TCP loopback fallback for the bundled launcher.
        option = r"-Djdk.net.unixdomain.tmpdir=C:\mosaic-no-unix-sockets"
        env["JAVA_TOOL_OPTIONS"] = " ".join(
            value for value in (env.get("JAVA_TOOL_OPTIONS"), option) if value
        )
    return subprocess.Popen([
        args.systemd_run, "--user", "--scope", "--quiet", "--collect",
        "--expand-environment=no", f"--unit={unit}", "--property=TimeoutStopSec=5s", "--",
        args.setpriv, "--no-new-privs", "--", runner, exe,
    ], cwd=exe.parent, env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--wine", type=Path)
    parser.add_argument("--claude-installer", type=Path)
    parser.add_argument("setpriv", type=Path)
    parser.add_argument("umu", type=Path)
    parser.add_argument("proton", type=Path)
    parser.add_argument("systemd_run", type=Path)
    parser.add_argument("systemctl", type=Path)
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    if os.getuid() == 0 or os.geteuid() == 0:
        raise ValueError("Launch Windows applications as a regular user")

    exe = args.executable.resolve(strict=True)
    if not exe.is_file() or exe.suffix.casefold() != ".exe" or not os.access(exe, os.R_OK):
        raise ValueError("Choose a readable local .exe file")

    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    wine_runner = {
        "loliland.exe": args.wine,
        "claude setup.exe": args.claude_installer,
        "claudesetup.exe": args.claude_installer,
    }.get(exe.name.casefold())
    proton_root = private_dir(data / "mosaic-shell/windows-proton")
    root = private_dir(proton_root.with_name("windows-wine")) if wine_runner else proton_root
    key = hashlib.sha256(os.fsencode(exe)).hexdigest()
    prefix = private_dir(root / key)
    # Keep one lock and one scope per executable across both launchers.
    locks = private_dir(proton_root / ".locks")
    unit = f"mosaic-windows-{key}.scope"
    with open_lock(locks / key) as handle:
        # Keep the scope identity stable while stopping or starting its processes.
        with open_lock(locks / f"{key}.launch") as operation:
            if not try_lock(operation):
                raise RuntimeError("The previous Windows launch is still starting or stopping.")
            locked = try_lock(handle)
            active = scope_active(args.systemctl, unit)
            if not locked or active:
                if not args.restart:
                    print("mosaic-umu-run: This Windows application is already running", file=sys.stderr)
                    return os.EX_TEMPFAIL
                if active:
                    subprocess.run([args.systemctl, "--user", "stop", unit], check=True, timeout=10)
                deadline = time.monotonic() + 2
                while not locked and time.monotonic() < deadline:
                    time.sleep(0.05)
                    locked = try_lock(handle)
                if not locked:
                    raise RuntimeError(
                        "The previous Windows launch is still stopping or started with an older Mosaic launcher."
                    )

            process = start_application(args, exe, prefix, unit, wine_runner)
            deadline = time.monotonic() + 2
            while process.poll() is None and time.monotonic() < deadline:
                if scope_active(args.systemctl, unit):
                    break
                time.sleep(0.05)
        status = process.wait()
        if status in (-signal.SIGTERM, 128 + signal.SIGTERM):
            return 0
        return status


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"mosaic-umu-run: {error}", file=sys.stderr)
        raise SystemExit(1)
