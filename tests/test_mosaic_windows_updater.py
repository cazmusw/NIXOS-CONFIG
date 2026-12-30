from pathlib import Path
import importlib.util
import sys
import unittest
from unittest.mock import patch

path=Path(__file__).resolve().parents[1]/"tools/mosaic-updater/backend.py"
spec=importlib.util.spec_from_file_location("windows_updater_under_test",path)
u=importlib.util.module_from_spec(spec);sys.modules[spec.name]=u;spec.loader.exec_module(u)
class WindowsUpdate(unittest.TestCase):
    def test_selects_generic_asset_and_exact_digest_only(self):
        tag="wineland-11.0-20261226";digest="07727158a06286d0475ffe0fe5ed72b2216eeaaa1d4f4fbbfd9e7fc9a44546de"
        assets=[{"name":"proton-"+tag+"-x86_64_v3.tar.xz","digest":"sha256:"+"a"*64},
                {"name":"proton-"+tag+"-x86_64.tar.xz","digest":"sha256:"+digest}]
        with patch.object(u,"github_release",return_value=(tag,assets)):
            result=u.upstream("proton-wineland")
        self.assertEqual(result.version,"11.0-20261226")
        self.assertTrue(result.url.endswith("/proton-wineland-11.0-20261226-x86_64.tar.xz"))
        self.assertEqual(u.pin("proton-wineland",result),{"version":"11.0-20261226","sha256":digest})
    def test_unknown_release_rejected(self):
        with patch.object(u,"github_release",return_value=("nightly",[])):
            self.assertRaises(ValueError,u.upstream,"proton-wineland")

