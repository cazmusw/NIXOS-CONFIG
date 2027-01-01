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
    def test_navigation_breakpoint_preserves_content_budget_for_larger_fonts(self):
        from ui.presentation import navigation_layout
        self.assertEqual([navigation_layout(w, 200) for w in (640,759,760,761,990,1280)],
                         [(220,True),(220,True),(220,False),(220,False),(220,False),(220,False)])
        self.assertEqual(navigation_layout(780,260),(260,True))
        self.assertEqual(navigation_layout(800,260),(260,False))

    def test_help_without_display_or_source_cwd(self):
        with tempfile.TemporaryDirectory() as d:
            p=subprocess.run([sys.executable,"-B",str(APP/"app.py"),"--help"],cwd=d,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertIn("--list-json",p.stdout)

    def test_native_groups_projects_only_explicit_text_fields(self):
        from decimal import Decimal
        from ui.native_groups import group_snapshot
        from ui.presentation import pretty
        doc = {"packages": {"a": {"private": Decimal("12.0000000000000001")},
                            "b": {"group": "", "role": "display", "other": ["NOT_FOR_GTK"]},
                            "c": {"group": "Ungrouped"}, "invalid": 5},
               "modules": [{"path": "one", "precise": Decimal("7.123456789012345678901")}],
               "ignored": "NOT_FOR_GTK"}
        data = group_snapshot(doc)
        self.assertEqual(data, {"records": ["a","0","","0","","b","1","","1","display",
                                            "c","1","Ungrouped","0",""],
                                "modules-text": pretty(doc["modules"]), "desktop-modules-text": ""})
        self.assertEqual(group_snapshot({"desktopModules": []})["desktop-modules-text"], "[]")
        for bad in ("null\x00name", "surrogate\ud800"):
            with self.assertRaises(ValueError):
                group_snapshot({"packages": {"p": {"group": bad}}})

    def test_history_projections_only_include_display_text(self):
        from types import SimpleNamespace
        from ui.native_operations import history_snapshot, preview_snapshot
        event={"time":"2027-01-01T00:00:00+00:00","stage":"built","plan_id":"a"*64,"private":"secret"}
        self.assertEqual(history_snapshot([event]), [event["time"],"built",event["plan_id"]])
        self.assertEqual(history_snapshot([]), [])
        review=SimpleNamespace(when=event["time"],after_sha="b"*64,before_sha="c"*64,
                               diff="+1.123456789012345678901",before=b"private",after=b"also private")
        self.assertEqual(preview_snapshot(review),{"when":review.when,"current-sha":review.after_sha,
                            "restored-sha":review.before_sha,"diff-text":review.diff})

    def test_native_changes_projection_never_serializes_manifest_values(self):
        from types import SimpleNamespace
        from decimal import Decimal
        from ui.native_operations import changes_snapshot
        c=SimpleNamespace(path=("packages","x"),reason="reason",before=Decimal("3.000000000000000001"),after=Decimal("4.000000000000000001"))
        plan=SimpleNamespace(errors=["err"],warnings=["warn"],changes=[c])
        model=SimpleNamespace(baseline_document={"p":c.before},document={"p":c.after})
        tx=SimpleNamespace(preview={"plan_id":"p","project_changes":["settings/package-sources.json"],"installed_changes":None,
                                   "warnings":["tx warning"],"profile_verified":False})
        w=SimpleNamespace(model=model,extra={"update":[{"file":"flake.lock","path":["nodes","x"],"value":"never transmitted"}]},
                 proposal_diff=lambda p:"exact proposal diff",tx=tx,tx_busy=False,tx_info={"status":"checked"},tx_stage="checked")
        props=changes_snapshot(w,plan)
        self.assertEqual(props["manifest-rows"],["packages / x","reason","3.000000000000000001\n→\n4.000000000000000001"])
        self.assertEqual(props["bundle-rows"],["update","1","flake.lock / nodes.x","exact proposal diff"])
        self.assertEqual(props["errors"],["err"]);self.assertEqual(props["warnings"],["warn"])
        self.assertFalse(props["save-enabled"])
        self.assertTrue(props["tx-present"]);self.assertIsNotNone(props["installed-diff"])
        self.assertFalse(props["installed-known"]);self.assertEqual(props["snapshot-id"],"p")
        self.assertFalse(props["profile-verified"]);self.assertEqual(props["tx-warnings"],["tx warning"])
        self.assertNotIn("never transmitted",str(props))
    def test_native_source_and_update_snapshot_preserve_exact_display_data(self):
        from decimal import Decimal
        from ui.native_updates import source_snapshot, update_snapshot
        exact=Decimal("0.123456789012345678901234567890123456789")
        pin={"rev":"abc","future":exact}
        lock={"nodes":{"root":{"inputs":{"nixpkgs":"n","unknown":"link"}},"n":{"locked":pin}},"root":"root"}
        editor={"version":"3","future":exact}
        doc={"packages":{"ordinary":{"source":"stable"},"recipe":{"type":"github","opaque":exact}},
             "editor":editor,"local":{"local-key":{"opaque":exact}},"appImages":[{"name":"Иконка · app","opaque":exact}]}
        props,targets=source_snapshot(doc,lock)
        self.assertEqual(props["pinned-rows"][:2],["nixpkgs","abc"])
        self.assertIn(str(exact),props["pinned-rows"][2])
        self.assertEqual(props["record-rows"],["packages","recipe","local","local-key","appImages","Иконка · app","editor","idea"])
        self.assertEqual(targets[-1],("editor","idea",editor))
        result={"status":"update","current":"3","latest":"4","error":"","changes":[{"before":editor,"after":{"version":"4","future":exact}}],"affected":[{"key":"idea"}]}
        props,targets=update_snapshot({"release / idea":result},("stable","unstable"),"unstable")
        self.assertEqual(props["source-options"],["stable","unstable"])
        self.assertEqual(props["default-source"],"unstable")
        self.assertEqual(props["result-rows"][:6],["release / idea","3","4","update","",""])
        self.assertIn(str(exact),props["result-rows"][7])
        self.assertIs(targets[0][1],result)
        self.assertIsNot(targets[0][2],result)
        self.assertEqual(targets[0][2],result)
        with self.assertRaises(ValueError):
            source_snapshot({"editor":{"name":"bad\x00name"}},lock)
        with self.assertRaises(ValueError):
            update_snapshot({"bad\x00key":result},(),"")


    def test_native_source_and_update_target_rejects_stale_or_ambiguous_values(self):
        from copy import deepcopy
        from decimal import Decimal
        from ui.native_updates import source_snapshot, update_snapshot, source_target_matches, update_target_matches
        original={"version":"3","future":Decimal("1.123456789012345678901")}
        doc={"editor":original}
        _,targets=source_snapshot(doc,{})
        self.assertTrue(source_target_matches(doc,targets[0]))
        changed=deepcopy(doc);changed["editor"]["future"]=Decimal("1.123456789012345678902")
        self.assertFalse(source_target_matches(changed,targets[0]))
        duplicate={"appImages":[{"name":"duplicate","version":"1"},{"name":"duplicate","version":"2"}]}
        _,targets=source_snapshot(duplicate,{})
        self.assertFalse(source_target_matches(duplicate,targets[0]))
        self.assertFalse(source_target_matches(duplicate,targets[1]))
        row={"changes":[{"after":original}],"status":"changed"}
        results={"release / idea":row}
        _,targets=update_snapshot(results,(),"")
        self.assertTrue(update_target_matches(results,targets[0]))
        self.assertFalse(update_target_matches(deepcopy(results),targets[0]))
        self.assertFalse(update_target_matches({},targets[0]))
        row["changes"][0]["after"]["future"]=Decimal("1.123456789012345678902")
        self.assertFalse(update_target_matches(results,targets[0]))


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

    def test_changes_queue_controls_and_real_snapshot_do_not_write_project(self):
        from gi.repository import Gio, GLib, GObject
        import native_runtime
        from ui.widgets import tr
        Gtk=self.Gtk
        app=Gtk.Application(application_id="org.mosaic.Updater.Changes",flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)
        # Exercise the real snapshot against an isolated installed tree. The host's
        # /etc/nixos may be private and belongs to a different machine.
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, {"XDG_STATE_HOME": str(Path(d)/"state")}),
            patch("project_transaction._INSTALLED", Path(d)/"installed"),
        ):
            (Path(d)/"installed").mkdir()
            root=Path(d)/"project";(root/"settings").mkdir(parents=True)
            (root/"flake.nix").write_text("{}")
            (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{}}},"root":"root","version":7}')
            path=root/"settings/package-sources.json"; original=b'{"formatVersion":2,"applications":{"vlc":{"type":"package","group":"Video"}}}\n';path.write_bytes(original)
            window=self.window_class(app,root);window.present()
            try:
                context=GLib.MainContext.default()
                def until(predicate):
                    deadline=time.monotonic()+8
                    while not predicate() and time.monotonic()<deadline:
                        while context.pending():context.iteration(False)
                        time.sleep(.005)
                    self.assertTrue(predicate(),window.last_status)
                def children(widget):
                    yield widget
                    child=widget.get_first_child()
                    while child is not None:
                        yield from children(child)
                        child=child.get_next_sibling()
                def btn(ru,en):return next(w for w in children(window.content) if isinstance(w,Gtk.Button)
                    and isinstance(w.get_child(),Gtk.Label) and w.get_child().get_text()==tr(ru,en))
                until(lambda:not window.loading)
                self.assertIsNotNone(window.model,window.last_status)
                window.navigate("changes")
                if native_runtime.SHELL_LIBRARY:
                    self.assertEqual(GObject.type_name(window.content.get_last_child()),"MosaicUpdaterNativeChanges")
                self.assertFalse(btn("Сохранить проект","Save project").get_sensitive())
                self.assertFalse(btn("4. Применить","4. Apply").get_sensitive())
                # A real snapshot with a minimal valid project; no Nix build or host activation.
                btn("1. Подготовить снимок","1. Prepare snapshot").emit("clicked")
                until(lambda:not window.tx_busy)
                self.assertIsNotNone(window.tx,window.last_status)
                self.assertTrue(btn("2. Проверить Nix","2. Evaluate Nix").get_sensitive())
                self.assertFalse(btn("3. Собрать без переключения","3. Build without switching").get_sensitive())
                self.assertTrue(any(isinstance(w,Gtk.Expander) and w.get_label()==tr("Система → снимок","System → snapshot") for w in children(window.content)))
                btn("Освободить снимок","Release snapshot").emit("clicked");self.assertIsNone(window.tx)
                self.assertEqual(path.read_bytes(),original)
                # Queue an actual rename and exercise the real Undo command.
                window.mutate(lambda:window.model.rename_group("Video","Новая группа"))
                self.assertTrue(window.model.plan().changes,window.last_status)
                undo=btn("Отменить эту строку","Undo this change")
                self.assertTrue(btn("Сохранить проект","Save project").get_sensitive())
                self.assertTrue(any(isinstance(w,Gtk.Expander) and w.get_label()==tr("Сравнить package-sources.json","Compare package-sources.json") for w in children(window.content)))
                if native_runtime.SHELL_LIBRARY:
                    window.navigate("overview")
                    undo.emit("clicked")
                    self.assertTrue(window.model.plan().changes)
                    window.navigate("changes");undo=btn("Отменить эту строку","Undo this change")
                undo.emit("clicked")
                self.assertFalse(window.model.plan().changes)
                self.assertEqual(path.read_bytes(),original)
            finally:window.close()

    def test_history_restore_real_confirmation_and_exact_project_bytes(self):
        from gi.repository import Gio, GLib, GObject
        import native_runtime
        from ui.widgets import tr
        from project_transaction import _event
        Gtk=self.Gtk
        app=Gtk.Application(application_id="org.mosaic.Updater.History",flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)

        def children(widget):
            yield widget
            child=widget.get_first_child()
            while child is not None:
                yield from children(child)
                child=child.get_next_sibling()

        for lang in ("ru","en"):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as d, patch.dict(
                    os.environ,{"LANGUAGE":lang,"XDG_STATE_HOME":str(Path(d)/"state")}):
                root=Path(d)/"project";(root/"settings").mkdir(parents=True)
                (root/"flake.nix").write_text("{}")
                (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{"nixpkgs":"s"}},"s":{"locked":{}}},"root":"root"}')
                path=root/"settings/package-sources.json"
                original=b'{ "formatVersion":2, "applications": {}, "unknown": 1.123456789012345678901 }\n'
                path.write_bytes(original)
                _event(root,"a"*64,"prepared"); _event(root,"a"*64,"built")
                window=self.window_class(app,root);window.present()
                try:
                    context=GLib.MainContext.default()
                    def until(predicate):
                        deadline=time.monotonic()+5
                        while not predicate() and time.monotonic()<deadline:
                            while context.pending():context.iteration(False)
                            time.sleep(.005)
                        self.assertTrue(predicate(),window.last_status)
                    def find_button(text):
                        return next((w for w in children(window.content) if isinstance(w,Gtk.Button)
                                     and isinstance(w.get_child(),Gtk.Label) and w.get_child().get_text()==text),None)
                    def preview():
                        find_button(tr("Предпросмотр восстановления","Preview project restore")).emit("clicked")
                        until(lambda:find_button(tr("Восстановить только этот файл…","Restore this file only…")) is not None)
                        return find_button(tr("Восстановить только этот файл…","Restore this file only…"))
                    def dialog():
                        return next((w for w in Gtk.Window.list_toplevels()
                                     if isinstance(w,Gtk.MessageDialog) and w.get_transient_for() is window
                                     and w.get_visible()),None)
                    until(lambda:not window.loading)
                    self.assertIsNotNone(window.model,window.last_status)
                    window.mutate(lambda:window.model.add_package("vlc",window.default_source,"Video"))
                    window.save_project()
                    saved=path.read_bytes();self.assertNotEqual(saved,original)
                    self.assertFalse(window.model.plan().changes)
                    window.navigate("history")
                    until(lambda:len([w for w in children(window.content) if isinstance(w,Gtk.Expander)])==2)
                    if native_runtime.SHELL_LIBRARY:
                        self.assertEqual(GObject.type_name(window.content.get_last_child()),"MosaicUpdaterNativeHistory")
                    events=[w for w in children(window.content) if isinstance(w,Gtk.Expander)]
                    self.assertTrue(events[0].get_label().endswith(" · built"))
                    self.assertTrue(events[1].get_label().endswith(" · prepared"))
                    self.assertEqual(events[0].get_child().get_text(),tr("План: ","Plan: ")+"a"*64)
                    restore=preview()
                    if native_runtime.SHELL_LIBRARY:
                        self.assertEqual(GObject.type_name(window.content.get_last_child()),"MosaicUpdaterNativeRecoveryPreview")
                    self.assertTrue(any("vlc" in w.get_text() for w in children(window.content)
                                        if isinstance(w,Gtk.Label) and w.has_css_class("code")))
                    self.assertEqual(path.read_bytes(),saved)
                    restore.emit("clicked");until(lambda:dialog() is not None)
                    dialog().response(Gtk.ResponseType.CANCEL)
                    self.assertEqual(path.read_bytes(),saved)
                    if native_runtime.SHELL_LIBRARY:
                        window.navigate("overview")
                        restore.emit("clicked")
                        self.assertIsNone(dialog())
                        self.assertEqual(path.read_bytes(),saved)
                        window.navigate("history")
                        restore=preview()
                    restore.emit("clicked");until(lambda:dialog() is not None)
                    dialog().response(Gtk.ResponseType.OK)
                    self.assertEqual(path.read_bytes(),original)
                    self.assertFalse(window.model.plan().changes)
                finally:window.close()

    def test_groups_roles_and_rename_only_change_queue(self):
        import native_runtime
        from gi.repository import Gio, GLib, GObject
        from ui.presentation import pretty, tr
        from project_storage import decode
        Gtk = self.Gtk
        app=Gtk.Application(application_id="org.mosaic.Updater.Groups",flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)

        def children(widget):
            yield widget
            child=widget.get_first_child()
            while child is not None:
                yield from children(child)
                child=child.get_next_sibling()

        for lang in ("ru", "en"):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as d, patch.dict(
                    os.environ, {"LANGUAGE":lang, "XDG_STATE_HOME":str(Path(d)/"state")}):
                root=Path(d)/"project"; (root/"settings").mkdir(parents=True)
                (root/"flake.nix").write_text("{}")
                (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{}}},"root":"root"}')
                path=root/"settings/package-sources.json"
                original=(b'{"formatVersion":2,"applications":{"z":{"type":"package","group":"Tools","role":"fonts"},"b":{"type":"package"},'
                          b'"a":{"type":"package","group":"Tools","role":"fonts"},"c":{"type":"package","group":"Ungrouped"}},'
                          b'"modules":[{"path":"modules/a.nix","future":1.123456789012345678901}],'
                          b'"desktopModules":[]}')
                path.write_bytes(original)
                window=self.window_class(app,root); window.present()
                try:
                    context=GLib.MainContext.default()
                    deadline=time.monotonic()+5
                    while window.loading and time.monotonic()<deadline:
                        while context.pending(): context.iteration(False)
                        time.sleep(.005)
                    self.assertIsNotNone(window.model,window.last_status)
                    window.navigate("groups")
                    pane=window.content
                    if native_runtime.SHELL_LIBRARY:
                        pane=window.content.get_last_child()
                        self.assertEqual(GObject.type_name(pane),"MosaicUpdaterNativeGroups")
                    cards=[w for w in children(pane) if w.has_css_class("record")]
                    titles=[w.get_first_child().get_text() for w in cards]
                    self.assertEqual(titles,[tr("Без группы","Ungrouped"),"Tools","Ungrouped",tr("Роль: ","Role: ")+"fonts"])
                    details=[w.get_first_child().get_next_sibling().get_text() for w in cards]
                    self.assertEqual(details,["b","a, z","c","a, z"])
                    self.assertFalse(any(isinstance(w,Gtk.Entry) for w in children(cards[0])))
                    disclosures={w.get_label():w for w in children(pane) if isinstance(w,Gtk.Expander)}
                    self.assertEqual(disclosures["modules"].get_child().get_text(),pretty(decode(original)["modules"]))
                    self.assertEqual(disclosures["desktopModules"].get_child().get_text(),"[]")
                    exp=next(w for w in children(cards[1]) if isinstance(w,Gtk.Expander))
                    exp.set_expanded(True)
                    editor=next(w for w in children(cards[1]) if isinstance(w,Gtk.Entry))
                    submit=next(w for w in children(cards[1]) if isinstance(w,Gtk.Button)
                                and isinstance(w.get_child(),Gtk.Label)
                                and w.get_child().get_text()==tr("Добавить в очередь","Queue rename"))
                    self.assertEqual(editor.get_text(),"Tools")
                    editor.set_text("  ");submit.emit("clicked")
                    self.assertFalse(window.model.plan().changes)
                    self.assertTrue(window.last_error)
                    editor.set_text("  Программы  ");submit.emit("clicked")
                    pp=window.model.document["packages"]
                    self.assertEqual((pp["a"]["group"],pp["z"]["group"],pp["c"]["group"]),("Программы","Программы","Ungrouped"))
                    self.assertTrue(window.model.plan().changes)
                    window.mutate(window.model.undo)
                    self.assertFalse(window.model.plan().changes)
                    if native_runtime.SHELL_LIBRARY:
                        editor.set_text("obsolete");submit.emit("clicked")
                        self.assertFalse(window.model.plan().changes)
                    self.assertEqual(path.read_bytes(),original)
                finally: window.close()
    def test_settings_real_controls_intents_and_project_guard(self):
        from gi.repository import Gio, GLib, GObject
        import native_runtime
        from ui.widgets import tr
        Gtk=self.Gtk
        app=Gtk.Application(application_id="org.mosaic.Updater.SettingsTest",flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)

        def descendants(widget):
            yield widget
            child=widget.get_first_child()
            while child is not None:
                yield from descendants(child)
                child=child.get_next_sibling()

        for language in ("ru", "en"):
            with self.subTest(language=language), tempfile.TemporaryDirectory(prefix="Настройки ") as d, patch.dict(os.environ,{"LANGUAGE":language,"XDG_STATE_HOME":str(Path(d)/"state")}):
                def fixture(name):
                    root=Path(d)/name;root.mkdir();(root/"settings").mkdir()
                    (root/"flake.nix").write_text("{}")
                    (root/"flake.lock").write_text(json.dumps({"nodes":{"root":{"inputs":{"nixpkgs":"s","nixpkgs-unstable":"u"}},"s":{"locked":{}},"u":{"locked":{}}},"root":"root"}))
                    manifest=root/"settings/package-sources.json"
                    manifest.write_text('{"formatVersion":2,"applications":{}}')
                    return root
                a,b=fixture("Проект А"),fixture("Проект Б")
                files=[root/relative for root in (a,b) for relative in ("flake.nix","flake.lock","settings/package-sources.json")]
                original={p:p.read_bytes() for p in files}
                window=self.window_class(app,a)
                try:
                    context=GLib.MainContext.default()
                    def until(predicate):
                        end=time.monotonic()+5
                        while not predicate() and time.monotonic()<end:
                            while context.pending():context.iteration(False)
                            time.sleep(.005)
                        self.assertTrue(predicate(),window.last_status)
                    def controls():return list(descendants(window.content))
                    def click(ru,en):
                        caption=tr(ru,en)
                        matching=[w for w in controls() if isinstance(w,Gtk.Button) and isinstance(w.get_child(),Gtk.Label) and w.get_child().get_text()==caption]
                        self.assertEqual(len(matching),1,caption)
                        matching[0].emit("clicked")
                    def field(typ):return next(w for w in controls() if isinstance(w,typ))
                    def labels():return {w.get_text() for w in controls() if isinstance(w,Gtk.Label)}
                    def native_page():
                        pages=[w for w in controls() if GObject.type_name(w)=="MosaicUpdaterNativeSettings"]
                        if native_runtime.SHELL_LIBRARY:
                            self.assertEqual(len(pages),1)
                            bridge=sys.modules["ui.native_settings"]
                            self.assertEqual(Path(bridge.__file__).resolve().parent,Path(sys.modules["ui.window"].__file__).resolve().parent)
                            page=pages[0]
                            for name,typ in (("project-folder",GObject.TYPE_STRING),("has-model",GObject.TYPE_BOOLEAN),
                                             ("source-options",GObject.TYPE_STRV),("default-source",GObject.TYPE_STRING),
                                             ("theme-mode",GObject.TYPE_STRING),("advanced",GObject.TYPE_BOOLEAN)):
                                prop=page.find_property(name)
                                self.assertIsNotNone(prop,name)
                                self.assertEqual(prop.value_type,typ)
                                self.assertTrue(prop.flags&GObject.ParamFlags.CONSTRUCT_ONLY)
                            self.assertEqual(page.get_property("has-model"),window.model is not None)
                            self.assertEqual(page.get_property("project-folder"),str(window.directory))
                            self.assertEqual(list(page.get_property("source-options")),list(window.source_options))
                            for signal,types in (("open-project",(GObject.TYPE_STRING,)),("choose-directory",()),
                                    ("use-preferences",(GObject.TYPE_STRING,GObject.TYPE_STRING,GObject.TYPE_BOOLEAN)),("clear-search-cache",())):
                                info=GObject.signal_query(GObject.signal_lookup(signal,page.__gtype__))
                                self.assertIsNotNone(info,signal)
                                self.assertEqual(tuple(info.param_types),types)
                                self.assertEqual(info.return_type,GObject.TYPE_NONE)
                            return page
                        self.assertFalse(pages)
                        return None

                    # The pending project's Settings route exposes only the folder controls.
                    window.lookup_action("settings").activate(None)
                    self.assertIsNone(window.model)
                    native_page()
                    self.assertEqual(field(Gtk.Entry).get_text(),str(a))
                    self.assertFalse(any(isinstance(w,Gtk.DropDown) for w in controls()))
                    self.assertIn(tr("Выбрать папку…","Choose folder…"),labels())
                    window.present()
                    until(lambda:not window.loading)
                    self.assertIsNotNone(window.model,window.last_status)
                    page=native_page()
                    required=(
                        ("Рабочая копия","Working copy"),("Папка проекта","Project folder"),
                        ("Открыть","Open"),("Выбрать папку…","Choose folder…"),
                        ("Параметры окна","Window preferences"),
                        ("Действуют в этом окне, не изменяют проект.","Apply to this window only; do not modify the project."),
                        ("Канал по умолчанию","Default channel"),("Тема","Theme"),
                        ("Сохранить параметры окна","Use these preferences"),
                        ("Очистить кеш поиска","Clear search cache"),
                        ("Ограничения сборки задаёт Nix daemon. Это окно не меняет системные настройки.","Build limits are managed by the Nix daemon. This window does not change system settings."))
                    self.assertTrue({tr(*pair) for pair in required}<=labels())
                    dropdowns=[w for w in controls() if isinstance(w,Gtk.DropDown)]
                    self.assertEqual(len(dropdowns),2)
                    source,theme=dropdowns
                    def options(control):
                        model=control.get_model()
                        return [model.get_item(i).get_string() for i in range(model.get_n_items())]
                    self.assertEqual(options(source),["stable","unstable"])
                    self.assertEqual(options(theme),["system","dark","light"])
                    advanced=field(Gtk.CheckButton)
                    self.assertEqual(advanced.get_label(),tr("Расширенный редактор","Advanced editor"))
                    self.assertEqual((source.get_selected(),theme.get_selected(),advanced.get_active()),(0,0,False))
                    source.set_selected(1);theme.set_selected(1);advanced.set_active(True)
                    self.assertEqual((window.default_source,window.theme_mode,window.advanced),("stable","system",False))
                    click("Сохранить параметры окна","Use these preferences")
                    self.assertEqual((window.default_source,window.theme_mode,window.advanced),("unstable","dark",True))
                    self.assertEqual(window.last_status,tr("Параметры окна изменены.","Window preferences updated."))
                    if page:
                        # Typed but invalid intent must not change the authoritative preferences.
                        page.emit("use-preferences","foreign","light",False)
                        page.emit("use-preferences","stable","foreign",False)
                        self.assertEqual((window.default_source,window.theme_mode,window.advanced),("unstable","dark",True))
                    old_catalog=window.catalog
                    window.ticket=old_catalog.begin("abc");ticket=window.ticket
                    window.search_text="abc";window.rows=[{"attribute":"abc"}];window.offset=1
                    click("Очистить кеш поиска","Clear search cache")
                    self.assertIsNot(window.catalog,old_catalog)
                    self.assertFalse(old_catalog.current(ticket))
                    self.assertEqual((window.search_text,window.rows,window.offset,window.ticket),("",[],None,None))
                    self.assertEqual(window.last_status,tr("Кеш поиска очищен.","Search cache cleared."))

                    window.mutate(lambda:window.model.add_package("cowsay","stable","Tests"))
                    self.assertTrue(window.model.plan().changes)
                    self.assertEqual([w.get_selected() for w in controls() if isinstance(w,Gtk.DropDown)],[1,1])
                    self.assertTrue(field(Gtk.CheckButton).get_active())
                    field(Gtk.Entry).set_text(str(b))
                    click("Открыть","Open")
                    self.assertEqual(window.directory,a)
                    self.assertFalse(window.loading)
                    self.assertTrue(window.model.plan().changes)
                    self.assertEqual(window.last_status,tr("Сохраните или отмените текущую очередь перед сменой проекта.","Save or discard this queue before changing projects."))
                    self.assertEqual({p:p.read_bytes() for p in files},original)
                    stale=native_page()
                    window.mutate(window.model.undo)
                    self.assertFalse(window.model.plan().changes)
                    if stale:
                        self.assertIsNone(stale.get_root())
                        status,catalog=window.last_status,window.catalog
                        stale.emit("open-project",str(b));stale.emit("choose-directory")
                        stale.emit("use-preferences","stable","light",False);stale.emit("clear-search-cache")
                        self.assertEqual((window.directory,window.default_source,window.theme_mode,window.advanced),(a,"unstable","dark",True))
                        self.assertEqual(window.last_status,status)
                        self.assertIs(window.catalog,catalog)
                    field(Gtk.Entry).set_text(str(b))
                    click("Открыть","Open")
                    until(lambda:not window.loading)
                    self.assertEqual(window.directory,b)
                    self.assertIsNotNone(window.model,window.last_status)
                    self.assertEqual((window.default_source,window.theme_mode,window.advanced),("stable","dark",True))
                    self.assertEqual({p:p.read_bytes() for p in files},original)
                finally:window.close()

    def test_native_catalogue_inventory_real_rows_and_stale_intents(self):
        import threading
        from gi.repository import Gio, GLib, GObject
        from apps_catalog import Catalog
        import native_runtime
        from ui.widgets import tr
        Gtk=self.Gtk
        app=Gtk.Application(application_id="org.mosaic.Updater.CatalogueTest",flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)

        def children(widget):
            yield widget
            child=widget.get_first_child()
            while child is not None:
                yield from children(child)
                child=child.get_next_sibling()

        for language in ("ru","en"):
            with self.subTest(language=language), tempfile.TemporaryDirectory(prefix="Каталог ") as d, patch.dict(os.environ,{"LANGUAGE":language,"XDG_STATE_HOME":str(Path(d)/"state")}):
                root=Path(d)/"Проект";root.mkdir();(root/"settings").mkdir()
                (root/"flake.nix").write_text("{}")
                (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{"nixpkgs":"s"}},"s":{"locked":{}}},"root":"root"}')
                names=[f"demo{i:02}" for i in range(26)]
                packages={name:{"source":"stable"} for name in names[:-1]}
                packages["demo00"]["group"]=packages["demo24"]["group"]="Медиа"
                packages["demo01"]["group"]="Audio"
                packages["all-other"]={"source":"stable","group":"Другое"}
                manifest=root/"settings/package-sources.json"
                from manifest import pack
                manifest.write_text(json.dumps(pack({"packages":packages})))
                primary_files=[root/"flake.nix",root/"flake.lock",manifest]
                original={p:p.read_bytes() for p in primary_files}
                old_started,old_release,old_finished=threading.Event(),threading.Event(),threading.Event()
                window=self.window_class(app,root);window.present()
                try:
                    context=GLib.MainContext.default()
                    def until(predicate, seconds=8):
                        end=time.monotonic()+seconds
                        while not predicate() and time.monotonic()<end:
                            while context.pending():context.iteration(False)
                            time.sleep(.005)
                        self.assertTrue(predicate(),window.last_status)
                    def controls():return list(children(window.content))
                    def labels():return {w.get_text() for w in controls() if isinstance(w,Gtk.Label)}
                    def buttons():
                        return [(w,w.get_child().get_text()) for w in controls()
                                if isinstance(w,Gtk.Button) and isinstance(w.get_child(),Gtk.Label)]
                    def button(caption):
                        found=[w for w,text in buttons() if text==caption]
                        self.assertEqual(len(found),1,caption)
                        return found[0]
                    def action_names(prefix):
                        return [text[len(prefix):] for _,text in buttons() if text.startswith(prefix)]
                    def native_view(type_name, row_type=None):
                        found=[w for w in controls() if GObject.type_name(w)==type_name]
                        if not native_runtime.SHELL_LIBRARY:
                            self.assertFalse(found)
                            return None
                        self.assertEqual(len(found),1,type_name)
                        view=found[0]
                        if row_type:
                            prop=view.find_property("rows")
                            self.assertTrue(prop.flags&GObject.ParamFlags.CONSTRUCT_ONLY)
                            self.assertEqual(view.get_property("rows").get_type_string(),row_type)
                        module=sys.modules["ui.native_catalog"]
                        self.assertEqual(Path(module.__file__).resolve().parent,Path(sys.modules["ui.window"].__file__).resolve().parent)
                        return view
                    def choose_group(caption):
                        selector=next(w for w in controls() if isinstance(w,Gtk.DropDown))
                        model=selector.get_model()
                        values=[model.get_item(i).get_string() for i in range(model.get_n_items())]
                        self.assertEqual(values,[tr("Все группы","All groups"),tr("Без группы","Ungrouped"),"Audio","Другое","Медиа"])
                        selector.set_selected(values.index(caption))

                    until(lambda:not window.loading)
                    self.assertIsNotNone(window.model,window.last_status)
                    # Production Catalog with deterministic source metadata; both actual
                    # worker tickets and Rust rank engine are exercised. Supersede one
                    # blocked old request before allowing its provider to return.
                    def evaluate(_root,src,prefix="",packages=None,details=False):
                        if prefix=="old" and packages is None:
                            old_started.set()
                            if not old_release.wait(10):raise RuntimeError("test provider was not released")
                            old_finished.set()
                            return ["pkg"]
                        if packages is None:return names
                        return {n:{"available":True,"version":"1.0","description":"Fixture","license":"GPL"} for n in packages}
                    window.catalog=Catalog(root,read_context=lambda _:{"system":"test","channels":{"stable":{"revision":"fixture"}}},evaluate=evaluate)
                    window.lookup_action("search").activate(None)
                    catalog_page=native_view("MosaicUpdaterNativeCatalog")
                    hint=tr("Ищите по имени, например vlc. Допустимы вложенные атрибуты.","Search by package name, for example vlc. Nested attributes are supported.")
                    self.assertIn(hint,labels())
                    focus=window.get_focus()
                    self.assertIsNotNone(focus)
                    self.assertTrue(focus is window.search_entry or focus.is_ancestor(window.search_entry))
                    self.assertEqual(window.search_entry.get_placeholder_text(),tr("Найти приложение или pkgs.атрибут","Search for an application or pkgs.attribute"))
                    window.search_entry.set_text("old.pkg");old_ticket=window.ticket
                    window.search_entry.emit("activate")
                    until(old_started.is_set)
                    window.search_entry.set_text("demo");window.search_entry.emit("activate")
                    old_release.set()
                    until(lambda:old_finished.is_set() and window.queried and not window.fetching)
                    self.assertFalse(window.catalog.current(old_ticket))
                    self.assertEqual([r["attribute"] for r in window.rows],names[:24])
                    self.assertEqual(window.offset,24)
                    prefix=tr("Открыть карточку","Open details")+" · "
                    self.assertEqual(action_names(prefix),names[:24])
                    stale=native_view("MosaicUpdaterNativeCatalogResults","a(ss)")
                    if stale is not None:
                        self.assertEqual([r[0] for r in stale.get_property("rows").unpack()],names[:24])
                    choose_group("Медиа")
                    self.assertEqual(action_names(prefix),["demo00"])
                    if stale is not None:
                        self.assertIsNone(stale.get_root())
                        stale.emit("open-details","demo01");stale.emit("show-more")
                        current=native_view("MosaicUpdaterNativeCatalogResults","a(ss)")
                        current.emit("open-details","demo01") # row exists in raw data, but is filtered out
                        self.assertIsNone(window.detail_id)
                        self.assertFalse(window.fetching)
                        self.assertEqual(window.offset,24)
                    button(tr("Показать ещё","Show more")).emit("clicked")
                    until(lambda:window.queried and not window.fetching and window.offset is None)
                    self.assertEqual([r["attribute"] for r in window.rows],names)
                    self.assertEqual(action_names(prefix),["demo00","demo24"])
                    choose_group("Другое")
                    self.assertFalse(action_names(prefix))
                    self.assertIn(tr("Ничего не найдено.","No results."),labels())
                    choose_group(tr("Без группы","Ungrouped"))
                    self.assertEqual(action_names(prefix),names[2:24]+["demo25"])
                    choose_group("Медиа")
                    button(prefix+"demo24").emit("clicked")
                    self.assertEqual(window.detail_id,("catalog","demo24"))
                    window.lookup_action("catalog").activate(None)
                    self.assertEqual(window.search_entry.get_text(),"demo")
                    self.assertEqual(window.group_filter,"Медиа")
                    self.assertEqual(action_names(prefix),["demo00","demo24"])
                    if catalog_page is not None:
                        search_version,ticket=window.search_version,window.ticket
                        catalog_page.emit("search-changed","fake");catalog_page.emit("submit-search");catalog_page.emit("group-changed",0)
                        self.assertEqual((window.search_version,window.ticket,window.group_filter),(search_version,ticket,"Медиа"))
                        self.assertFalse(window.fetching)
                    self.assertEqual({p:p.read_bytes() for p in primary_files},original)

                    # Actual inventory pagination, exact section/key details, and
                    # the existing opt-in advanced form remain connected to Model.
                    window.lookup_action("mine").activate(None)
                    mine=native_view("MosaicUpdaterNativeInventory","a(sss)")
                    details=tr("Открыть","Details")+" · "
                    prev,next_=tr("Назад · страница","Previous page"),tr("Дальше · страница","Next page")
                    self.assertIn(tr("Записи: ","Records: ")+"1–24 / 26",labels())
                    self.assertEqual(action_names(details),["all-other",*names[:23]])
                    self.assertFalse(button(prev).get_sensitive());self.assertTrue(button(next_).get_sensitive())
                    if mine is not None:
                        mine.emit("move-page",-1);mine.emit("open-record","external","demo00")
                        self.assertEqual(window.mine_page,0);self.assertIsNone(window.detail_id)
                    button(next_).emit("clicked")
                    self.assertEqual(window.mine_page,1)
                    self.assertIn(tr("Записи: ","Records: ")+"25–26 / 26",labels())
                    self.assertEqual(action_names(details),["demo23","demo24"])
                    self.assertTrue(button(prev).get_sensitive());self.assertFalse(button(next_).get_sensitive())
                    if mine is not None:
                        self.assertIsNone(mine.get_root());mine.emit("open-record","packages","demo00");mine.emit("move-page",1)
                        self.assertEqual(window.mine_page,1);self.assertIsNone(window.detail_id)
                    button(details+"demo24").emit("clicked")
                    self.assertEqual(window.detail_id,("packages","demo24"))
                    window.lookup_action("mine").activate(None)
                    window.advanced=True;window.render()
                    self.assertTrue(any(isinstance(w,Gtk.Expander) and w.get_label()==tr("Редактор типа сборки","Build-type editor") for w in controls()))
                    button(prev).emit("clicked")
                    self.assertEqual(window.mine_page,0)
                    self.assertFalse(window.model.plan().changes)
                    self.assertEqual({p:p.read_bytes() for p in primary_files},original)

                    # One real compare in each VM variant, on a separate input-free
                    # flake. No injected generation or desktop records. Unknown
                    # availability remains valid for this isolated guest.
                    if language=="en":
                        compare=Path(d)/"Пустой";compare.mkdir();(compare/"settings").mkdir()
                        (compare/"flake.nix").write_text('{ outputs = { self }: { mosaicApplications = { system="x86_64-linux"; channels={}; packages={}; }; }; }')
                        (compare/"flake.lock").write_text('{"nodes":{"root":{"inputs":{}}},"root":"root","version":7}')
                        (compare/"settings/package-sources.json").write_text('{"formatVersion":2,"applications":{}}')
                        compare_files={p:p.read_bytes() for p in (compare/"flake.nix",compare/"flake.lock",compare/"settings/package-sources.json")}
                        window.open_project(compare);until(lambda:not window.loading)
                        self.assertIsNotNone(window.model,window.last_status)
                        self.assertEqual(window.directory,compare)
                        self.assertIn(tr("Нет записей. Найдите приложение в каталоге.","No entries. Find an application in the catalogue."),labels())
                        button(tr("Сверить с активным поколением","Compare with active generation")).emit("clicked")
                        until(lambda:window.inv_fetched,35)
                        self.assertTrue(isinstance(window.inv,list))
                        self.assertFalse(window.model.plan().changes)
                        self.assertEqual({p:p.read_bytes() for p in compare_files},compare_files)
                finally:
                    old_release.set();window.close()

    def test_actual_navigation_allocations_across_breakpoint_keep_editor_state(self):
        from gi.repository import Gio, GLib
        from ui.presentation import PAGES
        Gtk=self.Gtk
        app=Gtk.Application(application_id="org.mosaic.Updater.LayoutTest",flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)
        settings=Gtk.Settings.get_default(); original_font=settings.props.gtk_font_name
        context=GLib.MainContext.default()
        def until(predicate):
            deadline=time.monotonic()+7
            while time.monotonic()<deadline:
                while context.pending():context.iteration(False)
                if predicate(): return
                time.sleep(.005)
            self.assertTrue(predicate(),"GTK did not allocate the requested geometry")
        def bounds(widget,parent):
            ok,r=widget.compute_bounds(parent)
            self.assertTrue(ok)
            return r
        def in_tree(w,parent):
            return w is not None and (w==parent or w.is_ancestor(parent))
        try:
            for language in ("ru","en"):
                with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"LANGUAGE":language,"XDG_STATE_HOME":str(Path(d)/"state")}):
                    root=Path(d)/"work"; (root/"settings").mkdir(parents=True)
                    (root/"flake.nix").write_text("{}")
                    (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{"nixpkgs":"s"}},"s":{"locked":{}}},"root":"root"}')
                    path=root/"settings/package-sources.json"
                    raw=b'{"formatVersion":2,"applications":{}}';path.write_bytes(raw)
                    window=self.window_class(app,root)
                    # No window-manager shadow in the viewport figures. The normal
                    # decorated entry point is exercised in the separate Store smoke.
                    window.set_decorated(False);window.present()
                    try:
                        until(lambda:not window.loading)
                        self.assertIsNotNone(window.model,window.last_status)
                        window.mutate(lambda:window.model.add_package("fixture","stable","Group"))
                        window.lookup_action("catalog").activate(None)
                        search=window.search_entry;search.set_text("fixture")
                        # Cancel the query; this test is for resize, not network I/O.
                        if window.debounce: GLib.source_remove(window.debounce);window.debounce=0
                        window.group_filter="Group"
                        self.assertTrue(search.grab_focus())
                        queue=window.model.plan().content
                        for font in ("Sans 10","Sans 16"):
                            settings.props.gtk_font_name=font
                            for wi,hi in ((640,480),(759,600),(760,600),(761,600),(990,700),(1280,800)):
                                window.set_default_size(wi,hi)
                                until(lambda:window.get_width()==wi and window.get_height()==hi)
                                if font=="Sans 10":
                                    until(lambda:window.menu.get_visible()==(wi<760))
                                if wi in (640,990,1280):
                                    self.assertEqual(window.menu.get_visible(),wi==640)
                                self.assertNotEqual(window.side_scroll.get_visible(),window.menu.get_visible())
                                self.assertEqual(window.route,"catalog")
                                self.assertIs(window.search_entry,search)
                                self.assertTrue(in_tree(window.get_focus(),search))
                                self.assertEqual(search.get_text(),"fixture")
                                self.assertEqual(window.group_filter,"Group")
                                self.assertEqual(window.model.plan().content,queue)
                                rail=window.side_scroll.get_min_content_width()
                                print("Mosaic nav probe",language,font,wi,hi,
                                      "compact",window.menu.get_visible(),"rail-target",rail,
                                      "rail-request",window.side_scroll.get_size_request()[0],
                                      "actual",window.side_scroll.get_width(),flush=True)
                                if not window.side_scroll.get_visible():continue
                                # NEVER ignores min-content-width in GTK 4.22.
                                # Assert the real GTK measure AND allocation, not
                                # merely the requested property.
                                measured=window.side_scroll.measure(Gtk.Orientation.HORIZONTAL,-1)[0]
                                self.assertGreaterEqual(rail,220)
                                self.assertGreaterEqual(measured,rail,(language,font,wi,hi,rail,measured))
                                until(lambda:window.side_scroll.get_width()>=rail)
                                self.assertGreaterEqual(window.side_scroll.get_width(),220)
                                heights=[]
                                for key,ru,en,_ in PAGES:
                                    btn=window.nav[key]; caption=btn.get_child().get_last_child()
                                    self.assertEqual(caption.get_text(),en if language=="en" else ru)
                                    self.assertFalse(caption.get_wrap());self.assertEqual(caption.get_layout().get_line_count(),1)
                                    self.assertLessEqual(caption.get_layout().get_pixel_size()[0],caption.get_width()+1)
                                    r=bounds(btn,window.side_scroll);heights.append(round(r.get_height()))
                                    if wi==990 and font=="Sans 10":
                                        self.assertGreaterEqual(r.get_y(),0)
                                        self.assertLessEqual(r.get_y()+r.get_height(),window.side_scroll.get_height()+1)
                                self.assertEqual(len(set(heights)),1,(wi,hi,font,language,heights))
                                if font=="Sans 10":self.assertTrue(40<=heights[0]<=44,heights)
                                print("Mosaic nav actual",language,font,wi,hi,window.side_scroll.get_width(),heights[0],flush=True)
                        window.nav["catalog"].grab_focus()
                        window.set_default_size(640,480)
                        until(lambda:in_tree(window.get_focus(),window.menu))
                        window.set_default_size(990,700)
                        until(lambda:in_tree(window.get_focus(),window.nav["catalog"]))
                        self.assertEqual(path.read_bytes(),raw)
                    finally:window.close()
        finally:settings.props.gtk_font_name=original_font

    def test_all_routes_and_keyboard_actions_keep_original(self):
        from ui.presentation import PAGES
        from gi.repository import Gio, GLib
        app=self.Gtk.Application(application_id="org.mosaic.Updater.Test", flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)
        with tempfile.TemporaryDirectory(prefix="папка с пробелами ") as d, patch.dict(os.environ,{"XDG_STATE_HOME":str(Path(d)/"state")}):
            root=Path(d)/"проект";root.mkdir();(root/"settings").mkdir()
            (root/"flake.nix").write_text("{}")
            (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{"nixpkgs":"s"}},"s":{"locked":{}}},"root":"root"}')
            path=root/"settings/package-sources.json"; path.write_text('{"formatVersion":2,"applications":{}}')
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
                self.assertEqual(window.model.document.get("choices",{}),{})
                self.assertEqual(path.read_bytes(),original)
                window.lookup_action("changes").activate(None)
                self.assertTrue(window.model.plan().changes)
                window.mutate(window.model.undo)
                self.assertFalse(window.model.plan().changes)
                self.assertEqual(path.read_bytes(),original)
            finally: window.close()

    def test_overview_recovery_intents_keep_project_bytes(self):
        """The actual recovery buttons, confirmation, and bilingual route labels."""
        import native_runtime
        from gi.repository import Gio, GLib, GObject
        from project_model import ProjectModel
        from ui.presentation import DraftStore
        from ui.widgets import tr
        Gtk = self.Gtk
        app = Gtk.Application(application_id="org.mosaic.Updater.Test.Overview",
                              flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)

        def children(widget):
            yield widget
            child = widget.get_first_child()
            while child is not None:
                yield from children(child)
                child = child.get_next_sibling()

        def button(parent, text):
            return next(w for w in children(parent) if isinstance(w, Gtk.Button)
                        and any(isinstance(c, Gtk.Label) and c.get_text() == text
                                for c in children(w)))

        context = GLib.MainContext.default()
        for locale in ("ru", "en"):
            for treatment in ("restore", "discard"):
                with self.subTest(locale=locale, treatment=treatment), tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {
                    "LANGUAGE":locale, "XDG_STATE_HOME":str(Path(d)/"state")
                }):
                    root = Path(d)/"Проект с пробелами"
                    (root/"settings").mkdir(parents=True)
                    (root/"flake.nix").write_text("{}")
                    (root/"flake.lock").write_text('{"nodes":{"root":{"inputs":{"nixpkgs":"s"}},"s":{"locked":{"repo":"nixpkgs"}}},"root":"root"}')
                    manifest = root/"settings/package-sources.json"
                    original = b'{"formatVersion":2,"applications":{},"future":{"decimal":1.2345678901234567890123456789}}\n'
                    manifest.write_bytes(original)
                    model = ProjectModel.open(root, channels=("stable",))
                    model.add_package("vlc", "stable", "Видео")
                    expected = model.plan().content
                    store = DraftStore(root)
                    store.write(model.dump_draft())
                    saved = store.read()
                    window = self.window_class(app, root)
                    window.present()
                    try:
                        end = time.monotonic()+5
                        while window.loading and time.monotonic()<end:
                            while context.pending(): context.iteration(False)
                            time.sleep(.005)
                        self.assertFalse(window.loading, window.last_status)
                        self.assertIsNotNone(window.model, window.last_status)
                        self.assertEqual(window.saved_draft, saved)
                        if native_runtime.SHELL_LIBRARY:
                            page = next(w for w in children(window.content)
                                        if GObject.type_name(w) == "MosaicUpdaterNativeOverview")
                            # Only the native candidate registers this type. A legacy page
                            # hidden behind the Rust shell is not acceptance.
                            self.assertIs(page.get_parent(), window.content)
                        else:
                            page = window.content
                        texts = {w.get_text() for w in children(page) if isinstance(w, Gtk.Label)}
                        self.assertIn(str(root), texts)
                        self.assertIn(tr("Найден сохранённый черновик", "Recovered draft available"), texts)
                        self.assertIn(tr("Активное поколение", "Active generation"), texts)
                        restore_label = tr("Восстановить черновик", "Restore draft")
                        discard_label = tr("Удалить черновик", "Discard draft")
                        # Navigation uses actual page buttons. A detached native page must
                        # no longer be able to issue a recovery command.
                        stale = button(page, restore_label)
                        button(page, tr("Найти приложение", "Find an application")).emit("clicked")
                        self.assertEqual(window.route, "catalog")
                        focus = window.get_focus()
                        self.assertIsNotNone(focus)
                        self.assertTrue(focus is window.search_entry or focus.is_ancestor(window.search_entry))
                        if native_runtime.SHELL_LIBRARY:
                            stale.emit("clicked")
                            self.assertEqual(window.saved_draft, saved)
                            self.assertFalse(window.model.plan().changes)
                        window.lookup_action("overview").activate(None)
                        button(window.content, tr("Проверить обновления", "Check updates")).emit("clicked")
                        self.assertEqual(window.route, "updates")
                        window.lookup_action("overview").activate(None)
                        button(window.content, tr("Журнал", "History")).emit("clicked")
                        self.assertEqual(window.route, "history")
                        window.lookup_action("overview").activate(None)
                        # The discard action must require the existing modal confirmation.
                        def discard_dialog():
                            button(window.content, discard_label).emit("clicked")
                            dialog = next(w for w in Gtk.Window.list_toplevels()
                                          if isinstance(w, Gtk.MessageDialog) and w.get_visible()
                                          and w.get_transient_for() == window)
                            self.assertTrue(dialog.get_modal())
                            return dialog
                        dialog = discard_dialog()
                        self.assertEqual(store.read(), saved)
                        dialog.response(Gtk.ResponseType.CANCEL)
                        self.assertEqual(store.read(), saved)
                        self.assertEqual(window.saved_draft, saved)
                        self.assertFalse(window.model.plan().changes)
                        if treatment == "restore":
                            button(window.content, restore_label).emit("clicked")
                            self.assertEqual(window.model.plan().content, expected)
                            self.assertTrue(window.model.plan().changes)
                            self.assertIsNotNone(store.read())
                            window.mutate(window.model.undo)
                        else:
                            discard_dialog().response(Gtk.ResponseType.OK)
                            self.assertFalse(window.model.plan().changes)
                        self.assertIsNone(window.saved_draft)
                        self.assertIsNone(store.read())
                        self.assertEqual(manifest.read_bytes(), original)
                        remaining = {w.get_text() for w in children(window.content) if isinstance(w, Gtk.Label)}
                        self.assertNotIn(restore_label, remaining)
                        self.assertNotIn(discard_label, remaining)
                    finally:
                        window.close()

    def test_sources_and_updates_native_controls_keep_exact_proposals(self):
        """Real GTK clicks, real preview/queue model, deterministic offline I/O."""
        from copy import deepcopy
        from decimal import Decimal
        from gi.repository import Gio, GLib, GObject
        import apps_updates as up
        import native_runtime
        from ui.presentation import pretty
        from ui.widgets import tr
        Gtk = self.Gtk
        app = Gtk.Application(application_id="org.mosaic.Updater.Test.SourcesUpdates",
                              flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)
        context = GLib.MainContext.default()

        def children(widget):
            yield widget
            child=widget.get_first_child()
            while child is not None:
                yield from children(child)
                child=child.get_next_sibling()

        def button(parent,text):
            return next(w for w in children(parent) if isinstance(w,Gtk.Button)
                        and isinstance(w.get_child(),Gtk.Label) and w.get_child().get_text()==text)

        def card(parent,title):
            return next(w for w in children(parent) if isinstance(w,Gtk.Box)
                        and isinstance(w.get_first_child(),Gtk.Label) and w.get_first_child().get_text()==title)

        def disclosure(parent,title):
            return next(w for w in children(parent) if isinstance(w,Gtk.Expander) and w.get_label()==title)

        for locale in ("ru","en"):
            with self.subTest(locale=locale), tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{
                "LANGUAGE":locale,"XDG_STATE_HOME":str(Path(d)/"state")
            }):
                root=Path(d)/"Проект с пробелами"
                (root/"settings").mkdir(parents=True)
                (root/"versions").mkdir()
                hash_= "sha256-"+"A"*43+"="
                lock={"version":7,"root":"root","nodes":{"root":{"inputs":{"nixpkgs":"n","vibeshell":"v"}},
                    "n":{"original":{"owner":"NixOS","repo":"nixpkgs","ref":"stable","type":"github"},
                         "locked":{"rev":"a"*40,"narHash":hash_}},
                    "v":{"original":{"owner":"alice","repo":"Shell","ref":"release/main","type":"github"},
                         "locked":{"rev":"b"*40,"narHash":hash_}}}}
                for node in (lock["nodes"]["n"],lock["nodes"]["v"]):
                    node["locked"].update({k:node["original"][k] for k in ("owner","repo","type")})
                exact="1.123456789012345678901234567890123456789"
                from manifest import pack
                doc={"editor":{"name":"idea","version":"3","sha256":"old","buildNumber":"3.0","extra":9},
                     "shell":{"repo":"alice/Shell","ref":"release/main","rev":"b"*40,"narHash":hash_}}
                raw=json.dumps(pack(doc)).encode().replace(b'"extra": 9',b'"extra": '+exact.encode())
                self.assertIn(exact.encode(),raw)
                manifest=root/"settings/package-sources.json";manifest.write_bytes(raw)
                original_lock=json.dumps(lock).encode();(root/"flake.lock").write_bytes(original_lock)
                (root/"flake.nix").write_text("{}")
                release=up.backend.Release("4","https://download.jetbrains.com/idea/idea-4.tar.gz","a"*64,"4.0")

                # Replace only upstream/network/evaluator I/O. Updates still performs
                # snapshot creation, revision checks, exact diff/lock validation.
                def update_inputs(staged,name):
                    self.assertNotEqual(staged,root)
                    candidate=json.loads((staged/"flake.lock").read_bytes())
                    node=candidate["nodes"]["root"]["inputs"][name]
                    candidate["nodes"][node]["locked"]["rev"]="c"*40
                    (staged/"flake.lock").write_text(json.dumps(candidate))
                def packages(staged):
                    node=json.loads((staged/"flake.lock").read_bytes())["nodes"]["n"]
                    return {"fixture":{"storePath":"/store/"+node["locked"]["rev"],"desiredVersion":"1"}}

                with patch.object(up.backend,"upstream",return_value=release), \
                     patch.object(up.backend,"update_inputs",side_effect=update_inputs), \
                     patch.object(up,"context",return_value={"channels":{"stable":{"input":"nixpkgs","revision":"a"*40}}}), \
                     patch.object(up,"_packages",side_effect=packages):
                    window=self.window_class(app,root);window.present()
                    try:
                        def until(predicate):
                            end=time.monotonic()+7
                            while not predicate() and time.monotonic()<end:
                                while context.pending():context.iteration(False)
                                time.sleep(.005)
                            self.assertTrue(predicate(),window.last_status)
                        def page(type_name):
                            if not native_runtime.SHELL_LIBRARY:return window.content
                            return next(w for w in children(window.content) if GObject.type_name(w)==type_name)
                        def unchanged():
                            self.assertEqual(manifest.read_bytes(),raw)
                            self.assertEqual((root/"flake.lock").read_bytes(),original_lock)
                        until(lambda:not window.loading)
                        self.assertIsNotNone(window.model,window.last_status)
                        window.lookup_action("sources").activate(None)
                        sources=page("MosaicUpdaterNativeSources")
                        pin=card(sources,"nixpkgs")
                        exp=disclosure(pin,tr("Закрепление flake.lock","Lock details"))
                        exp.set_expanded(True)
                        self.assertEqual(exp.get_child().get_text(),pretty(lock["nodes"]["n"]["locked"]))
                        self.assertTrue(exp.get_child().get_selectable())
                        if native_runtime.SHELL_LIBRARY:
                            sources.emit("open-source",2**32-1)
                            self.assertIsNone(window.detail_id)
                        editor_link=button(sources,"idea · editor")
                        editor_link.emit("clicked")
                        self.assertEqual(window.detail_id,("editor","idea"))
                        unchanged()
                        window.lookup_action("updates").activate(None)
                        if native_runtime.SHELL_LIBRARY:
                            editor_link.emit("clicked")
                            self.assertIsNone(window.detail_id)
                        updates=page("MosaicUpdaterNativeUpdates")
                        inputs=[w for w in children(updates) if isinstance(w,Gtk.Entry)]
                        self.assertEqual(len(inputs),1)
                        inputs[0].set_text(" idea ")
                        button(updates,tr("Проверить релиз","Check release")).emit("clicked")
                        until(lambda:"release / idea" in window.result_updates)
                        row=window.result_updates["release / idea"]
                        self.assertEqual(row["status"],"update",row)
                        self.assertEqual(row["changes"][0]["before"]["extra"],Decimal(exact))
                        updates=page("MosaicUpdaterNativeUpdates")
                        release_card=card(updates,"release / idea")
                        proposed=disclosure(release_card,tr("Предложенные изменения","Proposed changes"))
                        self.assertIn(exact,proposed.get_child().get_text())
                        self.assertEqual(proposed.get_child().get_text(),pretty(row["changes"]))
                        if native_runtime.SHELL_LIBRARY:
                            updates.emit("stage-result",2**32-1)
                            self.assertFalse(window.model.plan().changes)
                            # Result object replaced before repaint: the old card must
                            # not stage a previous preview or substitute the new one.
                            replacement=deepcopy(row);replacement["checked_at"]="new-preview"
                            window.result_updates["release / idea"]=replacement
                            button(release_card,tr("В очередь","Queue update")).emit("clicked")
                            self.assertFalse(window.model.plan().changes)
                            self.assertEqual(window.last_status,tr("Проверка устарела. Повторите сравнение.","The preview is stale. Check again."))
                            window.result_updates["release / idea"]=row
                            window.render()
                            updates=page("MosaicUpdaterNativeUpdates");release_card=card(updates,"release / idea")
                        button(release_card,tr("В очередь","Queue update")).emit("clicked")
                        self.assertEqual(window.model.document["editor"]["version"],"4")
                        self.assertEqual(window.model.document["editor"]["extra"],Decimal(exact))
                        self.assertIn(exact.encode(),window.model.plan().content)
                        unchanged()
                        window.mutate(window.model.undo)
                        self.assertFalse(window.model.plan().changes)
                        updates=page("MosaicUpdaterNativeUpdates")
                        channels=[w for w in children(updates) if isinstance(w,Gtk.DropDown)]
                        self.assertEqual(len(channels),1)
                        self.assertEqual(channels[0].get_selected_item().get_string(),"stable")
                        if native_runtime.SHELL_LIBRARY:
                            updates.emit("check-channel","not-a-displayed-channel")
                            self.assertNotIn("channel / not-a-displayed-channel",window.result_updates)
                        button(updates,tr("Сравнить канал","Compare channel")).emit("clicked")
                        until(lambda:"channel / stable" in window.result_updates)
                        row=window.result_updates["channel / stable"]
                        self.assertEqual(row["status"],"changed",row)
                        self.assertEqual(row["affected"][0]["key"],"fixture")
                        updates=page("MosaicUpdaterNativeUpdates"); channel_card=card(updates,"channel / stable")
                        self.assertEqual(disclosure(channel_card,tr("Затронутые пакеты","Affected packages")).get_child().get_text(),pretty(row["affected"]))
                        queue_button=button(channel_card,tr("В очередь","Queue update"));queue_button.emit("clicked")
                        self.assertEqual(set(window.extra),{"channel / stable"})
                        unchanged()
                        window.lookup_action("changes").activate(None)
                        button(window.content,tr("Исключить обновление","Unqueue update")).emit("clicked")
                        self.assertFalse(window.extra)
                        if native_runtime.SHELL_LIBRARY:
                            queue_button.emit("clicked")
                            self.assertFalse(window.extra)
                        window.lookup_action("updates").activate(None)
                        button(page("MosaicUpdaterNativeUpdates"),tr("Проверить ветку оболочки","Check shell branch")).emit("clicked")
                        until(lambda:"shell / shell" in window.result_updates)
                        row=window.result_updates["shell / shell"]
                        self.assertEqual(row["status"],"changed",row)
                        self.assertEqual({p["file"] for p in row["changes"]},{"flake.lock"})
                        shell_card=card(page("MosaicUpdaterNativeUpdates"),"shell / shell")
                        button(shell_card,tr("В очередь","Queue update")).emit("clicked")
                        self.assertEqual(set(window.extra),{"shell / shell"})
                        self.assertEqual(len(window.extra["shell / shell"]),1)
                        plan,extras=window.candidate()
                        self.assertEqual(plan.content,raw)
                        self.assertEqual(len(extras),1)
                        self.assertFalse(window.model.plan().changes)
                        unchanged()
                        window.lookup_action("changes").activate(None)
                        button(window.content,tr("Исключить обновление","Unqueue update")).emit("clicked")
                        self.assertFalse(window.extra)
                        unchanged()
                    finally:
                        window.close()
