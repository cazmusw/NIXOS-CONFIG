import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest


UPDATER = Path(__file__).resolve().parents[1] / "tools/mosaic-updater/backend.py"
sys.path.insert(0, str(UPDATER.parent))  # Load updater sibling modules as in the installed app.
spec = importlib.util.spec_from_file_location("mosaic_updater_backend", UPDATER)
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


class ConfigPathTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "VISUAL STUDIO" / "NIXOS-CONFIG"
        self.config.mkdir(parents=True)
        (self.config / "flake.nix").touch()

    def test_pasted_paths_and_flake_file(self):
        for path in (str(self.config), str(self.config).replace(" STUDIO", r" \STUDIO"),
                     str(self.config).replace(" STUDIO", r"\ STUDIO"), f"'{self.config}'",
                     str(self.config / "flake.nix")):
            with self.subTest(path=path):
                self.assertEqual(backend.config_directory(path), self.config)

    def test_existing_literal_path_takes_precedence(self):
        literal = self.root / "VISUAL \\STUDIO" / "NIXOS-CONFIG"
        literal.mkdir(parents=True)
        (literal / "flake.nix").touch()
        self.assertEqual(backend.config_directory(str(literal)), literal)

    def test_reports_invalid_configuration(self):
        with self.assertRaisesRegex(ValueError, "flake.nix"):
            backend.config_directory(str(self.root))
        with self.assertRaisesRegex(ValueError, "не найдена"):
            backend.config_directory(str(self.root / "missing"))
