"""Transactional checks on private fixtures. Never invoke the system installer or Polkit."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/mosaic-updater"))
try:
    import project_transaction as txm
except ModuleNotFoundError:
    txm = None

def digest(data):
    return hashlib.sha256(data).hexdigest()

class Transactions(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(txm, "unprivileged detached transaction module must exist")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "проект с пробелами"
        self.root.mkdir()
        self.base = b'{"formatVersion":1,"packages":{}}\n'
        self.candidate = b'{"packages":{},"choices":{"hello":"stable"}}\n'
        self.manifest = self.root / "settings/package-sources.json"
        self.manifest.parent.mkdir()
        self.manifest.write_bytes(self.base)
        (self.root / "flake.nix").write_text("{}")
        (self.root / "flake.lock").write_text('{"version":7,"nodes":{}}')
        self.profile = "hosts/nixos/hardware-configuration.nix"
        (self.root / self.profile).parent.mkdir(parents=True)
        (self.root / self.profile).write_text("{}")
        self.installed = base / "installed"
        self.installed.mkdir()
        self.drv = "/nix/store/" + "a"*32 + "-nixos-system-test.drv"
        self.result = "/nix/store/" + "b"*32 + "-nixos-system-test"
        self.bin = base / "tools"
        self.bin.mkdir()
        self.log = base / "events"
        self.executor = self.bin/"nix"
        self.fake_nix()
        self.enter(mock.patch.dict(os.environ, {"PATH":str(self.bin)+":"+os.environ["PATH"],"XDG_STATE_HOME":str(base / "state")}))
        self.enter(mock.patch.object(txm, "_INSTALLED", self.installed))

    def enter(self, ctx):
        v=ctx.__enter__()
        self.addCleanup(ctx.__exit__, None,None,None)
        return v

    def fake_nix(self):
        self.executor.write_text("#!"+sys.executable+"\n"+f"""import json,os,sys,pathlib,time
args=sys.argv[1:]
with open({str(self.log)!r},'a') as f: print(json.dumps(args),file=f)
if {str(self.bin / 'slow')!r} and pathlib.Path({str(self.bin / 'slow')!r}).exists(): time.sleep(20)
if 'build' in args:
    link=pathlib.Path(args[args.index('--out-link')+1]); link.symlink_to({self.result!r}); print({self.result!r})
