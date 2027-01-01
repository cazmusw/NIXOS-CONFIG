"""Launch only an immutable desktop file matched by active package provenance."""
from pathlib import Path
import re
import gi
gi.require_version("GioUnix","2.0")
from gi.repository import Gio, GioUnix

_STORE = re.compile(r"[0-9a-df-np-sv-z]{32}-[^/]+")

def immutable_entry(filename):
    if not filename:return None
    try:p=Path(filename).resolve(strict=True)
    except (OSError,ValueError,RuntimeError):return None
    bits=p.parts
    if (len(bits)<7 or bits[:3]!=("/","nix","store") or not _STORE.fullmatch(bits[3])
            or bits[4:6]!=("share","applications") or p.suffix!=".desktop" or not p.is_file()):
        return None
    return p

def desktop_records():
    rows=[]
    for app in Gio.AppInfo.get_all():
        key=app.get_id()
        if not key or not app.should_show():continue
        real=immutable_entry(getattr(app,"get_filename",lambda:None)())
        rows.append({"id":key,"title":app.get_display_name(),"source":"desktop",
                     "outPath":str(Path(*real.parts[:4])) if real else None,
                     "immutable_file":str(real) if real else None})
    return rows

def launch_verified(filename):
    # Load the verified immutable file, never re-resolve by ID, title or PATH.
    exact=immutable_entry(filename)
    if not exact or str(exact)!=filename:raise ValueError("Verified desktop file unavailable")
    app=GioUnix.DesktopAppInfo.new_from_filename(filename)
    if not app or not app.should_show():raise ValueError("Desktop entry unavailable")
    app.launch([],None)
