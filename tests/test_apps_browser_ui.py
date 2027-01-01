"""GUI presentation contracts; native widget smoke lives in test_apps_gtk.py."""
from pathlib import Path
import tempfile
import sys
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/mosaic-updater"
sys.path.insert(0, str(APP))


class Browser(unittest.TestCase):
    def test_search_pages_and_workspace_states(self):
        from ui.presentation import PAGES, PAGE_SIZE, DEBOUNCE_MS, status_key
        self.assertEqual(len(PAGES), 9)
        self.assertEqual((PAGE_SIZE, DEBOUNCE_MS), (24, 250))
        self.assertEqual(status_key(True, True, None, "unknown"), "needs_check")
        self.assertEqual(status_key(False, True, False, "ordinary"), "queued_add")
        self.assertEqual(status_key(True, False, True, "ordinary"), "queued_remove")
        self.assertEqual(status_key(False, False, True, "external"), "external")
        self.assertEqual(status_key(True, True, False, "ordinary"), "saved")
        self.assertEqual(status_key(True, True, True, "ordinary", "1", "2"), "different")
        self.assertNotEqual(status_key(True, True, True, "ordinary", "", ""), "installed")

    def test_real_lockfile_top_level_sources_only(self):
        from ui.presentation import lock_inputs, channels
        data = {"root":"root", "nodes":{"root":{"inputs":{"nixpkgs":"s", "nixpkgs-unstable":"u", "nixpkgs-custom":"c", "extra":["indirect"]}}, "s":{"locked":{"rev":"X"}}, "u":{"locked":{"rev":"Y"}}, "c":{"locked":{"rev":"Z","repo":"nixpkgs"}}, "other":{"locked":{"rev":"hidden"}}}}
        self.assertEqual(list(lock_inputs(data)), ["nixpkgs","nixpkgs-unstable","nixpkgs-custom"])
        self.assertEqual(channels(data), ("stable","unstable","nixpkgs-custom"))

    def test_manifest_sections_keep_stable_ids(self):
        from ui.presentation import records
        draft = {"appImages":[{"name":"b","version":"2"},{"name":"a","version":"1"}],"choices":{"b":"stable"},"packages":{"alias":{"attribute":"b","group":None}},"editor":{"version":"v"}}
        r = {(s,k):v for s,k,v in records(draft)}
        self.assertEqual(r["appImages","b"]["version"], "2")
        self.assertEqual(r["choices","b"], "stable")
        self.assertEqual(r["packages","alias"]["attribute"], "b")
        self.assertEqual(r["editor","idea"]["version"], "v")

    def test_draft_private_atomic_and_project_specific(self):
        from ui.presentation import DraftStore
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)/"cache"
            a=DraftStore(Path(d)/"папка 1",base); b=DraftStore(Path(d)/"папка 2",base)
            self.assertIsNone(a.read())
            self.assertFalse(base.exists(), "Browsing must not create even a draft directory")
            a.write(b'{"x":1}')
            self.assertEqual(a.read(), b'{"x":1}')
            self.assertEqual(a.path.stat().st_mode & 0o777, 0o600)
            self.assertIsNone(b.read())
            a.clear(); self.assertIsNone(a.read())


class Forms(unittest.TestCase):
    def test_typed_fields_never_accept_shell_or_executable_from_text(self):
        from ui.typed_fields import FIELDS, typed_values
        self.assertEqual(len(FIELDS),8)
        self.assertRaises(ValueError,typed_values,"archive",{"command":"anything"})
        self.assertRaises(ValueError,typed_values,"archive",{"recipe":"../x"})
        self.assertEqual(typed_values("sourceOverride",{"release.src.url":"https://host/file","release.src.hash":"sha256-x","arguments":"codex = null"}),
                         {"release":{"src":{"url":"https://host/file","hash":"sha256-x"}},"arguments":{"codex":None}})
        self.assertEqual(typed_values("github",{"patch-version":"1","patch-files":"patches/a.patch,patches/b.patch"}),
                         {"patches":{"1":["patches/a.patch","patches/b.patch"]}})

