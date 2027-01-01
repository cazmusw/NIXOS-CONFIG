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
                         {"ref":"topic","rev":"b"*40,"narHash":"existing"})

class Integration(unittest.TestCase):
    def test_candidate_bundle_stays_frozen_and_separate_from_project(self):
        from ui.queued import Bundles
        from project_model import ProjectModel
        import json
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"settings").mkdir()
            shell={"repo":"example/shell","ref":"main","rev":"a"*40,"narHash":"sha256-"+"A"*43+"=","package":"desktop"}
            path=root/"settings/package-sources.json"
            path.write_text(json.dumps({"packages":{},"choices":{},"shell":shell}))
            original=path.read_bytes()
            ctl=Bundles();ctl.model=ProjectModel.open(root,channels=("stable",));ctl.directory=root;ctl.source_options=("stable",)
            ctl.model.add_package("vlc","stable","video")
            before=ctl.model.plan().baseline_sha256
            update={"file":"settings/package-sources.json","path":["shell"],"before":shell,
                    "after":dict(shell,rev="b"*40,narHash="sha256-"+"B"*43+"="),"baseline_sha256":before}
            lock={"file":"flake.lock","path":[],"before":{},"after":{"nodes":{}},"baseline_sha256":"a"*64}
            ctl.extra={"shell":[lock,update]}
            plan,ext=ctl.candidate()
            self.assertEqual(len(ext),1)
            self.assertEqual(ctl.model.document["shell"],shell)
            self.assertEqual(json.loads(plan.content)["shell"]["rev"],"b"*40)
            ctl.model.add_package("later","stable","tools")
            self.assertNotIn("later",json.loads(plan.content)["packages"])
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
