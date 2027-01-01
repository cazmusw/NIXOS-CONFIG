"""Desktop entries use only our binary and an opaque UUID, never untrusted Exec text."""
import os
import tempfile
from uuid import UUID

def publish(catalog, ident, target_dir=None):
    row = catalog.row(ident)
    if str(UUID(ident)) != ident:
        raise ValueError("Invalid application ID")
    directory = target_dir or catalog.data / "applications"
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    if directory.is_symlink() or directory.stat().st_uid != os.getuid():
        raise ValueError("Invalid desktop-entry directory")
    name = "".join(c for c in row["name"] if c.isprintable()).replace("\\","\\\\").strip()[:240]
    path = directory / f"mosaic-windows-{ident}.desktop"
    with tempfile.NamedTemporaryFile(mode="w",dir=directory,delete=False,encoding="utf-8") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={name or 'Windows'}\nExec=mosaic-umu-run --launch-id {ident}\nIcon=application-x-executable\nTerminal=false\nCategories=Utility;\n")
        os.fchmod(f.fileno(),0o700 if target_dir else 0o600)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)
    return path

