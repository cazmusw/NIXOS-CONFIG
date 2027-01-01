"""Offline recovery protocol tests. Tokens are local fixture grants, never Polkit."""
import json
import unittest
try:
    from receipt_fixture import ReceiptLab, Gate, Fault
except ModuleNotFoundError:
    ReceiptLab=None

class Recovery(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(ReceiptLab,"disposable receipt harness must exist")
        self.lab=ReceiptLab()
        self.addCleanup(self.lab.close)
        self.receipt=self.lab.review({"packages":{"x":{"source":"stable"}}})
    def test_denial_changes_nothing(self):
        with self.assertRaises(Gate): self.lab.run(self.receipt,"apply",self.lab.fixture_grant("restore-files"))
        self.assertEqual(self.lab.status(),("original","G1"))
    def test_no_client_passes_paths_or_mutable_project(self):
        with self.assertRaises(Gate): self.lab.run("../../bin/anything","apply",self.lab.fixture_grant("apply"))
        self.lab.external_edit("modules.nix","unexpected")
        with self.assertRaises(Gate): self.lab.run(self.receipt,"apply",self.lab.fixture_grant("apply"))
        self.assertEqual(self.lab.status(),("original","G1"))
    def test_failure_after_file_publication_and_independent_recovery(self):
        with self.assertRaises(Fault): self.lab.run(self.receipt,"apply",self.lab.fixture_grant("apply"),stop_after="published")
        self.assertEqual(self.lab.status(),("proposed","G1"))
        self.lab.run(self.receipt,"restore-files",self.lab.fixture_grant("restore-files"))
        self.assertEqual(self.lab.status(),("original","G1"))
        self.assertEqual(self.lab.stages(),("prepared","published","files-restored"))
    def test_generation_marker_and_file_recovery_do_not_imply_each_other(self):
        self.lab.run(self.receipt,"apply",self.lab.fixture_grant("apply"))
        self.assertEqual(self.lab.status(),("proposed","G2"))
        self.lab.run(self.receipt,"restore-generation",self.lab.fixture_grant("restore-generation"))
        self.assertEqual(self.lab.status(),("proposed","G1"))
        self.lab.run(self.receipt,"restore-files",self.lab.fixture_grant("restore-files"))
        self.assertEqual(self.lab.status(),("original","G1"))
    def test_refuse_external_edit_during_restore_and_simultaneous_apply(self):
        with self.lab.hold_lock():
            with self.assertRaises(Gate): self.lab.run(self.receipt,"apply",self.lab.fixture_grant("apply"))
        self.lab.run(self.receipt,"apply",self.lab.fixture_grant("apply"))
        self.lab.external_edit("manifest.json","unrelated-edit")
        with self.assertRaises(Gate): self.lab.run(self.receipt,"restore-files",self.lab.fixture_grant("restore-files"))
        self.assertEqual(self.lab.status(),("external","G2"))
