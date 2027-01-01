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
        for name in backend.PIN_FILES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}")
        self.sources = self.root / backend.SOURCES
        self.sources.write_text('{"choices": {}, "packages": {"keep": {}}}')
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
        self.sources.write_text('{"choices":{"other":"stable"},"packages":{"keep":{}}}')
        def catalog(root):
            version = "2" if "demo" in backend.package_sources(root) else "1"
            return {"demo": {"version": version}}
        with (patch.object(backend, "catalog", side_effect=catalog),
              patch.object(backend, "command") as command,
              patch.object(backend, "search_eval", return_value={"demo": self.info})):
            backend.write_package(self.root, self.pkg)
            self.assertEqual(backend.package_sources(self.root), {"other":"stable", "demo":"unstable"})
            with self.assertRaises(RuntimeError):
                backend.write_package(self.root, self.pkg)
            selected = backend.package_page(self.root, ["demo"], catalog(self.root))[0]
            backend.write_package(self.root, selected, remove=True)
            self.assertEqual(backend.package_sources(self.root), {"other":"stable"})
            self.assertEqual(command.call_count, 2)
            self.assertEqual(json.loads(self.sources.read_text())["packages"], {"keep": {}})
            for name in ("flake.nix", "flake.lock"):
                self.assertEqual((self.root / name).read_text(), "{}")

    def test_concurrent_edit_is_preserved(self):
        with (patch.object(backend, "catalog", side_effect=[
                {"demo":{"version":"1"}}, {"demo":{"version":"2"}}]),
              patch.object(backend, "command", side_effect=lambda *a, **kw:
                           self.sources.write_text('{"choices":{"other":"stable"},"packages":{"keep":{}}}')),
              patch.object(backend, "search_eval", return_value={"demo": self.info})):
            with self.assertRaises(RuntimeError):
                backend.write_package(self.root, self.pkg)
            self.assertEqual(backend.package_sources(self.root), {"other":"stable"})
