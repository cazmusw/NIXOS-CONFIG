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
import sqlite3
import json
from windows import management, formats, runners, migration, uninstall
from windows.catalog import Catalog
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
    code=subprocess.run([systemctl,"--user","is-active","--quiet",unit],timeout=5).returncode
    if code not in (0,3,4):
        raise RuntimeError("Cannot verify the user scope; no additional launch was attempted")
    return code==0


def start_application(args, exe, prefix, unit, wine_runner):
    env = dict(os.environ, WINEPREFIX=str(prefix))
    env.update(getattr(args,"extra_env",{}))
    runner = wine_runner or args.umu
    if wine_runner is None:
        env.update(PROTONPATH=str(args.proton), GAMEID="umu-default", STORE="none")
        if env.get("WAYLAND_DISPLAY") and not env.get("DISPLAY"):
            env.setdefault("PROTON_ENABLE_WAYLAND", "1")
    if exe.name.casefold() == "loliland.exe":
        if wine_runner is not None:
            # LoliLand ships Java and Chromium and does not need Mono or Gecko.
            env.setdefault("WINEDLLOVERRIDES", "mscoree,mshtml=")
        # Use JBR's TCP loopback fallback for the bundled launcher.
        option = r"-Djdk.net.unixdomain.tmpdir=C:\mosaic-no-unix-sockets"
        env["JAVA_TOOL_OPTIONS"] = " ".join(
            value for value in (env.get("JAVA_TOOL_OPTIONS"), option) if value
        )
    return subprocess.Popen([
        args.systemd_run, "--user", "--scope", "--quiet", "--collect",
        "--expand-environment=no", f"--unit={unit}", "--property=TimeoutStopSec=5s", "--",
        args.setpriv, "--no-new-privs", "--", runner, *getattr(args,"launch_args",[exe]),
    ], cwd=getattr(args,"launch_cwd",exe.parent), env=env)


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
    management.options(parser)
    parser.add_argument("executable", type=Path, nargs="?")
    args = parser.parse_args()
    if os.getuid() == 0 or os.geteuid() == 0:
        raise ValueError("Launch Windows applications as a regular user")

    if args.managed:
        return managed(args)
    if args.executable is None:
        raise ValueError("Choose a local Windows file")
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
    return launch_locked(args,exe,prefix,wine_runner,locks,key)


def launch_locked(args,exe,prefix,wine_runner,locks,key):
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
        if args.managed:
            # Keep the application lock while descendants remain in its transient scope.
            while scope_active(args.systemctl, unit):
                time.sleep(0.25)
        if status in (-signal.SIGTERM, 128 + signal.SIGTERM) and not args.managed:
            return 0
        return status


