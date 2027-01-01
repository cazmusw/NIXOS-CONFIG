"""Data-only Rust engine. In Nix Store the path is fixed at package-build time.

Source-tree runs without a compiled engine use the pre-migration implementation;
an installed engine failure is an error, never a request to change backend.
"""
import json
import subprocess

ENGINE = None  # substituted with the immutable executable by package.nix
SHELL_LIBRARY = None  # substituted with the immutable GTK module by package.nix
STORAGE_LIBRARY = None  # substituted with the immutable descriptor library by package.nix
LIMIT = 32 * 1024 * 1024

def evaluate(operation, /, **fields):
    if ENGINE is None:
        raise RuntimeError("Нативный модуль не собран.")
    request = dict(fields, op=operation)
    try:
        raw = json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    except TypeError:
        # Project editing preserves unrecognized high-precision decimal fields;
        # never cast them to float during a read-only inventory comparison.
        from project_storage import as_bytes
        raw = as_bytes(request)
    if len(raw) > LIMIT:
        raise ValueError("Слишком большой запрос к каталогу.")
    try:
        # Fixed path; no shell, project paths, desktop commands or ambient credentials.
        proc = subprocess.run([ENGINE], input=raw, timeout=30, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={})
        return json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Нативный модуль не смог обработать данные.") from exc
