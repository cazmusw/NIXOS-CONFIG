"""Public compatibility and the unpacked application's on-disk contract."""
from pathlib import Path
import configparser
import json
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "tools/mosaic-updater"
DESKTOP = APP / "org.mosaic.Updater.desktop"

class ApplicationsPackageTests(unittest.TestCase):
    def test_new_rust_window_is_vm_gated_not_a_user_runtime_switch(self):
        package=(APP/"package.nix").read_text()
        vm=(ROOT/"tests/mosaic-updater-vm.nix").read_text()
        self.assertIn("enableNativeWindow ? false", package)
        self.assertIn("optionalString enableNativeWindow", package)
        self.assertIn("override { enableNativeWindow = true; }", vm)
        self.assertIn('smoke mosaicUpdater "stable"', vm)
        self.assertIn('smoke candidate "native"', vm)

    def test_existing_desktop_id_launches_renamed_editor_without_terminal(self):
        ini = configparser.ConfigParser(interpolation=None)
        ini.read(DESKTOP)
        entry = ini["Desktop Entry"]
        self.assertEqual(entry["Name[ru]"], "Приложения Mosaic")
        self.assertEqual(entry["Name"], "Mosaic Applications")
        self.assertEqual(entry["Exec"], "mosaic-updater")
        self.assertEqual(entry["Terminal"], "false")

    def test_install_tree_contains_runtime_and_not_build_or_admin_tools(self):
        with tempfile.TemporaryDirectory(prefix="проверка пакета ") as root:
            base = Path(root)
            src, versions, runtime = [base / s for s in ("приложение", "версии", "runtime")]
            (src / "ui/widgets").mkdir(parents=True)
            (src / "resources").mkdir()
            versions.mkdir()
            for f in ("app.py", "backend.py", "new_runtime.py", "ui/__init__.py",
                      "ui/widgets/overview.py", "ui/theme.css", "resources/package-sources.schema.json",
                      "package.nix", "install.sh", "deny.policy"):
                (src / f).write_text("{}" if f.endswith(".json") else "# resource")
            for f in ("legacy-package-baseline.json", "legacy-package-inputs.json", "package-types.json"):
                (versions / f).write_text(json.dumps({"f": f}))
            script = APP / "install-runtime.sh"
            self.assertTrue(script.is_file(), "missing reusable package installation step")
            subprocess.run(["bash", str(script), str(src), str(versions), str(runtime)], check=True)
            files = sorted(str(p.relative_to(runtime)) for p in runtime.rglob("*") if p.is_file())
            self.assertEqual(files, sorted([
                "app.py", "backend.py", "new_runtime.py", "ui/__init__.py", "ui/widgets/overview.py",
                "ui/theme.css", "resources/package-sources.schema.json", "resources/legacy-package-baseline.json",
                "resources/legacy-package-inputs.json", "resources/package-types.json"]))
            for p in runtime.rglob("*"):
                if p.is_file():
                    self.assertEqual(p.stat().st_mode & 0o777, 0o644, str(p))

if __name__ == "__main__":
    unittest.main()
