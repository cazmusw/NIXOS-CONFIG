"""User-facing manifest guarantees. No Nix daemon or system state required."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/mosaic-updater"))
import project_model as pm


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Проект с пробелами"
        (self.root / "settings").mkdir(parents=True)
        self.path = self.root / "settings/package-sources.json"

    def open(self, data=None, raw=None):
        self.path.write_bytes(raw if raw is not None else json.dumps(
            data if data is not None else {"formatVersion": 1, "packages": {}}).encode())
        return pm.ProjectModel.open(self.root)

    def test_exact_noop_preserves_space_unknown_unicode_and_inode(self):
        raw = '{ "formatVersion":1, "future": {"ключ":[null, true]} }\r\n'.encode()
        model = self.open(raw=raw)
        inode = self.path.stat().st_ino
        self.assertEqual(model.plan().content, raw)
        self.assertFalse(model.save())
        self.assertEqual(self.path.stat().st_ino, inode)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_reject_bad_json_duplicate_at_depth_and_non_object(self):
        for raw in [b'', b'{\n"a":}', b'{"a":{"x":1,"x":2}}', b'[]', b'{"a":NaN}']:
            with self.subTest(raw=raw), self.assertRaises(pm.ModelError):
                self.open(raw=raw)
            self.assertEqual(self.path.read_bytes(), raw)

    def test_bad_known_types_are_preserved_but_not_savable(self):
        for data in [{"packages": []}, {"appImages":[{"name":"a"},{"name":"a"}]}, {"formatVersion":2}]:
            m = self.open(data)
            self.assertTrue(m.plan().errors)
            self.assertEqual(json.loads(m.plan().content), data)

    def test_collapse_add_remove_and_independent_undo(self):
        m = self.open({"formatVersion":1, "extra":{"x":1}})
        m.add_package("vlc", "stable", "video")
        snapshot = m.plan()
        m.set_package_field("vlc","group","media")
        m.remove_package("vlc")
        self.assertFalse(m.plan().changes)
        self.assertTrue(m.undo())
        self.assertEqual(m.document["packages"]["vlc"]["group"],"media")
        self.assertEqual(json.loads(snapshot.content)["packages"]["vlc"]["group"],"video")

    def test_fields_collapse_rename_and_revert_one(self):
        data = {"packages":{"vlc":{"group":"video","source":"stable","future":42},
                            "mpv":{"group":"video","source":"stable"}}}
        m = self.open(data)
        m.rename_group("video","films")
        m.set_package_field("vlc","group","movies")
        self.assertEqual(len(m.plan().changes),2)
        m.revert_change(("packages","vlc","group"))
        self.assertEqual(m.document["packages"]["vlc"],data["packages"]["vlc"])
        self.assertEqual(len(m.plan().changes),1)
        m.reset()
        self.assertFalse(m.plan().changes)

    def test_choices_are_distinct_and_promote_is_atomic(self):
        m = self.open({"choices":{"vlc":"unstable"},"packages":{"vlc":{"source":"stable","x":1}}})
        self.assertEqual(m.effective("vlc")["source"],"unstable")
        with self.assertRaises(pm.ModelError):
            m.set_package_field("vlc","source","stable")
        m.promote_choice("vlc","video")
        self.assertEqual(m.document["packages"]["vlc"],{"source":"unstable","group":"video","x":1})
        self.assertNotIn("vlc",m.document["choices"])
        m.undo()
        m.remove_package("vlc")
        self.assertEqual(m.document["choices"]["vlc"],"unstable")
        self.assertTrue(any("choices" in x for x in m.consequences("vlc")))

    def test_unknown_type_readonly_and_preserved_on_unrelated_edit(self):
        record = {"type":"futureType","group":"x","future":[1]}
        m=self.open({"packages":{"a":record}})
        for op in [lambda:m.set_choice("a","unstable"),lambda:m.set_package_field("a","group","y")]:
            with self.assertRaises(pm.ModelError):
                op()
        m.add_package("vlc","stable","video")
        self.assertTrue(m.plan().warnings)
        self.assertTrue(m.save())
        self.assertEqual(json.loads(self.path.read_bytes())["packages"]["a"],record)
        self.assertFalse(m.plan().changes)

    def test_ro_paths_choices_pins_and_bad_attribute_rejected(self):
        m=self.open({"packages":{"tool":{"source":"stable","expectedVersion":"1"}}})
        for op in [lambda:m.set_choice("tool","unstable"),
                   lambda:m.add_package("evil/dir","stable","ok"),
                   lambda:m.add_package("ok","not-an-input","ok"),
                   lambda:m.set_package_field("tool","attribute","pkgs.${oops}"),
                   lambda:m.set_package_field("tool","postInstall","rm"),
                   lambda:m.set_release_fields("modules","x",{"path":"/tmp"})]:
            with self.assertRaises(pm.ModelError): op()

    def test_dependencies_roles_mime_and_replacement(self):
        m=self.open({"packages":{"wm":{"role":"compositor","source":"stable","mimeTypes":["text/plain"]},
                    "font-a":{"role":"fonts","source":"stable"},"font-b":{"role":"fonts","source":"stable"}},
                    "modules":[{"path":"modules/a.nix","requires":["wm"]}]})
        self.assertFalse(m.plan().errors)
        self.assertTrue(any("text/plain" in x for x in m.consequences("wm")))
        m.remove_package("wm")
        self.assertTrue(any("compositor" in x for x in m.plan().errors))
        self.assertTrue(any("modules/a.nix" in x for x in m.plan().warnings))
        m.add_package("wm2","stable","desktop")
        m.set_package_field("wm2","role","compositor")
        self.assertFalse(m.plan().errors)
        m.add_package("wm3","stable","desktop")
        m.set_package_field("wm3","role","compositor")
        self.assertTrue(any("wm2" in x and "wm3" in x for x in m.plan().errors))

    def test_external_merge_conflicts_and_resolution(self):
        orig={"packages":{"vlc":{"group":"video","source":"stable"}}}
        m=self.open(orig)
        m.set_package_field("vlc","group","media")
        orig["packages"]["vlc"]["future"]={"new": True}
        self.path.write_text(json.dumps(orig))
        self.assertTrue(m.save())
        self.assertTrue(m.document["packages"]["vlc"]["future"]["new"])
        m.set_package_field("vlc","group","local")
        disk=m.baseline_document
        disk["packages"]["vlc"]["group"]="external"
        raw=json.dumps(disk)
        self.path.write_text(raw)
        with self.assertRaises(pm.ConflictError) as cx: m.save()
        self.assertIn(("packages","vlc","group"),cx.exception.paths)
        self.assertEqual(self.path.read_text(),raw)
        m.rebase({("packages","vlc","group"):"disk"})
        self.assertFalse(m.plan().changes)

    def test_draft_recovery_never_writes_or_replays_on_changed_base(self):
        m=self.open()
        m.add_package("vlc","stable","video")
        draft=m.dump_draft()
        n=pm.ProjectModel.open(self.root)
        n.restore_draft(draft)
        self.assertEqual(n.plan().plan_id,m.plan().plan_id)
        self.assertNotIn("vlc",self.path.read_text())
        self.path.write_text('{"formatVersion":1,"t":2}')
        with self.assertRaises(pm.ConflictError):
            pm.ProjectModel.open(self.root).restore_draft(draft)

    def test_appimage_identity_merge_ignores_external_reorder(self):
        def record(name):
            return {"name":name,"title":name,"category":"Media","version":"1","sha256":"a"*64}
        m=self.open({"appImages":[record("first"),record("last")]})
        m.set_release_fields("appImages","first",{"version":"2","sha256":"b"*64})
        disk=m.baseline_document
        disk["appImages"].reverse()
        self.path.write_text(json.dumps(disk))
        m.save()
        self.assertEqual(m.document["appImages"],[record("last"),
            {**record("first"),"version":"2","sha256":"b"*64}])

    def test_symlink_not_read_or_written_and_permissions_preserved(self):
        m=self.open()
        self.path.chmod(0o640)
        m.add_package("vlc","stable","video")
        m.save()
        self.assertEqual(self.path.stat().st_mode & 0o777,0o640)
        self.path.rename(self.root/"elsewhere")
        self.path.symlink_to(self.root/"elsewhere")
        with self.assertRaises(pm.ModelError):
            pm.ProjectModel.open(self.root)


    def test_external_change_between_final_compare_and_publication_survives(self):
        from unittest.mock import patch
        import project_storage
        original=project_storage.exchange
        external=b'{"formatVersion":1,"external":"keep me"}'
        m=self.open()
        m.add_package("vlc","stable","video")
        called=[]
        def race(*args):
            if not called:
                called.append(True)
                self.path.write_bytes(external)
            return original(*args)
        with patch.object(project_storage,"exchange",race), self.assertRaises(pm.ConflictError):
            m.save()
        self.assertEqual(self.path.read_bytes(),external)
        self.assertEqual(m.document["packages"]["vlc"]["group"],"video")

    def test_safe_cas_rebase_retains_individual_undo(self):
        m=self.open()
        m.add_package("vlc","stable","films")
        m.add_package("mpv","stable","video")
        disk=m.baseline_document
        disk["extension"]={"opaque":42}
        self.path.write_text(json.dumps(disk))
        m.rebase()
        self.assertTrue(m.undo())
        self.assertIn("vlc", m.document["packages"])
        self.assertNotIn("mpv",m.document["packages"])
        self.assertEqual(m.document["extension"],disk["extension"])

    def test_dotted_unicode_and_unknown_precision_survive_save(self):
        raw='{"formatVersion":1,"x":1.123456789012345678901,"packages":{}}'.encode()
        m=self.open(raw=raw)
        m.add_package("jetbrains.idea-community","stable","Разработка")
        m.save()
        self.assertIn(b"1.123456789012345678901",self.path.read_bytes())
        self.assertEqual(m.document["packages"]["jetbrains.idea-community"]["group"],"Разработка")

    def test_checked_type_form_validates_recipe_and_compound_release(self):
        h="a"*64
        m=self.open()
        m.add_typed_package("renamed","archive",dict(source="stable",group="tools",
            attribute="jetbrains.idea-community",release=dict(version="1",url="https://example.test/a",hash=h,buildNumber="1")))
        self.assertEqual(m.document["packages"]["renamed"]["type"],"archive")
        with self.assertRaises(pm.ModelError):
            m.set_release_fields("packages","renamed",{"version":"2"})
        m.set_release_fields("packages","renamed",dict(version="2",url="https://example.test/b",hash="b"*64,buildNumber="2"))
        self.assertEqual(m.document["packages"]["renamed"]["release"]["hash"],"b"*64)
        with self.assertRaises(pm.ModelError):
            m.add_typed_package("file","binaryRecipe",dict(source="unstable",recipe="scratch.nix",builderSource="stable",
                release=dict(version="1",url="https://example.test/data",hash=h)))
        self.assertNotIn("file",m.document["packages"])

    def test_shell_pin_both_fields_and_local_recipe_policy(self):
        m=self.open({"shell":{"repo":"test/ok","ref":"main","rev":"a"*40,"narHash":"a"*64,"package":"x"}})
        with self.assertRaises(pm.ModelError):
            m.set_release_fields("shell",None,{"rev":"b"*40})
        m.set_release_fields("shell",None,{"rev":"b"*40,"narHash":"b"*64})
        self.assertTrue(any("совместимости" in x for x in m.plan().warnings))
        m=self.open({"local":{"a":{"recipe":"not-approved.nix"}},"packages":{}})
        self.assertTrue(any("recipe" in x for x in m.plan().errors))

    def test_no_unknown_root_to_incomplete_structured_conversion(self):
        m=self.open({"future": {"active":True}})
        with self.assertRaises(pm.ModelError): m.add_package("foo","stable","x")
        self.assertFalse(m.save())
        self.assertNotIn("packages",self.path.read_text())

    def test_display_malformed_types_without_exceptions(self):
        for rec in [{"type":[]},{"group":{}},{"builderSource":[]},{"source":{}},{"release":{"url":{}}},
                    {"role":False},{"archiveHash":False},{"type":"github","patches":{"1":["../x"]}}]:
            with self.subTest(rec=rec):
                m=self.open({"packages":{"a":rec}})
                self.assertTrue(m.plan().errors)
                self.assertFalse(m.save())

    def test_type_parity_and_canonical_manifest(self):
        project=Path(__file__).resolve().parents[1]
        import project_validation
        self.assertEqual(set(json.loads((project/"versions/package-types.json").read_text())),
                         project_validation.TYPES)
        # A fresh checkout of the migrated project must remain strictly valid without Nix.
        import shutil
        shutil.copyfile(project/"flake.lock",self.root/"flake.lock")
        canonical=(project/"versions/legacy-package-baseline.json").read_bytes()
        current=self.open(raw=canonical)
        self.assertEqual(current.plan().errors,())
        self.assertFalse(current.plan().changes)

    def test_legacy_flat_choices_migrate_with_complete_frozen_baseline(self):
        from unittest.mock import patch
        import project_model
        trusted=self.root/"trusted-package"
        (trusted/"resources").mkdir(parents=True)
        (trusted/"resources/legacy-package-baseline.json").write_text(json.dumps(
            {"formatVersion":1,"packages":{"existing":{"source":"stable","group":"x"}},"choices":{}}))
        (self.root/"versions").mkdir()
        (self.root/"versions/updates.json").write_bytes(b"{}")
        (trusted/"resources/legacy-package-inputs.json").write_text(json.dumps(
            {"versions/updates.json":hashlib.sha256(b"{}").hexdigest()}))
        with patch.object(project_model,"ROOT",trusted):
            m=self.open({"different":"unstable"})
            self.assertFalse(m.save())
            self.assertEqual(m.document["choices"],{"different":"unstable"})
            m.add_package("vlc","stable","video")
            self.assertTrue(m.save())
            self.assertEqual(set(m.document["packages"]),{"existing","vlc"})
            self.assertEqual(m.document["choices"],{"different":"unstable"})


    def test_legacy_customizations_never_silently_substituted(self):
        from unittest.mock import patch
        import project_model
        trusted=self.root/"trusted-package"
        (trusted/"resources").mkdir(parents=True)
        (trusted/"resources/legacy-package-baseline.json").write_text(json.dumps(
            {"formatVersion":1,"packages":{"existing":{"source":"stable","group":"x"}},"choices":{}}))
        (trusted/"resources/legacy-package-inputs.json").write_text(json.dumps(
            {"settings/custom.json":hashlib.sha256(b"old").hexdigest()}))
        aux=self.root/"settings/custom.json"
        aux.write_bytes(b"old")
        with patch.object(project_model,"ROOT",trusted):
            m=self.open({"different":"unstable"})
            m.add_package("vlc","stable","video")
            aux.write_bytes(b"new")
            with self.assertRaises(pm.ModelError): m.save()
            self.assertEqual(aux.read_bytes(),b"new")
            self.assertNotIn("packages",self.path.read_text())
            n=pm.ProjectModel.open(self.root)
            self.assertTrue(n.plan().errors)
            self.assertNotIn("existing",n.document.get("packages",{}))

    def test_full_typed_draft_and_unknown_nested_metadata(self):
        m=self.open()
        attrs={"source":"stable","group":"video","release":{"version":"1","url":"https://example.test/a","hash":"f"*64}}
        m.add_typed_package("renamed","appimage",attrs)
        n=pm.ProjectModel.open(self.root)
        n.restore_draft(m.dump_draft())
        self.assertEqual(m.plan().content,n.plan().content)
        rec=m.document["packages"]["renamed"]
        rec["release"]["futureFlag"]=42
        n=self.open({"packages":{"renamed":rec}})
        # Switching to a type that does not read release must not discard the extension.
        n.change_package_type("renamed","nixpkgs",{"source":"stable"})
        self.assertEqual(n.document["packages"]["renamed"]["release"]["futureFlag"],42)

    def test_roles_and_choices_match_resolver_protection(self):
        for rec in [{"source":"stable"},{"source":"stable","group":"desktop","role":"compositor"}]:
            m=self.open({"packages":{"provided":rec}})
            with self.assertRaises(pm.ModelError): m.set_choice("provided","unstable")
        m=self.open({"packages":{"x":{"role":"printer"},"y":{"role":"printer"}}})
        self.assertTrue(m.plan().errors)
        m=self.open({"shell":{"package":"x"},"packages":{}})
        self.assertTrue(any("compositor" in e for e in m.plan().errors))


    def test_ancestor_symlink_and_incomplete_special_are_not_savable(self):
        m=self.open({"packages":{},"appImages":[{"name":"a","version":"1"}]})
        self.assertTrue(any("sha256" in e for e in m.plan().errors))
        alias=Path(self.temp.name)/"linked"
        alias.symlink_to(self.root.parent,target_is_directory=True)
        with self.assertRaises(pm.ModelError):
            pm.ProjectModel.open(alias/self.root.name)

    def test_source_reference_validation_and_preserve_unmanaged_fields(self):
        docs=({"packages":{"a":{"type":"binaryRecipe","source":"stable","builderSource":"stable",
                         "recipe":"pkgs/by-name/ch/chatgpt/package.nix",
                         "release":{"url":"https://example.test/a","version":"1","hash":"a"*64}}}},
              {"packages":{"tool":{"role":"two words"}}},
              {"packages":{"a":{"type":"github","release":{"version":"1","hash":"a"*64},"repo":"a/b",
              "patches":{"1":["patches/unreviewed.patch"]}}}})
        for doc in docs:
            with self.subTest(doc=doc):
                self.assertTrue(self.open(doc).plan().errors)


    def test_frozen_release_address_matches_recipe_storage_even_for_noop(self):
        from ui.queued import Bundles
        records={"nested":{"type":"github","repo":"o/r","release":{"version":"1","hash":"a"*64}},
                 "top":{"type":"fetchzip","expectedVersion":"1","archiveHash":"a"*64,
                        "release":{"future":"untouched"}}}
        model=self.open({"packages":records}); original=self.path.read_bytes()
        for key,req_suffix,valid in (("nested",("release",),True),("top",(),True),
                                     ("nested",(),False),("top",("release",),False)):
            with self.subTest(key=key,suffix=req_suffix):
                old=records[key]["release"] if req_suffix else records[key]
                proposal={"path":["packages",key,*req_suffix],"baseline_sha256":model.plan().baseline_sha256,
                          "before":old,"after":old}
                if valid:
                    Bundles().apply_manifest(model,proposal)
                else:
                    with self.assertRaisesRegex(ValueError,"путь|path"):
                        Bundles().apply_manifest(model,proposal)
                self.assertFalse(model.plan().changes)
                self.assertEqual(self.path.read_bytes(),original)

    def test_release_updates_matching_expected_pin_in_same_undoable_change(self):
        old={"source":"stable","group":"x","type":"appimage","expectedVersion":"1",
             "release":{"version":"1","url":"https://example.test/1","hash":"a"*64}}
        new={"version":"2","url":"https://example.test/2","hash":"b"*64}
        m=self.open({"packages":{"player":old}})
        m.set_release_fields("packages","player",new)
        self.assertEqual(m.document["packages"]["player"]["expectedVersion"],"2")
        m.undo()
        self.assertEqual(m.document["packages"]["player"],old)
        old["expectedVersion"]="different"
        m=self.open({"packages":{"player":old}})
        with self.assertRaises(pm.ModelError): m.set_release_fields("packages","player",new)

    def test_unreadable_exchange_result_restores_previous_namespace(self):
        # A filesystem may stop reporting metadata after an exchange. Restore
        # the previous namespace rather than guessing that publication succeeded.
        from unittest.mock import patch
        import project_storage
        original=project_storage.read_at
        m=self.open()
        baseline=self.path.read_bytes()
        m.add_package("vlc","stable","video")
        called=[]
        def unavailable(fd,name=project_storage.FILE):
            if name!=project_storage.FILE and not called:
                called.append(True)
                raise OSError("metadata temporarily unavailable")
            return original(fd,name)
        with patch.object(project_storage,"read_at",unavailable), self.assertRaises(pm.ModelError):
            m.save()
        self.assertEqual(self.path.read_bytes(),baseline)
        self.assertTrue(m.plan().changes)

    def test_project_root_lock_excludes_independent_gui_save_and_restore(self):
        import subprocess
        import time
        from project_storage import locked_directory,read_at
        m=self.open()
        m.add_package("vlc","stable","video")
        old=self.path.read_bytes()
        # Simulates another instance holding the same root lock as Transaction.
        code=("import sys,os,fcntl; d=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY); "
              "fcntl.flock(d,fcntl.LOCK_EX); print('ready',flush=True);sys.stdin.read()")
        proc=subprocess.Popen([sys.executable,"-c",code,str(self.root)],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        try:
            self.assertEqual(proc.stdout.readline().strip(),"ready")
            start=time.monotonic()
            with self.assertRaises(pm.ModelError):m.save()
            with self.assertRaises(pm.ModelError):
                with locked_directory(self.root) as fd:read_at(fd)
            self.assertLess(time.monotonic()-start,1)
            self.assertEqual(self.path.read_bytes(),old)
        finally:
            proc.stdin.close();proc.wait(timeout=2);proc.stdout.close()
        self.assertTrue(m.save())
        self.assertIn(b"vlc",self.path.read_bytes())


    def test_reserved_names_are_valid_flat_choices_only_if_channel_strings(self):
        from unittest.mock import patch
        import project_model
        import project_validation
        trusted=self.root/"trusted-package"
        (trusted/"resources").mkdir(parents=True)
        (trusted/"resources/legacy-package-baseline.json").write_text(json.dumps(
            {"formatVersion":1,"packages":{"existing":{"source":"stable","group":"x"}},"choices":{}}))
        (self.root/"versions").mkdir()
        (self.root/"versions/updates.json").write_bytes(b"{}")
        (trusted/"resources/legacy-package-inputs.json").write_text(json.dumps(
            {"versions/updates.json":hashlib.sha256(b"{}").hexdigest()}))
        raw=b'{ "editor":"stable", "packages":"unstable", "choices":"stable" }'
        with patch.object(project_model,"ROOT",trusted):
            m=self.open(raw=raw)
            self.assertTrue(project_validation.legacy(json.loads(raw)))
            self.assertEqual(m.effective("editor")["source"],"stable")
            self.assertEqual(m.effective("packages")["source"],"unstable")
            self.assertEqual(m.plan().content,raw)
            self.assertFalse(m.save())
            m.promote_choice("editor","development")
            self.assertTrue(m.save())
            self.assertEqual(m.document["packages"]["editor"]["group"],"development")
            self.assertEqual(m.document["choices"],{"packages":"unstable","choices":"stable"})
            for doc in ({"packages":"invalid-source"},{"packages":[]},{"formatVersion":"stable"},
                        {"packages":"stable","choices":{"editor":"stable"}}):
                n=self.open(doc)
                self.assertFalse(project_validation.legacy(doc))
                self.assertTrue(n.plan().errors)
                self.assertFalse(n.save())


    def test_partial_structured_nix_projects_require_complete_explicit_migration(self):
        # Nix expands an omitted packages section into the legacy graph.
        # Treating such a document as an empty package list and saving an
        # addition would instead discard the graph.
        (self.root/"flake.nix").write_text("{}")
        for raw in (b'{"choices":{"vlc":"stable"},"future":{"x":1}}',
                    b'{"formatVersion":1,"future":1}',
                    b'{"future":{"opaque":1}}'):
            m=self.open(raw=raw)
            self.assertTrue(m.plan().errors)
            self.assertEqual(m.plan().content,raw)
            self.assertFalse(m.save())
            with self.assertRaises(pm.ModelError):m.add_package("mpv","stable","video")
            self.assertEqual(self.path.read_bytes(),raw)
        m=self.open({"formatVersion":1,"packages":{}})
        m.add_package("vlc","stable","video")
        external=b'{"choices":{"mpv":"unstable"},"unknown":7}'
        self.path.write_bytes(external)
        with self.assertRaises(pm.ModelError):m.save()
        self.assertEqual(self.path.read_bytes(),external)

    def test_installed_config_is_readonly_by_project_path_and_identity(self):
        from unittest.mock import patch
        import project_storage
        m=self.open()
        old=self.path.read_bytes()
        m.add_package("vlc","stable","video")
        alias=self.root.parent/"installed-alias"
        alias.symlink_to(self.root,target_is_directory=True)
        for installed in (self.root,alias):
            with self.subTest(installed=installed),patch.object(project_storage,"_INSTALLED",installed,create=True):
                # Reading/preview remains available. Both normal save and
                # recovery share the same explicit write boundary.
                self.assertEqual(pm.ProjectModel.open(self.root).plan().content,old)
                with self.assertRaises(pm.ModelError):m.save()
                with self.assertRaises(pm.ModelError):
                    with project_storage.locked_directory(self.root): pass
                self.assertEqual(self.path.read_bytes(),old)
        with patch.object(project_storage,"_INSTALLED",self.root/"nonexistent",create=True):
            self.assertTrue(m.save())

    def test_installed_settings_inode_alias_never_writes(self):
        from unittest.mock import patch
        import project_storage
        m=self.open()
        old=self.path.read_bytes()
        m.add_package("mpv","stable","video")
        installed=self.root.parent/"installed"
        installed.mkdir()
        (installed/"settings").symlink_to(self.root/"settings",target_is_directory=True)
        with patch.object(project_storage,"_INSTALLED",installed,create=True):
            with self.assertRaises(pm.ModelError):m.save()
        self.assertEqual(self.path.read_bytes(),old)

if __name__ == "__main__": unittest.main()
