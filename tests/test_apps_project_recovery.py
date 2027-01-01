"""GUI project recovery is independent of generation switching and system history."""
from pathlib import Path
import tempfile
import unittest
import sys
import os
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools/mosaic-updater"))

class ProjectHistory(unittest.TestCase):
    def setUp(self):
        from ui.revisions import Revisions
        from project_model import ProjectModel
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name);self.root=base/"проект";(self.root/"settings").mkdir(parents=True)
        self.file=self.root/"settings/package-sources.json"
        self.original=b'{ "formatVersion":2, "applications":{}, "extension":0.1234567890123456789 }\n'
        self.file.write_bytes(self.original)
        self.old=ProjectModel.open(self.root,channels=("stable",))
        self.revisions=Revisions(self.root,base/"state")
        self.channels=("stable",)
    def save(self):
        self.old.add_package("vlc","stable","video")
        saved,message=self.revisions.save(self.old)
        self.assertTrue(saved);self.assertEqual(message,"")
    def test_explicit_preview_and_atomic_user_file_only_restore(self):
        self.assertIsNone(self.revisions.inspect(self.channels))
        self.assertFalse(self.revisions.store.base.exists())
        self.save(); published=self.file.read_bytes()
        review=self.revisions.inspect(self.channels)
        self.assertEqual(self.file.read_bytes(),published)
        self.assertIn("vlc",review.diff);self.assertNotEqual(review.before_sha,review.after_sha)
        self.assertEqual(self.revisions.store.path.stat().st_mode&0o777,0o600)
        self.revisions.restore(review,self.channels)
        self.assertEqual(self.file.read_bytes(),self.original)
        self.assertIsNone(self.revisions.inspect(self.channels))
    def test_hash_refuses_even_a_non_overlapping_edit_after_preview(self):
        self.save();review=self.revisions.inspect(self.channels)
        changed=self.file.read_bytes()+b"\n";self.file.write_bytes(changed)
        with self.assertRaises((ValueError,OSError)):self.revisions.restore(review,self.channels)
        self.assertEqual(self.file.read_bytes(),changed)
    def test_refuse_source_symlink_and_tampered_backup(self):
        self.save();review=self.revisions.inspect(self.channels)
        backup=self.revisions.store.path;backup.write_text('{"v":99}')
        with self.assertRaises((ValueError,OSError)):self.revisions.restore(review,self.channels)
        real=self.file.with_suffix(".original");self.file.rename(real);self.file.symlink_to(real)
        with self.assertRaises((ValueError,OSError)):self.revisions.restore(review,self.channels)
        self.assertNotEqual(real.read_bytes(),self.original)
    def test_refuse_crash_or_failure_of_state_after_successful_save_without_claiming_recovery(self):
        self.old.add_package("vlc","stable","video")
        with patch.object(self.revisions.store,"write",side_effect=OSError("quota")):
            saved,warning=self.revisions.save(self.old)
        self.assertTrue(saved);self.assertIn("quota",warning);self.assertIn(b"vlc",self.file.read_bytes())


    def test_self_consistent_but_unsafe_backup_cannot_restore_an_unknown_field(self):
        from project_storage import as_bytes,decode,digest
        self.save()
        stored=decode(self.revisions.store.read())
        original=decode(self.original);original["extension"]={"command":"external"}
        altered=as_bytes(original);stored.update(before=altered.decode(),before_sha=digest(altered))
        self.revisions.store.write(as_bytes(stored))
        with self.assertRaises((ValueError,OSError)):
            self.revisions.inspect(self.channels)
        self.assertIn(b"vlc",self.file.read_bytes())

    def test_no_follow_replaced_source_without_other_backup_failure(self):
        self.save();review=self.revisions.inspect(self.channels)
        original=self.file.with_suffix(".original");self.file.rename(original);self.file.symlink_to(original)
        with self.assertRaises((ValueError,OSError)):self.revisions.restore(review,self.channels)
        self.assertIn(b"vlc",original.read_bytes())

    def test_slow_save_cannot_overwrite_a_newer_successful_saves_backup(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from project_model import ProjectModel
        from ui.revisions import Revisions
        a=self.revisions
        b=Revisions(self.root,Path(self.temp.name)/"state")
        entered,release=Event(),Event()
        slow=a.store.write
        def delayed(data):
            entered.set()
            if not release.wait(5):raise AssertionError("test timed out")
            slow(data)
        self.old.add_package("first","stable","video")
        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(a.store,"write",side_effect=delayed):
            first=pool.submit(a.save,self.old);self.assertTrue(entered.wait(5))
            m=ProjectModel.open(self.root,channels=self.channels)
            first_bytes=self.file.read_bytes()
            m.add_package("second","stable","video")
            second=pool.submit(b.save,m)
            try:
                from concurrent.futures import TimeoutError
                with self.assertRaises(TimeoutError):second.result(timeout=.1)
            finally:release.set()
            self.assertTrue(first.result()[0]);self.assertTrue(second.result()[0])
        review=b.inspect(self.channels);self.assertEqual(review.before,first_bytes)
        with patch.object(b.store,"clear",side_effect=AssertionError("never delete a newer receipt out of lock")):
            b.restore(review,self.channels)
        self.assertIsNone(b.inspect(self.channels))
