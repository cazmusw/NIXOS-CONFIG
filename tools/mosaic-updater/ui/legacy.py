"""Unmodified compatibility inventory for --list-json; not used for editor identity."""
import shutil
import subprocess
from pathlib import Path
import backend
import gi
gi.require_version("GioUnix","2.0")
from gi.repository import Gio, GioUnix
def desktop_inventory():
    rows = []
    flatpaks = {}
    if shutil.which("flatpak"):
        try:
            output = backend.command("flatpak", "list", "--app", "--columns=application,version", timeout=8)
            flatpaks = dict(line.split("\t", 1) for line in output.splitlines() if "\t" in line)
        except (RuntimeError, subprocess.SubprocessError):
            pass
    for app in Gio.AppInfo.get_all():
        if not app.should_show() or not app.get_id():
            continue
        executable = app.get_executable() or ""
        path = str(Path(shutil.which(executable) or executable).resolve()) if executable else ""
        store = backend.package_parts(path.split("/bin/", 1)[0]) if path.startswith("/nix/store/") else None
        version = store[1] if store else ""
        if isinstance(app, GioUnix.DesktopAppInfo):
            version = (version or app.get_string("X-AppImage-Version")
                       or flatpaks.get(app.get_string("X-Flatpak")) or "")
        rows.append((app.get_id().removesuffix(".desktop"), app.get_display_name(),
                     store[0] if store else "", Path(executable).name, version))
    return rows
