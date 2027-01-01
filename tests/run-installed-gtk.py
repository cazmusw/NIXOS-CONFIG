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
import native_runtime
variant = sys.argv[3]
if variant not in ("native", "stable") or not native_runtime.ENGINE:
    raise SystemExit("VM did not load the installed Rust engine")
if bool(native_runtime.SHELL_LIBRARY) != (variant == "native"):
    raise SystemExit("VM did not exercise the requested GUI variant")
import native_storage
if (not native_runtime.STORAGE_LIBRARY or native_storage._loaded is None
        or native_storage._loaded[0]!=native_runtime.STORAGE_LIBRARY):
    raise SystemExit("VM did not exercise the installed descriptor-bound Rust storage")
for name in ("ui", "ui.window", "native_runtime", "native_storage", "project_storage", "project_model", "apps_catalog") + (
        ("ui.native_shell","ui.native_groups","ui.native_settings","ui.native_operations","ui.native_updates","ui.native_catalog") if variant == "native" else ()):
    mod = sys.modules.get(name)
    if not mod or not Path(mod.__file__).resolve().is_relative_to(app):
        raise SystemExit(f"VM probe did not exercise packaged {name}")
