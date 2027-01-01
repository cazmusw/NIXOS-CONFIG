"""Reversible retirement only. Never rmtree a prefix or trust uninstall paths for deletion."""
import os
from pathlib import Path
from .catalog import uid
from .retention import exclusive

def preview(catalog, ident):
    row=catalog.row(ident)
    prefix=catalog.prefix(ident)
    siblings=[x["id"] for x in catalog.rows() if x["prefix"]==row["prefix"] and x["status"] not in ("retired","removed","installer-finished") and x["id"]!=ident]
    if row["legacy"] or siblings:
        raise ValueError("Cannot retire a legacy or shared environment")
    if prefix.parent!=catalog.root/"prefixes" or prefix.name!=row["prefix"]:
        raise ValueError("Not a private managed environment")
    return {"id":ident,"prefix":str(prefix),"action":"Move environment to local backup; no files are deleted"}

def retire(catalog,ident,confirmed):
    if not confirmed:
        raise ValueError("Confirmation required")
    with exclusive(catalog,ident),catalog.write():
        plan=preview(catalog,ident)
        path=Path(plan["prefix"])
        if os.path.ismount(path):
            raise ValueError("Cannot move a mount point")
        # A same-device atomic rename never traverses files, links or nested mounts.
        dest=catalog.root/"backups"/f"{path.name}-{uid()}"
        path.rename(dest)
        try:
            catalog.db.execute("UPDATE applications SET status='retired' WHERE prefix=?",(path.name,))
            catalog.db.execute("UPDATE prefixes SET path=? WHERE id=?",(str(dest),path.name))
        except BaseException:
            dest.rename(path)
            raise
    entry=catalog.data/"applications"/f"mosaic-windows-{ident}.desktop"
    entry.unlink(missing_ok=True)
    return str(dest)
