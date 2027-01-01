import json
from pathlib import Path
import tempfile
import unittest
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "modules/compatibility"))
from windows.catalog import Catalog
from windows.registry import scan, local_target
from windows.formats import inspect_file, arguments
from windows.shortcuts import publish


class WindowsTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.home / "данные с пробелами"
        self.catalog = Catalog(self.data)
        self.addCleanup(self.catalog.close)
        self.exe = self.home / "пример.exe"
        self.exe.write_bytes(b"MZ synthetic, never execute")

    def test_move_installer_and_launch_installed_binary_share_one_prefix(self):
        first = self.catalog.identity(self.exe)
        other = self.home / "перенесён.exe"
        self.exe.rename(other)
        self.assertEqual(self.catalog.identity(other), first)
        installed = self.catalog.prefix(first) / "drive_c/Program Files/Пример/App.exe"
        installed.parent.mkdir(parents=True)
        installed.write_bytes(b"MZ fixture")
        second = self.catalog.identity(installed)
        self.assertNotEqual(second, first)
        self.assertEqual(self.catalog.prefix(second), self.catalog.prefix(first))
        other.unlink()
        self.assertEqual(self.catalog.target(second), installed)

    def test_legacy_prefix_registered_but_not_renamed(self):
        from hashlib import sha256
        legacy = self.data / "mosaic-shell/windows-proton" / sha256(os.fsencode(self.exe)).hexdigest()
        legacy.mkdir(parents=True, mode=0o700)
        self.assertEqual(self.catalog.prefix(self.catalog.identity(self.exe)), legacy)
        self.assertTrue(legacy.is_dir())

    def test_private_modes_and_symlink_database_rejected(self):
        self.assertEqual(self.catalog.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.catalog.root / "applications.db").stat().st_mode & 0o777, 0o600)
        self.catalog.close()
        (self.catalog.root / "applications.db").rename(self.catalog.root / "good")
        (self.catalog.root / "applications.db").symlink_to(self.catalog.root / "good")
        with self.assertRaises((ValueError, OSError)):
            Catalog(self.data)

    def test_registry_restricts_targets_and_desktop_exec_is_uuid_only(self):
        ident = self.catalog.identity(self.exe)
        prefix = self.catalog.prefix(ident)
        app = prefix / "drive_c/Program Files/A/real.exe"
        app.parent.mkdir(parents=True)
        app.touch()
        (prefix / "system.reg").write_text(
            '[Software\\\\Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall\\\\A] 1\n'
            '"DisplayName"="Example"\n"DisplayVersion"="1.2"\n'
            '"DisplayIcon"="C:\\\\Program Files\\\\A\\\\real.exe,0"\n'
            '"UninstallString"="C:\\\\outside.exe /run"\n')
        rows = scan(prefix)
        self.assertEqual([r["DisplayName"] for r in rows], ["Example"])
        installed = self.catalog.register(prefix, rows[0], app)
        desktop = publish(self.catalog, installed)
        self.assertIn(f"Exec=mosaic-umu-run --launch-id {installed}\n", desktop.read_text())
        self.assertNotIn(str(app), desktop.read_text())
        (app.parent / "escape").symlink_to(self.home)
        for value in (r'Z:\file.exe', r'C:\..\file.exe', r'C:\Program Files\A\escape\пример.exe'):
            self.assertIsNone(local_target(prefix, value))

    def test_format_fail_closed_and_literal_arguments(self):
        self.assertRaises(ValueError, inspect_file, self.exe)
        cmd = self.home / "Архив с пробелами.cmd"
        cmd.write_text("@echo hello")
        self.assertEqual(inspect_file(cmd)["kind"], "script")
        self.assertRaises(ValueError, arguments, cmd, False)
        self.assertRaises(ValueError, arguments, self.home / "a.msi", False)

    def test_same_content_two_files_are_distinct(self):
        other = self.home / "Other.exe"
        other.write_bytes(self.exe.read_bytes())
        self.assertNotEqual(self.catalog.identity(other), self.catalog.identity(self.exe))

    def test_cancelled_and_failed_do_not_register_installed(self):
        a = self.catalog.identity(self.exe)
        self.catalog.status(a, "cancelled")
        self.assertEqual(self.catalog.row(a)["status"], "cancelled")
        self.catalog.status(a, "failed")
        self.assertFalse(any(row["status"] == "installed" for row in self.catalog.rows()))

