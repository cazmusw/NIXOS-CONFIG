import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_updater_paths import backend


class PackageSearchTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "config"
        for name in ("flake.nix","flake.lock",backend.SOURCES):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"version":7,"root":"root","nodes":{"root":{"inputs":{}}}})
                            if name=="flake.lock" else "{}")
        self.pins_before={name:(self.root/name).read_bytes() for name in ("flake.nix","flake.lock")}
        self.sources = self.root / backend.SOURCES
        self.sources.write_text('{"formatVersion":2,"applications":{}}')
        cache = patch.dict("os.environ", XDG_CACHE_HOME=directory.name)
        cache.start()
        self.addCleanup(cache.stop)
        self.info = dict(stable="1", unstable="2", preferred="unstable",
                         protected=False, grouped=True)
        self.pkg = backend.Package("demo", "1", "2", "1", "unstable", "", "")

    def test_namespace_ranking_and_validation(self):
        with patch.object(backend, "search_eval", return_value=[
                "mydemo", "demo2", "demo", "demo"]) as search:
            self.assertEqual(backend.package_matches(self.root, "pkgs.foo.Demo"),
                             ["foo.demo", "foo.demo2", "foo.mydemo"])
            with self.assertRaises(ValueError):
                backend.package_matches(self.root, 'foo.${bad}')
            search.assert_called_once_with(self.root, 'prefix = "foo";')

    def test_preserve_pins_and_newer_versions(self):
        with patch.object(backend, "search_eval", return_value={"demo": self.info}):
            for flag, value, version in [("protected", True, "1"), ("grouped", False, "1"),
                                         ("grouped", True, "3")]:
                self.info.update(protected=False, grouped=True)
                self.info[flag] = value
                result = backend.package_page(self.root, ["demo"], {"demo": {"version": version}})
                self.assertTrue(result[0].blocked)

    def test_write_and_remove_only_selection(self):
        from project_model import ProjectModel
        original={"formatVersion":2,"applications":{"other":{"type":"selection","source":"stable"}}}
        self.sources.write_text(json.dumps(original))
        model=ProjectModel.open(self.root,channels=("stable","unstable"))
        model.set_choice("demo","unstable")
        model.save()
        self.assertEqual(json.loads(self.sources.read_text())["applications"]["demo"]["source"],"unstable")
        model.reset_choice("demo")
        model.save()
        self.assertEqual(json.loads(self.sources.read_text()),original)
        for name,data in self.pins_before.items():
            self.assertEqual((self.root/name).read_bytes(),data)
