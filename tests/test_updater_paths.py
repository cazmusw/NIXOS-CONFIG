import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


UPDATER = Path(__file__).resolve().parents[1] / "tools/mosaic-updater/backend.py"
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

    def test_stage_uses_installed_machine_profile(self):
        installed = self.root / "installed"
        installed.mkdir()
        (installed / "machine.json").write_text("installed machine")
        (installed / "hardware-configuration.nix").write_text("installed hardware")
        foreign = self.config / "local"
        foreign.mkdir()
        (foreign / "machine.json").write_text("foreign host")
        destination = self.root / "stage"
        with patch.object(backend, "INSTALLED_LOCAL", installed):
            backend.stage(self.config, destination)
        self.assertEqual((destination / "local/machine.json").read_text(), "installed machine")
        self.assertEqual((foreign / "machine.json").read_text(), "foreign host")

    def test_stage_rejects_incomplete_installed_profile(self):
        installed = self.root / "installed"
        installed.mkdir()
        with patch.object(backend, "INSTALLED_LOCAL", installed):
            with self.assertRaisesRegex(ValueError, "локальный профиль"):
                backend.stage(self.config, self.root / "stage")

    def test_reports_invalid_configuration(self):
        with self.assertRaisesRegex(ValueError, "flake.nix"):
            backend.config_directory(str(self.root))
        with self.assertRaisesRegex(ValueError, "не найдена"):
            backend.config_directory(str(self.root / "missing"))
