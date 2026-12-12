import fcntl
import hashlib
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
        self.systemd_run = root / "systemd-run"
        self.systemd_run.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "from pathlib import Path\n"
            "unit = next(arg.removeprefix('--unit=') for arg in sys.argv if arg.startswith('--unit='))\n"
            "Path(os.environ['XDG_DATA_HOME'], unit).write_text(str(os.getpid()))\n"
            "command = sys.argv[sys.argv.index('--') + 1:]\n"
            "os.execv(command[0], command)\n"
        )
        self.systemd_run.chmod(0o700)
        self.systemctl = root / "systemctl"
        self.systemctl.write_text(
            f"#!{sys.executable}\n"
            "import os, signal, sys\n"
            "from pathlib import Path\n"
            "record = Path(os.environ['XDG_DATA_HOME'], sys.argv[-1])\n"
            "try:\n"
            "    pid = int(record.read_text())\n"
            "    os.kill(pid, 0)\n"
            "except (FileNotFoundError, ProcessLookupError):\n"
            "    sys.exit(3)\n"
            "if 'stop' in sys.argv:\n"
            "    record.unlink()\n"
            "    os.kill(pid, signal.SIGTERM)\n"
        )
        self.systemctl.chmod(0o700)

    def command(self, exe, *options):
        return [sys.executable, str(LAUNCHER), str(self.setpriv), str(self.umu),
                "/fixture/proton", str(self.systemd_run), str(self.systemctl), *options, "--", str(exe)]

    def start(self, exe, *options):
        process = subprocess.Popen(self.command(exe, *options), env=self.env, stdin=subprocess.PIPE,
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
        self.assertEqual(duplicate.returncode, 75, duplicate)
        self.assertIn("already running", duplicate.stderr)
        self.assertEqual(duplicate.stdout, "")
        self.assertIsNone(other.poll())

        first.communicate(input="", timeout=5)
        self.assertEqual(first.returncode, 0)
        restarted = self.start(self.alias)
        restarted.communicate(input="", timeout=5)
        self.assertEqual(restarted.returncode, 0)

    def test_confirmed_restart_stops_only_the_same_program(self):
        first = self.start(self.exe)
        other = self.start(self.other)
        restarted = self.start(self.alias, "--restart")
        first.communicate(timeout=5)
        self.assertIsNone(other.poll())
        self.assertIsNone(restarted.poll())
        unit = "mosaic-windows-" + hashlib.sha256(os.fsencode(self.exe)).hexdigest() + ".scope"
        self.assertTrue((Path(self.env["XDG_DATA_HOME"]) / unit).exists())
        restarted.communicate(input="", timeout=5)
        other.communicate(input="", timeout=5)

    def test_restart_does_not_interrupt_another_start_or_stop(self):
        first = self.start(self.exe)
        key = hashlib.sha256(os.fsencode(self.exe)).hexdigest()
        operation = Path(self.env["XDG_DATA_HOME"], "mosaic-shell", "windows-proton",
                         ".locks", f"{key}.launch")
        with operation.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            blocked = subprocess.run(self.command(self.exe, "--restart"), env=self.env,
                                     input="", capture_output=True, text=True, timeout=5)
        self.assertIn("still starting or stopping", blocked.stderr)
        self.assertIsNone(first.poll())
        first.communicate(input="", timeout=5)


    def test_loliland_uses_wine_with_a_separate_prefix(self):
        root = self.exe.parent
        loliland = root / "LoliLand.exe"
        loliland.touch()
        wine = root / "wine"
        wine.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "from pathlib import Path\n"
            "assert Path(sys.argv[1]).name == 'LoliLand.exe'\n"
            "assert Path(os.environ['WINEPREFIX']).parent.name == 'windows-wine'\n"
            "assert 'jdk.net.unixdomain.tmpdir' in os.environ['JAVA_TOOL_OPTIONS']\n"
            "assert 'winemenubuilder.exe=d' in os.environ['WINEDLLOVERRIDES']\n"
            "print('Wine started')\n"
        )
        wine.chmod(0o700)
        command = self.command(loliland, "--wine", str(wine))
        previous = self.start(loliland)
        key = hashlib.sha256(os.fsencode(loliland)).hexdigest()
        operation = Path(self.env["XDG_DATA_HOME"], "mosaic-shell", "windows-proton",
                         ".locks", f"{key}.launch")
        with operation.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
        duplicate = subprocess.run(command, env=self.env, input="",
                                   capture_output=True, text=True, timeout=5)
        self.assertEqual(duplicate.returncode, 75, duplicate)
        previous.communicate(input="", timeout=5)
        result = subprocess.run(command, env=self.env, input="", capture_output=True,
                                text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Wine started")
        proton = self.start(self.exe, "--wine", str(wine))
        proton.communicate(input="", timeout=5)
        self.assertEqual(proton.returncode, 0)

    def test_claude_installer_uses_the_dedicated_runner(self):
        root = self.exe.parent
        setup = root / "Claude Setup.exe"
        setup.touch()
        runner = root / "claude-setup"
        runner.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "from pathlib import Path\n"
            "assert Path(sys.argv[1]).name == 'Claude Setup.exe'\n"
            "assert Path(os.environ['WINEPREFIX']).parent.name == 'windows-wine'\n"
            "print('Claude setup started')\n"
        )
        runner.chmod(0o700)
        result = subprocess.run(self.command(setup, "--claude-installer", str(runner)),
                                env=self.env, input="", capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Claude setup started")


if __name__ == "__main__":
    unittest.main()
