#!/usr/bin/env python3
"""Real, read-only Nix integration: one inert working copy; never build/activate a system."""
import argparse
from collections import Counter
import json
from pathlib import Path
import tarfile
import subprocess
import sys
import tempfile

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nix", default="nix")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="mosaic-composition-") as work:
        stage = Path(work) / "config"
        # Never pass a user's working tree (e.g. untracked .env) to "path:".
        # Test the committed tree only. This project's sources need no symlinks.
        stage.mkdir(mode=0o700)
        archive = Path(work) / "tree.tar"
        with archive.open("xb") as out:
            subprocess.run(["git", "-C", str(root), "archive", "--format=tar", "HEAD"],
                           stdout=out, check=True)
        with tarfile.open(archive, "r:") as tf:
            for member in tf:
                path = Path(member.name)
                if (path.is_absolute() or ".." in path.parts or ".git" in path.parts or
                    not (member.isdir() or member.isfile())):
                    raise ValueError(f"Unsupported member in committed fixture: {member.name!r}")
                dest = stage / path
                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with tf.extractfile(member) as src, dest.open("xb") as dst:
                        while block := src.read(65536):
                            dst.write(block)
                    dest.chmod(0o755 if member.mode & 0o111 else 0o644)
        manifest = stage / "settings/package-sources.json"
        original, lock = manifest.read_bytes(), (stage / "flake.lock").read_bytes()
        def evaluate(attr, apply=None):
            cmd = [args.nix, "eval", "--offline", "--json", "--no-update-lock-file",
                   "path:" + str(stage) + "#" + attr]
            if apply:
                cmd += ["--apply", apply]
            return json.loads(subprocess.check_output(cmd))
        # Eval the exact same restricted snapshot the editor evaluates. A package
        # can work on a Git checkout and still contain a broken ../tests/ input
        # after audit-only or private files are deliberately left out.
        sys.path.insert(0, str(stage / "tools/mosaic-updater"))
        from project_transaction import source_snapshot
        with source_snapshot(stage) as clean:
            assert not (clean / "tests").exists()
            for expression in ("p: p.drvPath", "p: (p.override { enableNativeWindow = true; }).drvPath"):
                result=subprocess.check_output([args.nix, "eval", "--offline", "--raw",
                    "--no-update-lock-file", "--no-write-lock-file",
                    "path:" + str(clean) + "#mosaic-updater", "--apply", expression], text=True)
                assert result.startswith("/nix/store/") and result.endswith("-mosaic-updater-0.3.0.drv"), result
        print("PASS: stable and candidate updater evaluate in the actual privacy-filtered project snapshot")
        def paths():
            return evaluate("nixosConfigurations.nixos.config.environment.systemPackages",
                            "xs: map (p: p.outPath) xs")
        profile = paths()
        doc = json.loads(original)
        if "hello" in doc["applications"]:
            raise AssertionError("the alias fixture collides with an existing user record")
        doc["applications"]["hello"] = dict(type="package", source="stable", attribute="cowsay", group="Проверка приложений")
        manifest.write_text(json.dumps(doc, ensure_ascii=False))
        added = paths()
        row = evaluate("mosaicApplications.packages.hello")
        assert isinstance(row, dict) and row["inSystemProfile"] and row["attribute"] == "cowsay"
        assert Counter(added) - Counter(profile) == {row["storePath"]: 1}
        assert not Counter(profile) - Counter(added)
        # Reusing a real attribute as a display key must not rebind unrelated modules.
        assert evaluate("nixosConfigurations.nixos.pkgs.hello.pname") == "hello"
        manifest.write_bytes(original)
        assert paths() == profile and (stage / "flake.lock").read_bytes() == lock
        print(f"PASS: {len(profile)} baseline outputs; one declared addition; removal restored all paths in order; lock unchanged")
if __name__ == "__main__":
    main()
