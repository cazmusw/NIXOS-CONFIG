"""Display-only transformations. Unknown does not mean absent or installed."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
from contextlib import contextmanager

def tr(ru,en):
    lang=(os.environ.get("LANGUAGE") or os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "ru").lower()
    return en if lang.startswith("en") else ru

PAGE_SIZE, DEBOUNCE_MS = 24, 250
PAGES = (
    ("overview", "Обзор", "Overview", "view-grid-symbolic"),
    ("catalog", "Каталог", "Catalogue", "system-search-symbolic"),
    ("mine", "Мои приложения", "My applications", "application-x-executable-symbolic"),
    ("updates", "Обновления", "Updates", "software-update-available-symbolic"),
    ("sources", "Источники", "Sources", "network-server-symbolic"),
    ("groups", "Группы и роли", "Groups and roles", "folder-symbolic"),
    ("changes", "Изменения", "Changes", "document-edit-symbolic"),
    ("history", "История", "History", "document-open-recent-symbolic"),
    ("settings", "Настройки", "Settings", "preferences-system-symbolic"),
)
def navigation_layout(width, measured_rail):
    # The 760px design reserves 540px for page contents. A larger typeface
    # expands the rail (and its breakpoint) instead of breaking menu labels.
    rail=max(220,measured_rail)
    return rail,width<rail+540

STATES = {
    "queued_add": ("В очереди: добавление", "Queued: add"),
    "queued_remove": ("В очереди: удаление", "Queued: remove"),
    "queued_edit": ("В очереди: правка", "Queued: edit"),
    "module": ("Через модуль", "Provided by a module"),
    "external": ("Внешнее", "External"),
    "available": ("Доступно", "Available"), "saved": ("Сохранено в проекте", "Saved to project"),
    "needs_check": ("Требует проверки", "Needs verification"),
    "different": ("Версии отличаются", "Versions differ"), "installed": ("Установлено", "Installed"),
}

def status_key(declared, drafted, active, provenance, active_version=None, project_version=None, changed=False):
    if declared != drafted:
        return "queued_add" if drafted else "queued_remove"
    if changed:
        return "queued_edit"
    if provenance in {"external", "desktop", "profile"}:
        return "external"
    if provenance == "module":
        return "module"
    if active is True and declared and active_version and project_version:
        return "installed" if active_version == project_version else "different"
    if active is False:
        return "saved" if declared else "available"
    return "needs_check"

def lock_inputs(lock):
    nodes = lock.get("nodes", {})
    inputs = nodes.get(lock.get("root", "root"), {}).get("inputs", {})
    return {name:nodes[node].get("locked",{}) for name,node in inputs.items()
            if isinstance(node,str) and node in nodes}

def channels(lock):
    names = {"nixpkgs":"stable", "nixpkgs-unstable":"unstable"}
    return tuple(names.get(key,key) for key,node in lock_inputs(lock).items()
                 if key in names or node.get("repo")=="nixpkgs")

def catalogue_records(doc,attribute):
    packs=doc.get("packages",{})
    if not isinstance(packs,dict):return []
    found=[("packages",k) for k,v in packs.items() if isinstance(v,dict) and v.get("attribute",k)==attribute]
    if attribute not in packs and attribute in doc.get("choices",{}):
        found.append(("choices",attribute))
    return sorted(found)


def records(doc):
    for section in ("packages","choices","local"):
        items=doc.get(section,{})
        if isinstance(items,dict):
            yield from ((section,k,v) for k,v in sorted(items.items()))
    for v in (doc.get("appImages",[]) if isinstance(doc.get("appImages",[]),list) else []):
        if isinstance(v,dict) and isinstance(v.get("name"),str):
            yield "appImages",v["name"],v
    for s in ("editor","shell","libraries","modules","desktopModules","updater","runtime"):
        if s in doc:
            value=doc[s]
            key=(value.get("name","idea" if s=="editor" else "mosaic-shell-tools") if isinstance(value,dict) and s in ("editor","shell") else {"runtime":"proton-wineland","updater":"mosaic-updater"}.get(s,s))
            yield s,key,value

def pretty(obj):
    from project_storage import encode
    return encode(obj)

class DraftStore:
    """Private crash recovery journal, independent of the working copy."""
    def __init__(self, project, base=None):
        state=Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")
        self.base=Path(base) if base is not None else state/"mosaic-applications"/"drafts"
        key=hashlib.sha256(os.fsencode(Path(project).resolve())).hexdigest()
        self.path=self.base/(key+".json")
        self.project=Path(project).resolve()
    @contextmanager
    def _dir(self,create=False):
        if not self.base.is_absolute() or ".." in self.base.parts or self.base.resolve().is_relative_to(self.project):
            raise ValueError("Unsafe draft directory")
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC|os.O_NOFOLLOW
        fd=os.open("/",flags)
        try:
            for part in self.base.parts[1:]:
                try:child=os.open(part,flags,dir_fd=fd)
                except FileNotFoundError:
                    if not create:raise
                    try:os.mkdir(part,0o700,dir_fd=fd)
                    except FileExistsError:pass
                    child=os.open(part,flags,dir_fd=fd)
                os.close(fd);fd=child
            st=os.fstat(fd)
            if st.st_uid!=os.geteuid() or st.st_mode&0o077:
                raise ValueError("Draft directory must be private")
            yield fd
        finally:os.close(fd)
    def read(self):
        try:
            with self._dir() as fd:
                f=os.open(self.path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
                with os.fdopen(f,"rb") as stream:
                    st=os.fstat(f); limit=8*1024*1024
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.geteuid() or st.st_mode&0o077 or st.st_size>limit:
                        raise ValueError("Invalid saved draft")
                    raw=stream.read(limit+1)
                    if len(raw)>limit:raise ValueError("Draft exceeds size limit")
                    return raw
        except FileNotFoundError:return None
    def write(self,data):
        if len(data)>8*1024*1024:raise ValueError("Draft exceeds size limit")
        with self._dir(True) as fd:
            tmp=".draft-"+secrets.token_hex(16)
            f=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=fd)
            try:
                with os.fdopen(f,"wb") as stream:
                    stream.write(data);stream.flush();os.fsync(stream.fileno())
                os.replace(tmp,self.path.name,src_dir_fd=fd,dst_dir_fd=fd);os.fsync(fd)
            finally:
                try:os.unlink(tmp,dir_fd=fd)
                except FileNotFoundError:pass
    def clear(self):
        try:
            with self._dir() as fd:os.unlink(self.path.name,dir_fd=fd);os.fsync(fd)
        except FileNotFoundError:pass
