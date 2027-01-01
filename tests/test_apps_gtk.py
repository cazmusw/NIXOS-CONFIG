"""Exercise the actual GTK entrypoint if a native display is available."""
import os
import time
from unittest.mock import patch
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/mosaic-updater"
sys.path.insert(0,str(APP))

class CLI(unittest.TestCase):
    def test_help_without_display_or_source_cwd(self):
        with tempfile.TemporaryDirectory() as d:
            p=subprocess.run([sys.executable,"-B",str(APP/"app.py"),"--help"],cwd=d,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertIn("--list-json",p.stdout)

class Native(unittest.TestCase):
    def setUp(self):
        try:
            import gi
            gi.require_version("Gtk","4.0")
            from gi.repository import Gdk, Gtk
        except (ValueError,ImportError):
            self.skipTest("GTK 4 introspection unavailable")
        Gtk.init()
        if not Gdk.Display.get_default():
            self.skipTest("No GDK display")
        from ui.window import Window
        self.Gtk,self.window_class=Gtk,Window

    def test_all_routes_and_keyboard_actions_keep_original(self):
        from ui.presentation import PAGES
        from gi.repository import Gio, GLib
        app=self.Gtk.Application(application_id="org.mosaic.Updater.Test", flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)
        with tempfile.TemporaryDirectory(prefix="папка с пробелами ") as d, patch.dict(os.environ,{"XDG_STATE_HOME":str(Path(d)/"state")}):
            root=Path(d)/"проект";root.mkdir();(root/"settings").mkdir()
            (root/"flake.nix").write_text("{}")
            (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{"nixpkgs":"s"}},"s":{"locked":{}}},"root":"root"}')
            path=root/"settings/package-sources.json"; path.write_text('{"packages":{},"choices":{}}')
            original=path.read_bytes()
            # Exercise the actual GTK main context; an unopened/project-error shell is not acceptance.
            window=self.window_class(app,root)
            import native_runtime
            if native_runtime.SHELL_LIBRARY:
                from gi.repository import GObject
                self.assertEqual(GObject.type_name(window.frame), "MosaicUpdaterNativeShell")
                self.assertEqual({b.get_action_name() for b in window.nav.values()},
                                 {"win."+k for k,*_ in PAGES})
            window.present()
            try:
                context=GLib.MainContext.default()
                def until(predicate):
                    start=time.monotonic()
                    while not predicate() and time.monotonic()-start<5:
                        while context.pending(): context.iteration(False)
                        time.sleep(.005)
                    self.assertTrue(predicate(),window.last_status)
                until(lambda:not window.loading)
                self.assertIsNotNone(window.model,window.last_status)
                for key,*_ in PAGES:
                    window.lookup_action(key).activate(None)
                    self.assertEqual(window.route,key)
                self.assertIsNotNone(window.lookup_action("search"))
                self.assertIsNotNone(window.lookup_action("changes"))
                self.assertEqual(path.read_bytes(),original)
                # Real asynchronous Catalog/GTK callbacks, deterministic offline metadata.
                from apps_catalog import Catalog
                window.catalog=Catalog(root,read_context=lambda _r:{"system":"test","channels":{"stable":{"revision":"test"}}},
                          evaluate=lambda _r,src,prefix="",packages=None,details=False:
                              (["vlc","vlc-bin","tool"] if packages is None else {n:{"available":True,"version":"1","description":"Example","license":"GPL"} for n in packages}))
                window.lookup_action("search").activate(None)
                window.search_entry.set_text("tool");window.search_entry.set_text("vlc")
                until(lambda:window.queried and not window.fetching)
                self.assertEqual([x["attribute"] for x in window.rows],["vlc","vlc-bin"])
                window.show_detail("catalog","vlc")
                def children(widget):
                    yield widget
                    child=widget.get_first_child()
                    while child:
                        yield from children(child)
                        child=child.get_next_sibling()
                editors=[w for w in children(window.content) if isinstance(w,self.Gtk.Entry)]
                self.assertTrue(editors)
                editors[-1].set_text("Видео и звук")
                from ui.widgets import tr
                wanted=tr("Добавить в очередь","Queue addition")
                add=next(w for w in children(window.content) if isinstance(w,self.Gtk.Button) and isinstance(w.get_child(),self.Gtk.Label) and w.get_child().get_text()==wanted)
                add.emit("clicked")
                self.assertEqual(window.model.document["packages"]["vlc"],{"source":"stable","group":"Видео и звук"})
                self.assertEqual(window.model.document["choices"],{})
                self.assertEqual(path.read_bytes(),original)
                window.lookup_action("changes").activate(None)
                self.assertTrue(window.model.plan().changes)
                window.mutate(window.model.undo)
                self.assertFalse(window.model.plan().changes)
                self.assertEqual(path.read_bytes(),original)
            finally: window.close()