elif any('mosaicUpdaterCatalog' in arg for arg in args): print('{{"hello":{{}}}}')
elif any('.drvPath' in arg for arg in args): print({self.drv!r})
elif any('.outPath' in arg for arg in args): print({self.result!r})
else: sys.exit(7)
""")
        self.executor.chmod(0o700)

    def prepare(self, **kw):
        t = txm.Transaction.prepare(self.root, self.candidate, digest(self.base), **kw)
        self.addCleanup(t.close)
        return t

    def test_validate_build_only_detached_copy_and_fixed_nix_operands(self):
        (self.root/".git").mkdir()
        (self.root/".git"/"unused").write_text("private git state")
        t=self.prepare()
        self.assertEqual(t.preview["project_changes"], ("settings/package-sources.json",))
        self.assertFalse(t.preview["profile_verified"])
        self.assertEqual(t.check()["derivation"],self.drv)
        self.assertEqual(t.build()["result"],self.result)
        self.assertEqual(self.manifest.read_bytes(),self.base)
        cmds=[json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertTrue(all("--no-update-lock-file" in args for args in cmds))
        self.assertTrue(all(args[args.index("pure-eval")-1:args.index("pure-eval")+2]==["--option","pure-eval","true"] for args in cmds))
        self.assertEqual(sum("build" in args for args in cmds),1)
        self.assertFalse(any("install.sh" in arg for args in cmds for arg in args))
        self.assertFalse(any("switch" in args for args in cmds))
        self.assertEqual(t.build()["result"],self.result)
        self.assertEqual(len(cmds),len(self.log.read_text().splitlines()))
        with self.assertRaises(txm.TransactionError): t.apply()
        self.assertTrue(any(x["stage"]=="built" for x in txm.history(self.root)))

    def test_concurrent_transaction_busy_and_cleanup_releases_lock(self):
        t=self.prepare()
        with self.assertRaises(txm.TransactionError): self.prepare()
        t.close()
        self.assertEqual(self.prepare().preview["project_changes"],("settings/package-sources.json",))

    def test_every_project_file_revalidated(self):
        t=self.prepare()
        (self.root / "new-untracked.nix").write_text("{}")
        with self.assertRaises(txm.TransactionError): t.check()
        self.assertFalse(self.log.exists())

    def test_symlink_and_metadata_mode_changes_not_followed(self):
        sibling=self.root / "settings/easyeffects.nix"
        sibling.symlink_to(self.manifest)
        with self.assertRaises(txm.TransactionError): self.prepare()
        sibling.unlink(); sibling.write_text("{}")
        t=self.prepare(); sibling.chmod(0o755)
        with self.assertRaises(txm.TransactionError): t.check()

    def test_wrong_hash_and_duplicate_json_leave_project_intact(self):
        for blob, sha in [(self.candidate,'0'*64),(b'{"x":1,"x":2}',digest(self.base))]:
            with self.subTest(blob=blob), self.assertRaises(txm.TransactionError):
                txm.Transaction.prepare(self.root,blob,sha)
        self.assertEqual(self.manifest.read_bytes(),self.base)

    def test_profile_changes_invalidate_candidate_and_replacement_not_written_back(self):
        import shutil
        shutil.copytree(self.root,self.installed,dirs_exist_ok=True)
        imported=self.installed / self.profile
        imported.write_text("{ /* actual fixture machine */ }")
        self.enter(mock.patch.object(txm, "_protected_profile", return_value=True))
        t=self.prepare()
        self.assertTrue(t.preview["profile_verified"])
        self.assertIn(self.profile,t.preview["project_changes"])
        self.assertEqual(t.preview["installed_changes"],("settings/package-sources.json",))
        self.assertEqual((self.root/self.profile).read_text(),"{}")
        imported.write_text("{ /* changed during review */ }")
        with self.assertRaises(txm.TransactionError): t.check()

    def test_unprotected_installed_fixture_never_counts_as_verified_profile(self):
        import shutil
        shutil.copytree(self.root,self.installed,dirs_exist_ok=True)
        self.assertFalse(self.prepare().preview["profile_verified"])

    def test_declarative_updates_only_in_snapshot(self):
        old=json.loads((self.root / "flake.lock").read_text())
        new={"version":7,"nodes":{"root":{"inputs":{}}},"root":"root"}
        proposal=dict(file="flake.lock",path=[],before=old,after=new,baseline_sha256=digest((self.root/"flake.lock").read_bytes()))
        t=self.prepare(proposals=[proposal])
        self.assertIn("flake.lock",t.preview["project_changes"])
        self.assertEqual(json.loads((self.root/"flake.lock").read_text()),old)
        t.close()
        for different in [dict(file="../flake.lock"),dict(before={}),dict(baseline_sha256='0'*64),dict(file="install.sh")]:
            with self.subTest(different=different), self.assertRaises(txm.TransactionError):
                self.prepare(proposals=[proposal|different])

    def test_already_cancelled_never_starts_nix_and_draft_survives(self):
        evt=threading.Event(); evt.set()
        t=self.prepare()
        with self.assertRaises(txm.TransactionError): t.check(evt)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.manifest.read_bytes(),self.base)

    def test_cancel_stops_waiting_for_real_child(self):
        import time
        (self.bin/"slow").touch()
        evt=threading.Event(); threading.Timer(.35,evt.set).start()
        t=self.prepare(); started=time.monotonic()
        with self.assertRaises(txm.TransactionError): t.check(evt)
        self.assertLess(time.monotonic()-started,4)
        self.assertTrue(self.log.exists())
        self.assertEqual(self.manifest.read_bytes(),self.base)

    def test_no_raw_process_diagnostics_in_history(self):
        self.executor.write_text("#!"+sys.executable+"\nimport sys\nprint('https://user:token@private.local/secret', file=sys.stderr)\nsys.exit(1)\n")
        t=self.prepare()
        with self.assertRaises(txm.TransactionError) as ex: t.check()
        self.assertNotIn("private.local",str(ex.exception))
        serialized=json.dumps(txm.history(self.root))
        self.assertNotIn("private.local",serialized)
        self.assertNotIn(str(self.root),serialized)
        self.assertTrue(all(set(r)=={"time","stage","plan_id"} for r in txm.history(self.root)))

    def test_unclassified_file_refused_before_any_export_to_nix(self):
        for name in (".env", "private-credentials.txt", "settings/recipe.nix", "settings/easyeffects-local.nix"):
            with self.subTest(name=name):
                private=self.root/name
                private.write_text("NOT FOR STORE")
                with self.assertRaises(txm.TransactionError): self.prepare()
                private.unlink()
        self.assertFalse(self.log.exists())

    def test_audit_only_paths_do_not_enter_store_candidate(self):
        p=self.root/"README.ru.md"
        p.write_text("personal draft not used in derivation")
        t=self.prepare()
        self.assertFalse((t._tree/p.name).exists())
        self.assertNotIn(p.name,t.preview["project_changes"])
        p.write_text("other revision")
        with self.assertRaises(txm.TransactionError): t.check()

    def test_never_write_application_state_inside_project(self):
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME":str(self.root/"state")}):
            with self.assertRaises(txm.TransactionError): self.prepare()
        self.assertFalse((self.root/"state").exists())

    def test_final_manifest_schema_checked_before_spawning_nix(self):
        for new in (b'{"packages":[]}', b'{"packages":{"abc":{"source":"no-such-input"}}}'):
            with self.subTest(blob=new),self.assertRaises(txm.TransactionError):
                with txm.Transaction.prepare(self.root,new,digest(self.base)) as t: t.check()
        self.assertFalse(self.log.exists())

    def test_invalid_prior_manifest_not_replaced_in_check(self):
        invalid=b'{"a":1,"a":2}'
        self.manifest.write_bytes(invalid)
        with self.assertRaises(txm.TransactionError):
            txm.Transaction.prepare(self.root,self.candidate,digest(invalid))
        self.assertEqual(self.manifest.read_bytes(),invalid)

    def test_hardlinked_nix_input_refused_before_export(self):
        actual=self.root.parent/"not-a-project-input"
        actual.write_text("private")
        linked=self.root/"settings/easyeffects.nix"
        os.link(actual,linked)
        with self.assertRaises(txm.TransactionError): self.prepare()
        self.assertFalse(self.log.exists())

    def test_local_flake_lock_input_cannot_escape_source_filter(self):
        lock=self.root/"flake.lock"
        secret={"type":"path","path":"../private"}
        lock.write_text(json.dumps({"nodes":{"root":{"inputs":{"local":"secret"}},
                                              "secret":{"locked":secret,"original":secret}},
                                    "root":"root","version":7}))
        with self.assertRaises(txm.TransactionError): self.prepare()
        with self.assertRaises(txm.TransactionError):
            with txm.source_snapshot(self.root): pass
        self.assertFalse(self.log.exists())

    def test_known_error_is_specific_without_raw_secrets(self):
        self.executor.write_text("#!"+sys.executable+"\nimport sys\nprint('hash mismatch in https://token@private.local/secret', file=sys.stderr)\nsys.exit(1)\n")
        with self.assertRaisesRegex(txm.TransactionError,"хеш") as caught: self.prepare().check()
        self.assertNotIn("private.local",str(caught.exception))

    def test_direct_transaction_migration_rejects_customized_legacy_inputs(self):
        # The frozen baseline is from the installed tool. A customized old
        # versions file must not be silently mapped to that unrelated baseline.
        import project_model
        (self.root/"versions").mkdir()
        version=self.root/"versions/packages.nix"
        version.write_text("{ /* actually customized */ }")
        (self.root/"versions/read-manifest.nix").write_text("{}")
        legacy_raw=b'{"hello":"stable"}'
        self.manifest.write_bytes(legacy_raw)
        def resource(name):
            if name=="legacy-package-inputs.json":
                return {"versions/packages.nix":digest(b"{}")}
            if name=="legacy-package-baseline.json":
                return {"formatVersion":1,"packages":{"known":{"source":"stable"}}}
            raise AssertionError(name)
        with mock.patch.object(project_model,"_resource",side_effect=resource):
            with self.assertRaisesRegex(txm.TransactionError,"перенос"):
                with txm.Transaction.prepare(self.root,self.candidate,digest(legacy_raw)): pass
            self.assertFalse(self.log.exists())
            # Verified old input, with explicit modern loader, permits a
            # bona fide migration. It still never changes the source file.
            version.write_text("{}")
            modern=b'{"formatVersion":1,"packages":{"known":{"source":"stable"}},"choices":{"hello":"stable"}}'
            with txm.Transaction.prepare(self.root,modern,digest(legacy_raw)) as t:
                self.assertIn("settings/package-sources.json",t.preview["project_changes"])
            self.assertEqual(self.manifest.read_bytes(),legacy_raw)

    def test_transaction_does_not_downgrade_canonical_manifest_to_legacy(self):
        with self.assertRaises(txm.TransactionError):
            txm.Transaction.prepare(self.root,b'{"hello":"stable"}',digest(self.base))
        self.assertEqual(self.manifest.read_bytes(),self.base)

    def test_tx_and_model_share_project_lock(self):
        from project_model import ProjectModel
        from project_storage import ModelError,locked_directory
        model=ProjectModel.open(self.root)
        model.add_package("hello","stable","test")
        staged=self.prepare()
        with self.assertRaises(ModelError):
            model.save()
        self.assertEqual(self.manifest.read_bytes(),self.base)
        staged.close()
        with locked_directory(self.root):
            with self.assertRaises(txm.TransactionError): self.prepare()
        self.assertTrue(model.save())

    def test_incomplete_structured_project_or_candidate_is_never_materialized(self):
        partial=b'{"formatVersion":1,"choices":{"hello":"stable"}}\n'
        for old,new in ((partial,self.candidate),(self.base,partial)):
            with self.subTest(old=old,new=new):
                self.manifest.write_bytes(old)
                with self.assertRaisesRegex(txm.TransactionError,"packages"):
                    with txm.Transaction.prepare(self.root,new,digest(old)): pass
                self.assertEqual(self.manifest.read_bytes(),old)
                self.assertFalse(self.log.exists())

    def test_refuse_privileged_client_or_any_apply(self):
        with mock.patch.object(os,"geteuid",return_value=0),self.assertRaises(txm.TransactionError): self.prepare()
        t=self.prepare()
        for op in ("apply","rollback_generation"):
            with self.assertRaises(txm.TransactionError): getattr(t,op)()
        self.assertFalse(self.log.exists())
