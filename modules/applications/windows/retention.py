"""Conservative post-uninstall cleanup: one unchanged, uniquely registered Program Files image.
No recursive delete; documents, installer directories, shared/legacy prefixes and unknown leftovers stay.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
from contextlib import contextmanager
import fcntl
from .catalog import private,uid

@contextmanager
def exclusive(catalog,ident):
    prefix=catalog.row(ident)["prefix"]
    locks=private(catalog.root/".locks")
    fd=os.open(locks/("env-"+prefix),os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as e: raise ValueError("The environment is still running") from e
        yield
    finally:
        os.close(fd)

def fingerprint(f):
    st=os.fstat(f.fileno())
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>128*1024*1024:
        return None
    h=hashlib.sha256()
    while data:=f.read(262144): h.update(data)
    if os.fstat(f.fileno()).st_mtime_ns!=st.st_mtime_ns: return None
    return {"size":st.st_size,"sha256":h.hexdigest()}

@contextmanager
def parent_fd(prefix,exe):
    try: parts=exe.relative_to(prefix/"drive_c").parts
    except ValueError: parts=()
    if len(parts)<3 or parts[0].casefold() not in ("program files","program files (x86)") or exe.suffix.casefold()!=".exe" or ".." in parts:
        raise ValueError("Only a recorded Program Files executable can be archived")
    base=os.open(prefix,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
    device=os.fstat(base).st_dev
    try:
        for directory in ("drive_c",*parts[:-1]):
            new=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=base)
            os.close(base);base=new
            if os.fstat(base).st_dev!=device: raise ValueError("Do not cross mounted filesystems")
        # Linux mount IDs catch bind mounts sharing a device, including a bind-mounted file.
        def mount_no(fd):
            for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines():
                if line.startswith("mnt_id:"): return int(line.split()[1])
            raise ValueError("Mount identity unavailable")
        root=os.open(prefix,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
        try:
            if mount_no(root)!=mount_no(base): raise ValueError("Unexpected mounted directory")
            fd=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=base)
            with os.fdopen(fd,"rb") as file:
                if mount_no(fd)!=mount_no(root): raise ValueError("Unexpected mounted file")
                yield base,parts[-1],file
        finally: os.close(root)
    finally: os.close(base)

def record(catalog,ident):
    row=catalog.row(ident)
    if row["legacy"]: return
    try:
        with parent_fd(catalog.prefix(ident), Path(row["executable"])) as (_,_,f):
            proof=fingerprint(f)
            if not proof:return
    except (OSError,ValueError):return
    catalog.db.execute("INSERT OR REPLACE INTO owned(id,executable,proof) VALUES(?,?,?)",
                       (ident,row["executable"],json.dumps(proof)))

def eligible(catalog,ident):
    r=catalog.row(ident)
    if r["legacy"] or r["status"] not in ("removed","uninstall-returned"):
        raise ValueError("Run the original uninstaller before reviewing leftovers")
    if catalog.db.execute("SELECT count(*) FROM applications WHERE executable=? AND id!=? AND status NOT IN('retired','removed')",(r["executable"],ident)).fetchone()[0]:
        raise ValueError("This executable is shared")
    proof=catalog.db.execute("SELECT proof FROM owned WHERE id=? AND executable=?", (ident,r["executable"])).fetchone()
    if not proof: raise ValueError("No verified managed executable remains")
    return catalog.prefix(ident),Path(r["executable"]),json.loads(proof[0])

def leftovers(catalog,ident,confirm=False):
    with exclusive(catalog,ident):
        prefix,exe,expected=eligible(catalog,ident)
        with parent_fd(prefix,exe) as (parent,name,file):
            if fingerprint(file)!=expected: raise ValueError("File has changed; nothing was moved")
            result={"file":str(exe),"size":expected["size"],"action":"Move only this verified file to backups"}
            if confirm:
                if not os.path.samestat(os.fstat(file.fileno()),os.stat(name,dir_fd=parent,follow_symlinks=False)):
                    raise ValueError("File was replaced")
                dest=private(catalog.root/"backups"/uid())
                os.rename(name,dest/name,src_dir_fd=parent)
                result["backup"]=str(dest/name)
                catalog.status(ident,"removed")
                (catalog.data/"applications"/f"mosaic-windows-{ident}.desktop").unlink(missing_ok=True)
            return result

