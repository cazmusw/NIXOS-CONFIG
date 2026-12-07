import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / "modules/applications/proton-sandbox.py"
WORKER = """
import runpy
import sys
from pathlib import Path

launcher = runpy.run_path(sys.argv.pop(1))
main = launcher["main"]
main.__globals__["sandbox_command"] = lambda *args: []
Path.is_socket = lambda self: True

def networked(*args):
    print("Proton started", flush=True)
    sys.stdin.buffer.read(1)
    return 0

main.__globals__["networked"] = networked
try:
    raise SystemExit(main())
except RuntimeError as error:
    print(error, file=sys.stderr)
    raise SystemExit(1)
"""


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
        self.config = root / "config.json"
        self.config.write_text('{"network": "fixture"}')
        self.runtime = root / "runtime"
        self.runtime.mkdir()
        self.env = dict(os.environ, XDG_DATA_HOME=str(root / "state"),
                        XDG_RUNTIME_DIR=str(self.runtime), WAYLAND_DISPLAY="wayland-0")

    def command(self, exe):
        return [sys.executable, "-c", WORKER, str(LAUNCHER), str(self.config),
                "--display-worker", str(self.runtime), "--", str(exe)]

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
