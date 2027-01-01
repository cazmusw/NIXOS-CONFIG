"""SQLite identities and opt-in legacy prefix adoption. Paths are not application IDs."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import uuid


def private(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError(f"Expected a private user-owned directory: {path}")
    return path


def uid():
    return str(uuid.uuid4())


def signature(path):
    st = path.stat()
    # Only match a rename on the same filesystem AND the same sampled object.
    with path.open("rb") as file:
        sample = file.read(65536)
        if st.st_size > 65536:
            file.seek(max(65536, st.st_size - 65536))
            sample += file.read(65536)
    return f"{st.st_dev}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}:" + hashlib.sha256(sample).hexdigest()


class Catalog:
    def __init__(self, data):
        data = Path(data)
        if not data.is_absolute():
            raise ValueError("XDG_DATA_HOME must be absolute")
        self.data = data
        self.root = private(data / "mosaic" / "windows")
        for area in ("prefixes", "icons", "manifests", "backups"):
            private(self.root / area)
        db = self.root / "applications.db"
        fd = os.open(db, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1:
                raise ValueError("Invalid Mosaic Windows database")
        finally:
            os.close(fd)
        self.db = sqlite3.connect(db, timeout=8, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        if self.db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
            raise ValueError("A newer Mosaic Windows database must not be changed")
        self.db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS prefixes(id TEXT PRIMARY KEY, path TEXT UNIQUE NOT NULL, legacy INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS applications(id TEXT PRIMARY KEY, prefix TEXT NOT NULL REFERENCES prefixes(id),
          executable TEXT NOT NULL, signature TEXT NOT NULL, name TEXT NOT NULL, version TEXT DEFAULT '',
          publisher TEXT DEFAULT '', runner TEXT DEFAULT 'auto', runner_version TEXT DEFAULT '',
          cwd TEXT NOT NULL, arguments TEXT NOT NULL DEFAULT '[]', uninstall TEXT DEFAULT '', icon TEXT DEFAULT '',
          size INTEGER, installed INTEGER, last_launch INTEGER, status TEXT NOT NULL DEFAULT 'ready',
          config TEXT NOT NULL DEFAULT '{}', previous TEXT DEFAULT NULL, UNIQUE(prefix, executable));
        CREATE TABLE IF NOT EXISTS owned(id TEXT PRIMARY KEY REFERENCES applications(id), executable TEXT NOT NULL, proof TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS prefix_runner(prefix TEXT PRIMARY KEY REFERENCES prefixes(id), runner TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, app TEXT NOT NULL, at INTEGER NOT NULL, event TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS match_signature ON applications(signature);
        CREATE INDEX IF NOT EXISTS app_executable ON applications(executable);
        PRAGMA user_version=1;
        """)

    def close(self):
        self.db.close()

    @contextmanager
    def write(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def row(self, app):
        r = self.db.execute("SELECT a.*,p.path AS prefix_path,p.legacy AS legacy FROM applications a JOIN prefixes p ON p.id=a.prefix WHERE a.id=?", (app,)).fetchone()
        if not r:
            raise ValueError("Unknown Windows application")
        return dict(r)

    def rows(self):
        return [self.row(x[0]) for x in self.db.execute("SELECT id FROM applications ORDER BY name COLLATE NOCASE,id")]

    def prefix(self, app):
        return self.checked(self.row(app)["prefix_path"])

    def checked(self, raw):
        path = Path(raw)
        roots = [self.root / "prefixes", *(self.data / "mosaic-shell" / f"windows-{k}" for k in ("wine","proton"))]
        if path.parent not in roots or path.is_symlink() or path.parent.is_symlink() or not path.is_dir():
            raise ValueError("Cannot safely access the registered Windows environment")
        if path.resolve() != path or path.lstat().st_uid != os.getuid():
            raise ValueError("Untrusted Windows environment")
        return path

    def family(self,prefix):
        row=self.db.execute("SELECT runner FROM prefix_runner WHERE prefix=?", (prefix,)).fetchone()
        return row[0] if row else None

    def establish_runner(self,prefix,name):
        if name not in ("wineland","ge-proton","wine-stable","wine-staging"):
            raise ValueError("Invalid environment runner")
        self.db.execute("INSERT OR IGNORE INTO prefix_runner VALUES(?,?)",(prefix,name))

    def target(self, app):
        return Path(self.row(app)["executable"]).resolve(strict=True)

    def adopt(self, path, legacy):
        path = self.checked(path)
        row = self.db.execute("SELECT id FROM prefixes WHERE path=?", (str(path),)).fetchone()
        if row:
            return row[0]
        ident = uid()
        self.db.execute("INSERT INTO prefixes VALUES(?,?,?)",(ident,str(path),int(legacy)))
        return ident

    def identity(self, exe, wine=False, selected=None):
        exe = Path(exe).resolve(strict=True)
        if not exe.is_file():
            raise ValueError("Choose a regular file")
        sig = signature(exe)
        with self.write():
            if selected:
                row = self.db.execute("SELECT id,path FROM prefixes WHERE id=?", (selected,)).fetchone()
                if not row:
                    raise ValueError("Unknown Windows environment")
                self.checked(row["path"])
            else:
                row = None
                for parent in exe.parents:
                    row = self.db.execute("SELECT id,path FROM prefixes WHERE path=?", (str(parent),)).fetchone()
                    if row:
                        self.checked(row["path"])
                        break
            pref = row["id"] if row else None
            # A retired row belongs to its backup, not to the next install of the same file.
            matches = self.db.execute("SELECT * FROM applications WHERE status!='retired' AND (executable=? OR signature=?) ORDER BY executable=? DESC",
                                      (str(exe),sig,str(exe))).fetchall()
            for match in matches:
                if pref and pref != match["prefix"]:
                    continue
                if match["executable"] != str(exe) and Path(match["executable"]).exists():
                    continue
                self.checked(self.row(match["id"])["prefix_path"])
                self.db.execute("UPDATE applications SET executable=?,cwd=?,signature=? WHERE id=?",
                                (str(exe),str(exe.parent),sig,match["id"]))
                return match["id"]
            if not pref:
                key = hashlib.sha256(os.fsencode(exe)).hexdigest()
                legacy = self.data / "mosaic-shell" / ("windows-wine" if wine else "windows-proton") / key
                if legacy.exists():
                    pref = self.adopt(legacy, True)
                else:
                    pref = uid()
                    path = private(self.root / "prefixes" / pref)
                    self.db.execute("INSERT INTO prefixes VALUES(?,?,0)", (pref,str(path)))
            ident = uid()
            self.db.execute("INSERT INTO applications(id,prefix,executable,signature,name,cwd,runner) VALUES(?,?,?,?,?,?,?)",
                            (ident,pref,str(exe),sig,exe.stem,str(exe.parent),"wine-stable" if wine else "auto"))
        return ident

    def register(self, prefix, record, target):
        prefix = self.checked(prefix)
        if not target.resolve(strict=True).is_relative_to(prefix / "drive_c"):
            raise ValueError("Installed file is outside the registered C drive")
        pref = self.adopt(prefix, prefix.parent != self.root / "prefixes")
        app = self.identity(target,selected=pref)
        self.db.execute("""UPDATE applications SET name=?,version=?,publisher=?,icon=?,uninstall=?,size=?,
                         installed=coalesce(installed,unixepoch()),status='installed' WHERE id=?""",
                        (record.get("DisplayName") or target.stem,record.get("DisplayVersion",""),record.get("Publisher",""),
                         record.get("DisplayIcon",""),record.get("UninstallString",""),record.get("EstimatedSize"),app))
        from .retention import record as remember_owned
        remember_owned(self,app)
        return app

    def event(self,app,event):
        self.db.execute("INSERT INTO events(app,at,event) VALUES(?,unixepoch(),?)",(app,event))
        self.db.execute("DELETE FROM events WHERE seq < (SELECT max(seq)-2048 FROM events)")

    def status(self, app, state):
        self.db.execute("UPDATE applications SET status=? WHERE id=?",(state,app))
        self.event(app,state)

    def configure(self, app, config):
        self.db.execute("UPDATE applications SET previous=config,config=?,runner=? WHERE id=?",
                        (json.dumps(config,ensure_ascii=False),config["runner"],app))

    def rollback(self, app):
        self.db.execute("""UPDATE applications SET runner=coalesce(json_extract(previous,'$.runner'),'auto'),
                        config=previous,previous=NULL WHERE id=? AND previous IS NOT NULL""",(app,))
