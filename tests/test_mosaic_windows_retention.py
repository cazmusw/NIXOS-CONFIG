from pathlib import Path
import tempfile
import unittest
import sys
import os
import struct
import fcntl
import json
from test_mosaic_windows_lifecycle import pe
from windows.catalog import Catalog
from windows.retention import leftovers,exclusive
from windows.backup import retire
from windows.discovery import link_target,shortcut_apps
from windows.formats import LNK
from windows.migration import rescan

class Integrity(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.c=Catalog(self.home/"state")
        self.addCleanup(self.c.close)
        exe=self.home/"Source.exe";pe(exe)
        self.source=self.c.identity(exe)
        self.p=self.c.prefix(self.source)
        self.exe=self.p/"drive_c/Program Files/Пример/App.exe"
        pe(self.exe)
        self.app=self.c.register(self.p,{"DisplayName":"Пример"},self.exe)
        self.c.status(self.source,"installer-finished")

    def test_cleanup_preview_preserves_documents_and_after_change_refuses(self):
        doc=self.exe.parent/"user.txt";doc.write_text("must remain")
        self.c.status(self.app,"uninstall-returned")
        self.assertEqual(leftovers(self.c,self.app)["file"],str(self.exe))
        self.assertTrue(self.exe.is_file())
        raw=self.exe.read_bytes()
        self.exe.write_bytes(raw+b"changed")
        self.assertRaises(ValueError,leftovers,self.c,self.app,True)
        self.exe.write_bytes(raw)
        result=leftovers(self.c,self.app,True)
        self.assertTrue(Path(result["backup"]).is_file())
        self.assertFalse(self.exe.exists())
        self.assertEqual(doc.read_text(),"must remain")

    def test_retirement_rejects_live_lock_then_only_moves_to_backups(self):
        with exclusive(self.c,self.app):
            self.assertRaises(ValueError,retire,self.c,self.app,True)
        dest=retire(self.c,self.app,True)
        self.assertTrue((Path(dest)/"drive_c/Program Files/Пример/App.exe").is_file())
        self.assertFalse(self.p.exists())
        self.assertTrue((self.home/"Source.exe").exists())

    def test_reopening_installer_after_retirement_preserves_backup_and_uses_new_identity(self):
        installer = self.home / "Source.exe"
        installed = self.exe.relative_to(self.p)
        old_file = self.exe.read_bytes()
        old_installer = installer.read_bytes()
        old_prefix = self.c.row(self.source)["prefix"]
        backup = Path(retire(self.c, self.app, True))

        with self.assertRaises(ValueError):
            self.c.identity(installer, selected=old_prefix)
        with self.assertRaises(ValueError):
            self.c.identity(backup / installed)
        new = self.c.identity(installer)
        self.assertNotEqual(new, self.source)
        self.assertNotEqual(self.c.row(new)["prefix"], old_prefix)
        self.assertTrue(self.c.prefix(new).is_dir())
        self.assertEqual(self.c.identity(installer), new)
        moved = installer.rename(self.home / "Moved.exe")
        self.assertEqual(self.c.identity(moved), new)
        self.assertEqual(moved.read_bytes(), old_installer)
        self.assertEqual((backup / installed).read_bytes(), old_file)
        self.assertEqual(self.c.row(self.source)["status"], "retired")
        self.assertEqual(self.c.row(self.app)["status"], "retired")
        self.assertEqual(self.c.row(self.app)["prefix_path"], str(backup))

    def test_no_follow_changed_folder_or_hardlink(self):
        self.c.status(self.app,"uninstall-returned")
        other=self.exe.parent/"other.exe"
        os.link(self.exe,other)
        self.assertRaises(ValueError,leftovers,self.c,self.app,True)
        other.unlink()
        self.exe.parent.rename(self.p/"old")
        self.exe.parent.symlink_to(self.p/"old")
        self.assertRaises(OSError,leftovers,self.c,self.app,True)

    def test_local_unicode_linkinfo_only(self):
        name=r"C:\Program Files\Пример\App.exe"
        w=name.encode("utf-16le")+b"\0\0"
        data=bytearray(0x24+len(w))
        struct.pack_into("<III",data,0,len(data),0x24,1)
        struct.pack_into("<I",data,28,0x24);data[0x24:]=w
        head=bytearray(76);head[:len(LNK)]=LNK;struct.pack_into("<I",head,20,2)
        link=head+data
        self.assertEqual(link_target(self.p,link),self.exe)
        self.assertIsNone(link_target(self.p,link[:-2]))
        desktop=self.p/"drive_c/users/user/Desktop"
        desktop.mkdir(parents=True)
        (desktop/"Файлы.lnk").write_bytes(link)
        self.assertEqual(list(shortcut_apps(self.p)),[({"DisplayName":"Файлы"},self.exe)])
        self.assertEqual(rescan(self.c,self.p),1)
        struct.pack_into("<I",link,20,0x22)
        self.assertIsNone(link_target(self.p,link))