class DraftSafety(unittest.TestCase):
    def test_refuse_project_or_symlink_parent(self):
        from ui.presentation import DraftStore
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"project";root.mkdir()
            with self.assertRaises((ValueError,OSError)):DraftStore(root,root/"nested").write(b"x")
            self.assertFalse((root/"nested").exists())
            alias=Path(d)/"elsewhere";alias.symlink_to(root)
            with self.assertRaises((ValueError,OSError)):DraftStore(root,alias/"draft").write(b"x")
            self.assertFalse((root/"draft").exists())

    def test_fifo_and_public_or_linked_records_refused(self):
        from ui.presentation import DraftStore
        import os
        with tempfile.TemporaryDirectory() as d:
            s=DraftStore(Path(d)/"project",Path(d)/"cache");s.write(b"draft")
            s.path.chmod(0o644)
            with self.assertRaises((ValueError,OSError)):s.read()
            s.path.unlink();os.mkfifo(s.path,0o600)
            with self.assertRaises((ValueError,OSError)):s.read()

class SourceFields(unittest.TestCase):
    def test_submit_existing_companions_even_if_only_version_changed(self):
        from ui.typed_fields import paired_release
        before={"name":"example","version":"1","sha256":"a"*64,"unrecognised":"keep"}
        self.assertEqual(paired_release("appImages",before,{"version":"2"}),
                         {"version":"2","sha256":"a"*64})
        self.assertEqual(paired_release("shell",{"rev":"b"*40,"narHash":"existing"},{"ref":"topic"}),
                         {"ref":"topic"})

class Integration(unittest.TestCase):
    def test_candidate_bundle_stays_frozen_and_separate_from_project(self):
        from ui.queued import Bundles
        from project_model import ProjectModel
        import json
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"settings").mkdir()
            shell={"repo":"example/shell","ref":"main","rev":"a"*40,"narHash":"sha256-"+"A"*43+"=","package":"desktop"}
            path=root/"settings/package-sources.json"
            path.write_text(json.dumps({"formatVersion":2,"applications":{"mosaic-shell-tools":{"type":"shell",**shell}}}))
            original=path.read_bytes()
            ctl=Bundles();ctl.model=ProjectModel.open(root,channels=("stable",));ctl.directory=root;ctl.source_options=("stable",)
            ctl.model.add_package("vlc","stable","video")
            before=ctl.model.plan().baseline_sha256
            update={"file":"settings/package-sources.json","path":["shell"],"before":shell,
                    "after":dict(shell,package="desktop-fast"),"baseline_sha256":before}
            lock={"file":"flake.lock","path":[],"before":{},"after":{"nodes":{}},"baseline_sha256":"a"*64}
            ctl.extra={"shell":[lock,update]}
            plan,ext=ctl.candidate()
            self.assertEqual(len(ext),1)
            self.assertEqual(ctl.model.document["shell"],shell)
            self.assertEqual(json.loads(plan.content)["applications"]["mosaic-shell-tools"],dict(shell,type="shell",package="desktop-fast"))
            ctl.model.add_package("later","stable","tools")
            self.assertNotIn("later",json.loads(plan.content)["applications"])
            self.assertEqual(path.read_bytes(),original)
            ctl.extra["duplicate"]=[lock]
            self.assertRaises(ValueError,ctl.candidate)

    def test_display_decimal_is_lossless(self):
        from decimal import Decimal
        from ui.presentation import pretty
        self.assertIn("0.123456789012345678901",pretty({"x":Decimal("0.123456789012345678901")}))

class CatalogPresentation(unittest.TestCase):
    def test_aliases_are_listed_by_stable_record_key_not_display_title(self):
        from ui.presentation import catalogue_records
        doc={"packages":{"editor-a":{"attribute":"group.actual","title":"A"},
                         "editor-b":{"attribute":"group.actual","title":"B"},
                         "display-match":{"title":"group.actual"}},"choices":{"editor-a":"stable","solo":"unstable"}}
        self.assertEqual(catalogue_records(doc,"group.actual"),[("packages","editor-a"),("packages","editor-b")])
        self.assertEqual(catalogue_records(doc,"solo"),[("choices","solo")])
        self.assertEqual(catalogue_records(doc,"A"),[])