def managed(a):
    data=Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
    os.umask(0o077)
    db=Catalog(data)
    try:
        if management.handle(a,db):
            return 0
        ident=a.launch_id or a.uninstall_id or a.repair_id
        if not (ident or a.executable):
            raise ValueError("Choose a Windows file or registered application")
        maintenance=a.uninstall_id or a.repair_id
        if maintenance:
            if a.runner or a.environment or a.executable or a.install:
                raise ValueError("A confirmed maintenance plan cannot change runner, file or environment")
            exe=Path(db.row(ident)["executable"])
            meta={"kind":"maintenance"}
        else:
            exe=db.target(ident) if ident else a.executable.resolve(strict=True)
            meta=formats.inspect_file(exe)
        if (a.install or a.uninstall_id or a.repair_id or meta["kind"] not in ("choice",)) and not a.confirm:
            raise ValueError("Confirm this installation, script, shortcut, registry or removal operation")
        special={"loliland.exe":a.wine,"claudesetup.exe":a.claude_installer,
                 "claude setup.exe":a.claude_installer}.get(exe.name.casefold())
        if not ident:
            ident=db.identity(exe,wine=bool(special),selected=a.environment)
        row=db.row(ident)
        if row["status"]=="retired":
            raise ValueError("Environment is retired")
        prefix=db.prefix(ident)
        conf=runners.config(row["config"])
        # Explicit alternatives override defaults, but never retry another runner after execution.
        name=a.runner or conf.get("runner","auto")
        if name=="auto" and not special and db.family(row["prefix"]):
            name=db.family(row["prefix"])
        if name=="auto" and row["legacy"] and not special:
            name="wine-stable" if prefix.parent.name=="windows-wine" else "ge-proton"
        elif name=="auto" and row["runner"]=="wine-stable" and not special:
            name="wine-stable"
        wine,proton=runners.select(a,name,special)
        if proton: a.proton=proton
        if maintenance:
            reviewed,args=uninstall.review(db,ident,bool(a.repair_id))
            if a.approved_plan!=reviewed["approval"]:
                raise ValueError("Maintenance plan changed or was not approved. Review the current plan; nothing was run.")
        else:
            args=formats.arguments(exe,a.confirm)
        if not maintenance and not a.install:
            args.extend(conf.get("arguments",[]))
        if conf.get("desktop") and not a.uninstall_id and not a.repair_id:
            args=["explorer","/desktop=Mosaic,"+conf["desktop"],*args]
        a.launch_args=args
        a.launch_cwd=(exe.parent if exe.parent.is_dir() else prefix) if maintenance else Path(conf.get("cwd") or exe.parent)
        a.extra_env=runners.environment(conf)
        locks=private_dir(db.root/".locks")
        previous=row["status"]
        with open_lock(locks/("env-"+row["prefix"])) as env_lock:
            fcntl.flock(env_lock,fcntl.LOCK_SH)
            if db.row(ident)["status"]=="retired" or not prefix.is_dir():
                raise ValueError("Environment changed; reopen the file")
            if maintenance:
                # Bind to the displayed command snapshot under the environment lock;
                # use that snapshot, not another lookup after consent.
                approved,exact=uninstall.review(db,ident,bool(a.repair_id))
                if a.approved_plan!=approved["approval"]:
                    raise ValueError("Maintenance plan changed; review it again")
                a.launch_args=exact
            db.event(ident,"requested "+("uninstall" if a.uninstall_id else "repair" if a.repair_id else "install" if a.install else "launch"))
            # Existing generations still use the per-executable scope name. Retain
            # that guard for a migrated executable, not as the identity of its prefix.
            old_key=hashlib.sha256(os.fsencode(exe)).hexdigest()
            old_root=data/"mosaic-shell/windows-proton"
            if row["legacy"] and old_root.is_dir() and not old_root.is_symlink():
                guard=private_dir(private_dir(old_root)/".locks")
                status=launch_locked(a,exe,prefix,wine,guard,old_key)
            else:
                status=launch_locked(a,exe,prefix,wine,locks,ident)
            if status==os.EX_TEMPFAIL: return status
            if status:
                if row["previous"] is not None: db.rollback(ident)
                db.status(ident,"cancelled" if status in (-15,130,143,1602) else "failed")
                return status if status>0 else 128-status
            family=("wine-staging" if wine and wine==a.wine_staging else "wine-stable") if wine else ("wineland" if a.wineland and proton==a.wineland else "ge-proton")
            db.establish_runner(row["prefix"],family)
            db.db.execute("UPDATE applications SET last_launch=unixepoch(),runner_version=? WHERE id=?",
                          (str(wine or proton),ident))
            if a.uninstall_id:
                # The uninstaller's return value alone cannot prove removal.
                if exe.exists():
                    db.status(ident,"uninstall-returned")
                else:
                    db.status(ident,"removed")
                    (db.data/"applications"/f"mosaic-windows-{ident}.desktop").unlink(missing_ok=True)
            elif a.install or meta["kind"]=="installer":
                found=migration.rescan(db,prefix)
                db.status(ident,"installer-finished" if found else "needs-discovery")
            else:
                db.status(ident,"installed" if previous=="installed" else "ready")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(f"mosaic-umu-run: {error}", file=sys.stderr)
        raise SystemExit(1)
