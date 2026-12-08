import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / "modules/applications/proton-launch.py"


@unittest.skipIf(os.getuid() == 0, "The launcher requires a regular user")
class ProfileLockTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.exe = root / "Program.EXE"
        self.exe.touch()
        self.other = root / "Other.exe"
        self.other.touch()
        self.alias = root / "Alias.exe"
        self.alias.symlink_to(self.exe)
        self.env = dict(os.environ, XDG_DATA_HOME=str(root / "state"))
        self.setpriv = root / "setpriv"
        self.setpriv.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "assert sys.argv[1:3] == ['--no-new-privs', '--']\n"
            "os.execv(sys.argv[3], sys.argv[3:])\n"
        )
        self.setpriv.chmod(0o700)
        self.umu = root / "umu"
        self.umu.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "from pathlib import Path\n"
            "assert Path.cwd() == Path(sys.argv[1]).parent\n"
            "assert Path(os.environ['WINEPREFIX']).is_dir()\n"
            "assert os.environ['PROTONPATH'] == '/fixture/proton'\n"
            "print('Proton started', flush=True)\n"
            "sys.stdin.buffer.read(1)\n"
        )
        self.umu.chmod(0o700)

    def command(self, exe):
        return [sys.executable, str(LAUNCHER), str(self.setpriv), str(self.umu),
                "/fixture/proton", "--", str(exe)]

    def start(self, exe):
        process = subprocess.Popen(self.command(exe), env=self.env, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.reap, process)
        self.assertTrue(select.select([process.stdout], [], [], 5)[0])
        self.assertEqual(process.stdout.readline().strip(), "Proton started")
        return process

    @staticmethod
    def reap(process):
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)

    def test_lock_is_per_canonical_program_and_releases_on_exit(self):
        first = self.start(self.exe)
        other = self.start(self.other)
        duplicate = subprocess.run(self.command(self.alias), env=self.env, input="",
                                   capture_output=True, text=True, timeout=5)
        self.assertEqual(duplicate.returncode, 1, duplicate)
        self.assertIn("already running", duplicate.stderr)
        self.assertEqual(duplicate.stdout, "")
        self.assertIsNone(other.poll())

        first.communicate(input="", timeout=5)
        self.assertEqual(first.returncode, 0)
        restarted = self.start(self.alias)
        restarted.kill()
        restarted.communicate(timeout=5)
        self.start(self.exe)


if __name__ == "__main__":
    unittest.main()
