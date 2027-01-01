"""Typed catalog commands called by native GTK; no arbitrary process command is accepted."""
import json
import os
from pathlib import Path
import subprocess
from .backup import preview,retire
from .formats import inspect_file
from .migration import migrate,rescan
from . import runners
from .shortcuts import publish
from .uninstall import review
from .retention import leftovers

def options(p):
    p.add_argument("--managed",action="store_true")
    p.add_argument("--wineland",type=Path)
    p.add_argument("--wine-staging",type=Path)
    p.add_argument("--confirm",action="store_true")
    p.add_argument("--install",action="store_true")
    p.add_argument("--environment")
    p.add_argument("--runner",choices=runners.NAMES)
    group=p.add_mutually_exclusive_group()
    group.add_argument("--inspect",action="store_true")
    group.add_argument("--list",action="store_true")
    group.add_argument("--migrate",action="store_true")
    for name in ("launch-id","uninstall-id","uninstall-preview","repair-preview","repair-id","retire-id","retire-preview","shortcut-id","desktop-id","config-id","rollback-id","rescan-id","folder-id","logs-id","leftovers-id","cleanup-id"):
        group.add_argument("--"+name)
    p.add_argument("--approved-plan")
    p.add_argument("--configuration",default="{}")

def handle(a,db):
    if a.inspect:
        if not a.executable: raise ValueError("Expected local Windows file")
        result=inspect_file(a.executable)
    elif a.list:
        result=db.rows()
    elif a.migrate:
        if not a.confirm: raise ValueError("Confirm importing existing Windows installations")
        result={"imported":migrate(db)}
    elif a.logs_id:
        db.row(a.logs_id)
        result=[dict(row) for row in db.db.execute("SELECT at,event FROM events WHERE app=? ORDER BY seq DESC LIMIT 50",(a.logs_id,))]
    elif a.leftovers_id or a.cleanup_id:
        if a.cleanup_id and not a.confirm: raise ValueError("Confirm the reviewed cleanup")
        result=leftovers(db,a.cleanup_id or a.leftovers_id,bool(a.cleanup_id))
    elif a.retire_preview:
        result=preview(db,a.retire_preview)
    elif a.retire_id:
        result={"backup":retire(db,a.retire_id,a.confirm)}
    elif a.shortcut_id or a.desktop_id:
        if not a.confirm: raise ValueError("Confirm creating the shortcut")
        folder=None
        if a.desktop_id:
            raw=subprocess.run(["xdg-user-dir","DESKTOP"],capture_output=True,check=True,timeout=4,text=True).stdout.strip()
            folder=Path(raw)
            if not folder.is_absolute() or folder==Path.home() or not folder.is_dir():
                raise ValueError("No configured desktop directory")
        result={"path":str(publish(db,a.shortcut_id or a.desktop_id,folder))}
    elif a.uninstall_preview or a.repair_preview:
        result,_=review(db,a.uninstall_preview or a.repair_preview,bool(a.repair_preview))
    elif a.config_id:
        if not a.confirm: raise ValueError("Confirm saving compatibility settings")
        db.row(a.config_id)
        db.configure(a.config_id,runners.config(a.configuration))
        result={"saved":True}
    elif a.rollback_id:
        if not a.confirm: raise ValueError("Confirm restoring compatibility settings")
        db.rollback(a.rollback_id)
        result={"restored":True}
    elif a.rescan_id:
        if not a.confirm: raise ValueError("Confirm rescanning this environment")
        result={"registered":rescan(db,db.prefix(a.rescan_id))}
    elif a.folder_id:
        p=db.prefix(a.folder_id)/"drive_c"
        if not p.is_dir() or p.is_symlink(): raise ValueError("C: drive is unavailable")
        result={"uri":p.as_uri()}
    else:
        return False
    print(json.dumps(result,ensure_ascii=False))
    return True
