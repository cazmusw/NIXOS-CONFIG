"""Mosaic Applications: a GTK editor for an existing Mosaic project."""
import argparse
import json
from pathlib import Path
import signal
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path("/mnt/main/PROJECTS/VISUAL STUDIO/NIXOS-CONFIG")
    parser.add_argument("config", type=Path, nargs="?", default=default if default.is_dir() else Path("/etc/nixos"))
    parser.add_argument("--list-json", action="store_true", help="print the local inventory")
    args = parser.parse_args()
    if args.list_json:
        from dataclasses import asdict
        import backend
        from ui.legacy import desktop_inventory
        import subprocess
        try:
            root = backend.config_directory(args.config)
            configured = backend.catalog(root)
            rows = backend.items(configured, desktop_inventory())
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            parser.exit(1, f"{error}\n")
        print(json.dumps([asdict(row) for row in rows.values()], ensure_ascii=False))
        return 0
    import os
    if os.geteuid()==0:
        parser.exit(1,"Приложения Mosaic: запустите окно без прав root.\n")
    import gi
    gi.require_version("Gtk","4.0")
    from gi.repository import Gtk
    from ui.window import Window
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = Gtk.Application(application_id="org.mosaic.Updater")
    app.connect("activate", lambda a: (a.get_active_window() or Window(a,args.config)).present())
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
