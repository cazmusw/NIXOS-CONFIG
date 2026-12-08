from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from test_updater_paths import backend


class UpdateSourcesTest(unittest.TestCase):
    def compare(self, rows, release, candidates):
        with tempfile.TemporaryDirectory() as directory:
            with (patch.object(backend, "stage"),
                  patch.object(backend, "update_inputs"),
                  patch.object(backend, "catalog", return_value=candidates),
                  patch.object(backend, "upstream", side_effect=lambda _: release())):
                return backend.compare_sources(Path(directory), rows)[0]

    def test_equal_release_still_reports_latest_version(self):
        rows = {"gridcraft": backend.Item("gridcraft", "GridCraft", "0.20.0", "0.20.0",
                                          source="upstream")}
        result = self.compare(rows, lambda: backend.Release("0.20.0", ""), {})
        self.assertEqual(result["gridcraft"].latest, "0.20.0")
        self.assertFalse(result["gridcraft"].update)
        self.assertEqual(result["gridcraft"].check_error, "")

    def test_failed_release_and_missing_version_have_details(self):
        def offline():
            raise OSError("GitHub недоступен")

        rows = {
            "gridcraft": backend.Item("gridcraft", "GridCraft", source="upstream"),
            "appimage-run": backend.Item("appimage-run", "appimage-run", source="nixpkgs"),
            "external": backend.Item("external", "External"),
        }
        result = self.compare(rows, offline, {"appimage-run": {"version": ""}})
        self.assertEqual(result["gridcraft"].check_error, "GitHub недоступен")
        self.assertTrue(result["appimage-run"].check_error)
        self.assertEqual(result["external"].check_error, "")
        self.assertTrue(all(not row.update for row in result.values()))

    def test_gridcraft_uses_release_page_when_github_quota_runs_out(self):
        project = "https://github.com/storytold/gridcraft/releases"
        asset = "/storytold/gridcraft/releases/download/v0.20.0/gridcraft-0.20.0-linux-x86_64.AppImage"

        def request(url, as_json=True):
            if url == "https://api.github.com/repos/storytold/gridcraft/releases/latest":
                raise HTTPError(url, 403, "rate limit", {"X-RateLimit-Remaining": "0"}, None)
            self.assertEqual(url, f"{project}/expanded_assets/v0.20.0")
            return f'<a href="{asset}">Download</a>'

        with (patch.object(backend, "request", side_effect=request),
              patch.object(backend, "urlopen") as open_url):
            open_url.return_value.__enter__.return_value.geturl.return_value = f"{project}/tag/v0.20.0"
            release = backend.upstream("gridcraft")
        self.assertEqual(release.version, "0.20.0")
        self.assertEqual(release.url, "https://github.com" + asset)