class NativeCatalogueSnapshots(unittest.TestCase):
    def test_catalogue_keeps_order_alias_group_states_and_tail_priority(self):
        import os
        from unittest.mock import patch
        from ui.native_catalog import catalog_groups, catalog_snapshot
        draft={"packages":{"a":{"attribute":"nested.app","group":"Видео"},"b":{"attribute":"nested.app","group":"Audio"},"c":{"attribute":"plain","group":""}}}
        baseline={"packages":{"a":{"attribute":"nested.app","group":"Видео"}}}
        rows=[{"attribute":"plain","versions":{"unstable":None,"stable":"1,2"}},
              {"attribute":"nested.app","versions":{"stable":"2.0"}},
              {"attribute":"free","versions":{}}]
        with patch.dict(os.environ,{"LANGUAGE":"en"}):
            self.assertEqual(catalog_groups(draft),( [None,"","","Audio","Видео"], ["All groups","Ungrouped","","Audio","Видео"]))
            expected=[("plain","unstable: —   ·   stable: 1,2\nQueued   ·   "),("nested.app","stable: 2.0\nQueued   ·   Audio   ·   Видео"),("free","\nAvailable")]
            self.assertEqual(catalog_snapshot("x",rows,draft,baseline,None,False,24,True),(expected,"more"))
            self.assertEqual(catalog_snapshot("x",rows,draft,baseline,"Видео",True,24,True),([expected[1]],"searching"))
            self.assertEqual(catalog_snapshot("x",rows,draft,baseline,"",False,None,True),([expected[0],expected[2]],"none"))
            self.assertEqual(catalog_snapshot("x",rows,draft,baseline,"missing",False,None,True),([],"no-results"))
            self.assertEqual(catalog_snapshot("  ",rows,draft,baseline,None,True,24,True),([],"hint"))
        with patch.dict(os.environ,{"LANGUAGE":"ru"}):
            self.assertEqual(catalog_snapshot("x",rows,draft,baseline,"Видео",False,None,True),([("nested.app","stable: 2.0\nВ очереди   ·   Audio   ·   Видео")],"none"))

    def test_inventory_preserves_real_states_sorting_and_clamped_pages(self):
        import os
        from unittest.mock import patch
        from ui.native_catalog import mine_snapshot
        baseline={"packages":{f"p{i:02}":{"source":"stable"} for i in range(25)}}
        draft={"packages":{k:dict(v) for k,v in baseline["packages"].items() if k!="p00"}}
        draft["packages"]["p01"]["source"]="unstable"
        inventory=[{"section":"external","key":"desktop","active":True,"source":"外部"},
                   {"section":"packages","key":"p00","active":True,"version":"1","configured_version":"1"},
                   {"section":"packages","key":"p02","active":True,"version":"2","configured_version":"2","source_changed":True}]
        with patch.dict(os.environ,{"LANGUAGE":"en"}):
            rows,page,total=mine_snapshot(draft,baseline,inventory,-9)
            self.assertEqual((page,total,len(rows)),(0,26,24))
            self.assertEqual(rows[:4],[
                ("external","desktop","external   ·   外部   ·   External"),
                ("packages","p00","packages   ·   stable   ·   Queued: remove"),
                ("packages","p01","packages   ·   unstable   ·   Queued: edit"),
                ("packages","p02","packages   ·   stable   ·   Versions differ")])
            rows,page,total=mine_snapshot(draft,baseline,inventory,90)
            self.assertEqual((page,total), (1,26))
            self.assertEqual([r[1] for r in rows],["p23","p24"])
            self.assertEqual(mine_snapshot({}, {}, [], 5), ([],0,0))

    def test_native_row_text_refuses_truncation_or_surrogate(self):
        from ui.native_catalog import native_text
        self.assertEqual(native_text("A · Б,\n"), "A · Б,\n")
        for bad in ("invalid\x00tail", "invalid\ud800"):
            with self.assertRaises(ValueError):
                native_text(bad)
