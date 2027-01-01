"""VM-only entry point: use production modules from Store, never the source tree."""
from pathlib import Path
import runpy
import sys
import unittest

app = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(app))
test_class = runpy.run_path(sys.argv[2])["Native"]
suite = unittest.defaultTestLoader.loadTestsFromTestCase(test_class)
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.testsRun or not result.wasSuccessful() or result.skipped:
    raise SystemExit("Required display-backed GTK interaction did not pass")
for name in ("ui", "ui.window", "project_model", "apps_catalog"):
    mod = sys.modules.get(name)
    if not mod or not Path(mod.__file__).resolve().is_relative_to(app):
        raise SystemExit(f"VM probe did not exercise packaged {name}")
