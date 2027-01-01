"""Register existing environments in place; migration never moves or deletes their contents."""
import re
from itertools import chain
from .discovery import shortcut_apps
from .registry import candidates
from .shortcuts import publish

def rescan(catalog,prefix):
    count=0
    seen=set()
    for record,path in chain(candidates(prefix),shortcut_apps(prefix)):
        if path in seen:continue
        seen.add(path)
        app=catalog.register(prefix,record,path)
        publish(catalog,app)
        count+=1
    return count

def migrate(catalog):
    count=0
    for family in ("windows-proton","windows-wine"):
        base = catalog.data / "mosaic-shell" / family
        if not base.is_dir() or base.is_symlink():
            continue
        for path in base.iterdir():
            if path.is_symlink() or not path.is_dir() or not re.fullmatch(r'[0-9a-f]{64}',path.name):
                continue
            catalog.adopt(path,True)
            count+=rescan(catalog,path)
    return count
