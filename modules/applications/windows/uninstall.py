"""Conservative uninstall plans. Never run shell strings from the registry."""
import re
import os
import hashlib
import json
from pathlib import Path
from .registry import local_target

GUID=r'\{[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\}'
def plan(catalog, ident):
    row=catalog.row(ident)
    stored=Path(row["executable"])
    prefix=catalog.prefix(ident)
    if not stored.is_absolute() or ".." in stored.parts or not stored.is_relative_to(prefix / "drive_c"):
        raise ValueError("Installed target does not belong to this environment")
    value=row["uninstall"].strip()
    m=re.fullmatch(r'(?i)msiexec(?:\.exe)?\s+/[ix]\s*('+GUID+r')',value)
    if m:
        return ["msiexec", "/x", m[1]]
    m=re.fullmatch(r'(?i)(?:"([^"]+\.exe)"|([a-z]:\\[^"]+?\.exe))(\s+(?:/uninstall|--uninstall))?', value)
    if not m:
        raise ValueError("Unrecognized uninstall command; it has not been run")
    path=local_target(catalog.prefix(ident),m[1] or m[2])
    if not path or not path.is_file() or path.parent!=stored.parent:
        raise ValueError("Uninstaller is not a verified sibling of the application")
    if not path.name.casefold().startswith(("unins","uninst")) and not m[3]:
        raise ValueError("No explicitly recognized uninstaller")
    return [path,*([m[3].strip()] if m[3] else [])]


def review(catalog, ident, repair=False):
    row=catalog.row(ident)
    args=plan(catalog,ident)
    if repair:
        if args[:2]!=["msiexec","/x"]:
            raise ValueError("No recognized MSI repair command. Reopen the original installer in this environment.")
        args[1]="/f"
    body={"application":ident,"name":row["name"],"version":row["version"],"prefix":row["prefix"],
          "operation":"repair" if repair else "uninstall","command":list(map(str,args))}
    snap={"display":body,"path":row["prefix_path"],"source":row["uninstall"],"config":row["config"],
          "runner":row["runner"],"entry":row["executable"],"status":row["status"]}
    if isinstance(args[0],Path):
        info=args[0].stat()
        snap["verified_file"]=[info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns]
    body["approval"]=hashlib.sha256(json.dumps(snap,sort_keys=True,ensure_ascii=True).encode()).hexdigest()
    return body,args
