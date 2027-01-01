"""No Windows or downloaded executable is run. Drivers and PE headers are synthetic."""
from pathlib import Path
import tempfile
import os
import subprocess
import sys
import json
import struct
import unittest

R=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(R/"modules/compatibility"))
from windows.catalog import Catalog
from windows.backup import preview,retire
from windows.runners import config
from windows.registry import scan
from windows.uninstall import plan
from windows.formats import inspect_file


def pe(path,marker=b""):
    path.parent.mkdir(parents=True,exist_ok=True)
    b=bytearray(1024)
    b[:2]=b"MZ"
    struct.pack_into("<I",b,60,128)
    b[128:132]=b"PE\0\0"
    struct.pack_into("<H",b,134,1)
    struct.pack_into("<H",b,148,224)
    struct.pack_into("<H",b,152,267)
    b[376:381]=b".rsrc"
    struct.pack_into("<II",b,392,128,512)
    b[512:512+len(marker)]=marker
    path.write_bytes(b)


@unittest.skipIf(os.getuid()==0,"Production launcher refuses root")
class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data=self.home/"state"
        self.env=dict(os.environ,XDG_DATA_HOME=str(self.data),HOME=str(self.home),PYTHONDONTWRITEBYTECODE="1")
        self.install=self.home/"Пример Setup.exe"
        pe(self.install,b"Inno Setup Setup Data")
        prog=self.home/"runner"
        prog.write_text(f"#!{sys.executable}\n"+"""
from pathlib import Path
import os,sys,shutil,json
p=Path(os.environ["WINEPREFIX"])
tr=Path(os.environ["XDG_DATA_HOME"])/"trace"
with tr.open("a") as f: f.write(json.dumps([str(p),*sys.argv[1:]],ensure_ascii=False)+"\\n")
if os.environ.get("TEST_FAIL"): sys.exit(int(os.environ["TEST_FAIL"]))
if "Setup.exe" in sys.argv[1]:
 a=p/"drive_c/Program Files/Пример/App.exe"
 a.parent.mkdir(parents=True,exist_ok=True)
 shutil.copyfile(sys.argv[1],a)
 with a.open("r+b") as f: f.seek(512); f.write(bytes(100))
 un=a.with_name("unins000.exe");shutil.copyfile(a,un)
 from pathlib import PureWindowsPath
 win=str(PureWindowsPath("C:/Program Files/Пример/App.exe"))
 unwin=str(PureWindowsPath("C:/Program Files/Пример/unins000.exe"))
 reg='[Software\\\\\\\\Microsoft\\\\\\\\Windows\\\\\\\\CurrentVersion\\\\\\\\Uninstall\\\\\\\\Example] 1\\n"DisplayName"="Example"\\n"DisplayIcon"='+json.dumps(win,ensure_ascii=False)+'\\n"UninstallString"='+json.dumps(unwin,ensure_ascii=False)+'\\n'
 (p/"system.reg").write_text(reg)
elif sys.argv[1].endswith("unins000.exe"):
 (p/"drive_c/Program Files/Пример/App.exe").unlink()
""")
        prog.chmod(0o700)
        sp=self.home/"setpriv"
        sp.write_text(f"#!{sys.executable}\nimport os,sys\nassert sys.argv[1:3]==['--no-new-privs','--']\nos.execv(sys.argv[3],sys.argv[3:])")
        sp.chmod(0o700)
        scope=self.home/"systemd-run"
        scope.write_text(f"#!{sys.executable}\nimport sys,os\nassert '--scope' in sys.argv and '--user' in sys.argv\ni=sys.argv.index('--')+1\nos.execv(sys.argv[i],sys.argv[i:])")
        scope.chmod(0o700)
        ctl=self.home/"systemctl"
        ctl.write_text("#!/bin/sh\nexit 3\n")
        ctl.chmod(0o700)
        proton=self.home/"proton"
        proton.mkdir()
        (proton/"proton").touch()
        self.command=[sys.executable,R/"modules/compatibility/proton-launch.py","--managed","--wine",prog,"--wineland",proton,sp,prog,proton,scope,ctl]

    def call(self,*args,ok=True,extra=None):
        p=subprocess.run([*self.command,*args],env={**self.env,**(extra or {})},capture_output=True,text=True,timeout=6)
        if ok: self.assertEqual(p.returncode,0,p.stderr)
        return p

    def rows(self):
        return json.loads(self.call("--list").stdout)

    def test_scoped_install_delete_source_launch_update_uninstall(self):
        self.assertNotEqual(self.call("--",self.install,ok=False).returncode,0)
        self.assertFalse((self.data/"trace").exists())
        self.call("--confirm","--install","--",self.install)
        rows=self.rows()
        self.assertEqual(sorted(r["status"] for r in rows),["installed","installer-finished"])
        app=next(r for r in rows if r["status"]=="installed")
        icon=self.data/"applications"/f'mosaic-windows-{app["id"]}.desktop'
        self.assertTrue(icon.exists())
        update=self.home/"Обновление Setup.exe";self.install.rename(update)
        self.call("--confirm","--install","--environment",app["prefix"],"--",update)
        update.unlink()
        self.call("--launch-id",app["id"])
        self.assertNotEqual(self.call("--uninstall-id",app["id"],ok=False).returncode,0)
        token=json.loads(self.call("--uninstall-preview",app["id"]).stdout)["approval"]
        self.call("--confirm","--uninstall-id",app["id"],"--approved-plan",token)
        self.assertFalse(icon.exists())
        trace=[json.loads(line) for line in (self.data/"trace").read_text().splitlines()]
        self.assertEqual(len(trace),4)
        self.assertEqual(len({entry[0] for entry in trace}),1)
        self.assertTrue(trace[-1][1].endswith("unins000.exe"))

    def test_config_rollback_on_failure_no_fallback_retry(self):
        self.call("--confirm","--install","--",self.install)
        app=next(r for r in self.rows() if r["status"]=="installed")
        self.call("--confirm","--config-id",app["id"],"--configuration",'{"runner":"wine-stable","logging":"quiet"}')
        fail=self.call("--launch-id",app["id"],extra={"TEST_FAIL":"9"},ok=False)
        self.assertEqual(fail.returncode,9,fail.stderr)
        result=next(r for r in self.rows() if r["id"]==app["id"])
        self.assertEqual(json.loads(result["config"]),{})
        self.assertEqual(result["status"],"failed")
        self.assertEqual(len((self.data/"trace").read_text().splitlines()),2)

    def test_msi_confirmation_and_literal_argv(self):
        msi=self.home/"Чистая установка.msi"
        msi.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1")+bytes(512))
        self.assertNotEqual(self.call("--",msi,ok=False).returncode,0)
        self.call("--confirm","--install","--",msi)
        trace=json.loads((self.data/"trace").read_text())
        self.assertEqual(trace[1:3],["msiexec","/i"])
        self.assertTrue(trace[3].endswith("Чистая установка.msi"))

    def test_unknown_cmd_rejected_and_shared_prefix_not_retired(self):
        self.call("--confirm","--install","--",self.install)
        app=next(r for r in self.rows() if r["status"]=="installed")
        db=Catalog(self.data);self.addCleanup(db.close)
        other=db.prefix(app["id"])/"drive_c/Program Files/Другая/Other.exe"
        pe(other);db.identity(other)
        self.assertRaises(ValueError,preview,db,app["id"])
        self.assertRaises(ValueError,retire,db,app["id"],True)
        db.db.execute("UPDATE applications SET uninstall=? WHERE id=?",("not a registered uninstaller",app["id"]))
        self.assertRaises(ValueError,plan,db,app["id"])
        self.assertRaises(ValueError,config,'{"environment":{"HOME":"other"}}')

    def test_all_structural_installers_and_corrupt_file(self):
        for family, marker in [("Inno Setup",b"Inno Setup Setup Data"),("NSIS",b"NullsoftInst"),("Squirrel",b"Squirrel"),("WiX Burn",b".wixburn"),("InstallShield",b"InstallShield"),("MSI Bootstrapper",b"MsiBootstrapper")]:
            pe(self.install,marker)
            self.assertEqual(inspect_file(self.install)["family"],family)
        self.install.write_bytes(b"MZ invalid")
        self.assertNotEqual(self.call("--confirm","--install","--",self.install,ok=False).returncode,0)
        self.assertFalse((self.data/"trace").exists())

    def test_migration_idempotent_no_moving_prefixes(self):
        self.call("--confirm","--install","--",self.install)
        app=next(r for r in self.rows() if r["status"]=="installed")
        import shutil
        pref=self.data/"mosaic-shell/windows-wine"/("a"*64)
        shutil.copytree(app["prefix_path"],pref)
        self.call("--migrate","--confirm")
        self.call("--migrate","--confirm")
        imported=[r for r in self.rows() if r["prefix_path"]==str(pref)]
        self.assertEqual(len(imported),1)
        self.assertEqual(imported[0]["legacy"],1)
        self.assertTrue(pref.exists())


    def test_missing_main_exe_msi_bound_repair_and_uninstall(self):
        self.call("--confirm","--install","--",self.install)
        app=next(r for r in self.rows() if r["status"]=="installed")
        db=Catalog(self.data);self.addCleanup(db.close)
        old="{12345678-1234-1234-1234-123456789abc}"
        new="{12345678-1234-1234-1234-123456789abd}"
        def choose(guid):
            db.db.execute("UPDATE applications SET uninstall=? WHERE id=?",("msiexec /x "+guid,app["id"]))
        choose(old);Path(app["executable"]).unlink()
        self.assertNotEqual(self.call("--launch-id",app["id"],ok=False).returncode,0)
        first=json.loads(self.call("--uninstall-preview",app["id"]).stdout)
        choose(new)
        before=(self.data/"trace").read_text()
        result=self.call("--confirm","--uninstall-id",app["id"],"--approved-plan",first["approval"],ok=False)
        self.assertNotEqual(result.returncode,0);self.assertEqual((self.data/"trace").read_text(),before)
        rp=json.loads(self.call("--repair-preview",app["id"]).stdout)
        self.assertEqual(rp["command"],["msiexec","/f",new])
        self.assertNotEqual(self.call("--confirm","--uninstall-id",app["id"],"--approved-plan",rp["approval"],ok=False).returncode,0)
        self.call("--confirm","--repair-id",app["id"],"--approved-plan",rp["approval"])
        up=json.loads(self.call("--uninstall-preview",app["id"]).stdout)
        self.call("--confirm","--uninstall-id",app["id"],"--approved-plan",up["approval"])
        trace=[json.loads(line)[1:] for line in (self.data/"trace").read_text().splitlines()]
        self.assertEqual(trace[-2:],[["msiexec","/f",new],["msiexec","/x",new]])

    def test_installed_application_inherits_explicit_installer_runner(self):
        # The staging wrapper has its own identity but runs only our synthetic process.
        staging=self.home/"wine-staging";staging.symlink_to(self.home/"runner")
        self.command[2:2]=["--wine-staging",staging]
        self.call("--confirm","--runner","wine-staging","--install","--",self.install)
        app=next(r for r in self.rows() if r["status"]=="installed")
        self.install.unlink()
        self.call("--launch-id",app["id"])
        after=next(r for r in self.rows() if r["id"]==app["id"])
        self.assertEqual(after["runner_version"],str(staging))
        self.assertEqual(after["prefix"],app["prefix"])
