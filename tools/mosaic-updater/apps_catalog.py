"""Read-only, revision-aware Mosaic catalogue. Call blocking operations off GTK's thread."""
from collections import OrderedDict
from hashlib import sha256
import json
import os
import stat
from contextlib import contextmanager
from pathlib import Path
import re
from threading import BoundedSemaphore, RLock

import backend
import native_runtime

PAGE = 24
FORMAT = 1
SEARCH_DELAY_MS = 250
# All catalogue windows share the bound. There are no subprocesses per package.
_SLOTS = BoundedSemaphore(2)
_ATTR = backend.PACKAGE_NAME
_SOURCE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,80}")
_STORE = re.compile(r"/nix/store/[0123456789abcdfghijklmnpqrsvwxyz]{32}-[^/\n]+")
_UNSET = object()


def _attribute(text):
    if not isinstance(text, str) or len(text) > 512 or not _ATTR.fullmatch(text):
        raise ValueError("Недопустимый атрибут пакета.")
    return text


def _source(text):
    if not isinstance(text, str) or not _SOURCE.fullmatch(text):
        raise ValueError("Недопустимое имя источника.")
    return text


def _eval_clean(root, output, expr=None):
    """Only for the private, allowlisted snapshot yielded by source_snapshot."""
    cmd = ["nice", "-n", "15", *backend.NIX, *backend.READ_ONLY_NIX_OPTIONS, "eval", "--no-update-lock-file",
           "--no-write-lock-file", "--json", "path:.#" + output]
    if expr is not None:
        cmd.extend(["--apply",expr])
    try:
        return json.loads(backend.command(*cmd, cwd=root))
    except backend.subprocess.TimeoutExpired:
        raise RuntimeError("nix: истекло время вычисления каталога.") from None
    except (OSError,ValueError,RuntimeError,backend.subprocess.SubprocessError):
        raise RuntimeError("nix: не удалось вычислить закреплённый каталог. Проверьте проект и доступ к источникам.") from None


@contextmanager
def source_snapshot(root):
    # Missing trusted input list is a blocker, not a reason to expose a checkout
    # (including private files) to Nix Store.
    try:
        from project_transaction import source_snapshot as controlled, TransactionError
    except ImportError:
        raise RuntimeError("Недоступен проверенный механизм снимка проекта.") from None
    try:
        with controlled(root) as clean:
            yield clean
    except TransactionError:
        raise RuntimeError("Снимок отклонён: проверьте состав и права файлов проекта.") from None



def _eval(root,output,expr=None):
    with source_snapshot(root) as clean:
        return _eval_clean(clean,output,expr)


def context(root):
    return _eval(root, "mosaicApplications", "x: { inherit (x) system channels; }")


def source_eval(root, source, prefix="", packages=None, details=False):
    # No raw user strings enter Nix: allowlisted attribute tokens encoded as literals.
    args = ["source = " + json.dumps(_source(source)) + ";"]
    if prefix:
        args.append("prefix = " + json.dumps(_attribute(prefix)) + ";")
    if packages is not None:
        if len(packages) > PAGE:
            raise ValueError("Слишком большая страница.")
        attrs = " ".join(json.dumps(_attribute(n)) for n in packages)
        args.append("packages = [ " + attrs + " ];")
    if details:
        args.append("details = true;")
    return _eval(root, "mosaicPackageSearch", "search: search { " + " ".join(args) + " }")


def project_input(root, name):
    """Bounded read of named inputs only; no link traversal, devices, or FIFOs."""
    if name not in ("flake.nix","flake.lock",backend.SOURCES,backend.SETTINGS,"tools/mosaic-updater/packages.nix"):
        raise ValueError("Неизвестный файл проекта.")
    path=Path(root).absolute()/name
    if ".." in path.parts:
        raise ValueError("Неканонический путь проекта.")
    import native_storage
    if native_storage.enabled():
        # Share the installed descriptor-bound, bounded reader with ProjectModel.
        # The exact named allowlist above still defines all accessible inputs.
        from project_storage import read_at
        # Preserve FileNotFoundError for an optional missing input; Catalog's
        # identity distinguishes absence from permission/race/native failures.
        parent=native_storage.open_directory(path.parent)
        try:
            return read_at(parent,path.name)[0]
        finally:
            os.close(parent)
    flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC
    fd=os.open("/",flags|os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child=os.open(part,flags|os.O_DIRECTORY,dir_fd=fd)
            os.close(fd)
            fd=child
        with os.fdopen(os.open(path.name,flags|os.O_NONBLOCK,dir_fd=fd),"rb") as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Нужен обычный файл проекта.")
            raw=stream.read(8*1024*1024+1)
            after=os.fstat(stream.fileno())
            if (info.st_size,info.st_ctime_ns)!=(after.st_size,after.st_ctime_ns):
                raise ValueError("Файл изменился во время чтения.")
    finally:
        os.close(fd)
    if len(raw)>8*1024*1024:
        raise ValueError("Слишком большой файл конфигурации.")
    return raw


class _Stale(Exception):
    pass


class Catalog:
    """Issue a ticket on each edit, then call page in a worker. None means discard."""
    def __init__(self, root, read_context=context, evaluate=source_eval):
        self.root = Path(root)
        self._read = read_context
        self._eval = evaluate
        self._guard = RLock()
        self._serial = 0
        self._context = None
        self._cache = OrderedDict()

    def _identity(self):
        names = ("flake.nix", "flake.lock", backend.SOURCES, "tools/mosaic-updater/packages.nix")
        result=[]
        for name in names:
            try:
                result.append(sha256(project_input(self.root,name)).hexdigest())
            except FileNotFoundError:
                result.append(None)
        return tuple(result)

    def begin(self, query, source=None):
        with self._guard:
            self._serial += 1
            return self._serial, query.strip().removeprefix("pkgs."), source

    def current(self, ticket):
        with self._guard:
            return ticket[0] == self._serial

    def _valid(self, ticket):
        if ticket is not None and not self.current(ticket):
            raise _Stale()

    def _ctx(self, signature, ticket=None):
        with self._guard:
            ctx = self._context
        if ctx and ctx[0] == signature:
            return ctx[1]
        with _SLOTS:
            self._valid(ticket)
            cur = self._read(self.root)
        if not isinstance(cur.get("system"), str) or not isinstance(cur.get("channels"), dict):
            raise ValueError("Отсутствуют сведения о каналах.")
        with self._guard:
            self._context = (signature,cur)
        return cur

    def _fetch(self, signature, ctx, src, prefix="", packages=None, details=False, ticket=None):
        pin = ctx["channels"].get(src)
        if not pin or not isinstance(pin.get("revision"), str) or not pin["revision"]:
            raise ValueError("Источник отсутствует или не закреплён.")
        # Names depend only on source. Package pages also contain local group/protection flags.
        flavor = signature[2] if packages is not None else None
        key = (FORMAT,ctx["system"],src,pin["revision"],signature[0],signature[3],flavor,
               prefix,packages,details)
        with self._guard:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        with _SLOTS:
            self._valid(ticket)
            result = self._eval(self.root, _source(src), prefix=prefix, packages=packages, details=details)
        self._valid(ticket)
        if signature != self._identity():
            raise _Stale()
        with self._guard:
            self._cache[key] = result
            if len(self._cache) > 48:
                self._cache.popitem(last=False)
        return result

    def page(self, ticket, offset=0, limit=PAGE):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= PAGE:
            raise ValueError("Недопустимые параметры страницы.")
        try:
            self._valid(ticket)
            _, query, selected = ticket
            if not query:
                return dict(rows=[],next_offset=None)
            prefix, _, term = _attribute(query).rpartition(".")
            sig = self._identity()
            ctx = self._ctx(sig, ticket)
            sources = [selected] if selected is not None else sorted(ctx["channels"])
            name_groups = [self._fetch(sig, ctx, src, prefix=prefix, ticket=ticket) for src in sources]
            if native_runtime.ENGINE is not None:
                page = native_runtime.evaluate("rank", prefix=prefix, term=term, offset=offset,
                                               limit=limit, names=name_groups)
                attrs, next_offset = tuple(page["attributes"]), page["next_offset"]
            else:
                names = {n for group in name_groups for n in group if isinstance(n,str)
                         and "." not in n and _ATTR.fullmatch(n) and term.casefold() in n.casefold()}
                term = term.casefold()
                ordered = sorted(names, key=lambda n: (n.casefold()!=term, not n.casefold().startswith(term),
                                                       len(n),n.casefold(),n))
                attrs = tuple((prefix+"." if prefix else "") + n for n in ordered[offset:offset+limit])
                next_offset = offset+limit if len(ordered)>offset+limit else None
            data = {s:self._fetch(sig,ctx,s,packages=attrs,ticket=ticket) for s in sources} if attrs else {}
            rows = []
            for n in attrs:
                info = {s:data[s].get(n,{}) for s in sources}
                versions = {s:i.get("version","") for s,i in info.items()}
                available = [s for s,i in info.items() if i.get("available",bool(versions[s]))]
                rows.append(dict(attribute=n, versions=versions,
                                 preferred="stable" if "stable" in available else next(iter(available),None),
                                 protected=any(i.get("protected",False) for i in info.values()),
                                 grouped=any(i.get("grouped",False) for i in info.values()),
                                 unavailable={s:i.get("reason") for s,i in info.items() if s not in available}))
            self._valid(ticket)
            if sig != self._identity():
                raise _Stale()
            return dict(rows=rows,next_offset=next_offset)
        except _Stale:
            return None

    def card(self, attribute, source):
        attr = _attribute(attribute)
        sig = self._identity()
        try:
            infos = self._fetch(sig,self._ctx(sig),_source(source),packages=(attr,),details=True)
            if sig != self._identity():
                raise _Stale()
            return dict(infos[attr], attribute=attr,source=source,outPath=infos[attr].get("storePath",infos[attr].get("outPath")))
        except _Stale:
            raise ValueError("Источники изменились. Откройте карточку ещё раз.") from None


def _entries(doc):
    records = {}
    if not isinstance(doc,dict):
        return records
    if doc and all(isinstance(v,str) and v in ("stable","unstable") for v in doc.values()):
        doc = {"choices": doc}
    for sec in ("packages","choices","local"):
        obj = doc.get(sec,{})
        if isinstance(obj,dict):
            for key, entry in obj.items():
                records[(sec,key)] = entry
    for app in doc.get("appImages",[]) if isinstance(doc.get("appImages"),list) else []:
        if isinstance(app,dict) and isinstance(app.get("name"),str):
            records["appImages",app["name"]] = app
    for sec,key in (("editor","idea"),("shell","mosaic-shell-tools")):
        entry=doc.get(sec)
        if isinstance(entry,dict):
            records[sec,entry.get("name",key)] = entry
    return records


def _projection(data):
    records={}
    for section in ("packages","local","appImages"):
        group=data.get(section,{})
        if isinstance(group,dict):
            for key,entry in group.items():
                if isinstance(entry,dict):
                    records[entry.get("section",section),key]=entry
    for section,key in (("editor","idea"),("shell","mosaic-shell-tools")):
        entry=data.get(section)
        if isinstance(entry,dict):
            records[section,entry.get("key",key)]=entry
    return records


def _native_inventory_inputs(saved,draft):
    # The editor owns lossless objects, including Decimal and unknown keys.
    # Rust needs only display identifiers and one dirty bit per entry, never
    # a copy of arbitrary future project metadata. Using the source tree's
    # exact equality also preserves legacy bool/integer and Decimal semantics.
    baseline,proposed=_entries(saved),_entries(draft)
    changed=[(section,key) for section,key in baseline.keys()|proposed.keys()
             if baseline.get((section,key),_UNSET)!=proposed.get((section,key),_UNSET) or
             section=="packages" and baseline.get(("choices",key))!=proposed.get(("choices",key))]
    def project(records):
        doc={}
        for (section,key),value in records.items():
            short=({k:value[k] for k in ("source","attribute") if k in value}
                   if isinstance(value,dict) else value)
            if section in ("editor","shell"):
                short["name"]=key
                doc[section]=short
            elif section=="appImages":
                short["name"]=key
                doc.setdefault(section,[]).append(short)
            else:
                doc.setdefault(section,{})[key]=short
        return doc
    return project(baseline),project(proposed),sorted(changed)


def inventory_rows(saved,draft,desired,active,refs,desktops=(),profiles=(),module_refs=None):
    """Rows are keyed by section+key; titles/executable names are never authority."""
    if native_runtime.ENGINE is not None:
        saved,draft,changed=_native_inventory_inputs(saved,draft)
        return native_runtime.evaluate("inventory", saved=saved, draft=draft, changed_entries=changed, desired=desired, active=active,
            refs=sorted(refs) if refs is not None else None, desktops=list(desktops), profiles=list(profiles),
            module_refs=sorted(module_refs) if module_refs is not None else None)
    baseline, proposed = _entries(saved), _entries(draft)
    resolved, live = _projection(desired), _projection(active)
    rows = []
    matched = set()
    for section,key in sorted(baseline.keys()|proposed.keys()):
        b = baseline.get((section,key),_UNSET)
        d = proposed.get((section,key),_UNSET)
        entry = d if d is not _UNSET else b
        entry = entry if isinstance(entry,dict) else {"source":entry}
        active_row = live.get((section,key),{})
        resolved_row = resolved.get((section,key),{})
        if section=="choices":
            if not active_row and live.get(("packages",key),{}).get("selectedByChoice"):
                active_row=live["packages",key]
            if not resolved_row and resolved.get(("packages",key),{}).get("selectedByChoice"):
                resolved_row=resolved["packages",key]
        # A choice is a selector for the underlying package, never a separate executable.
        projected = (resolved_row if resolved_row.get("section")==section or
                     (section=="choices" and resolved_row.get("selectedByChoice")) else {})
        attr = entry.get("attribute",projected.get("attribute",key))
        expected_section = projected.get("section",section)
        recorded_path = active_row.get("storePath",active_row.get("outPath"))
        id_ok = bool(active_row and active_row.get("section")==expected_section
                     and active_row.get("attribute")==attr and active_row.get("source"))
        path_ok = id_ok and isinstance(recorded_path,str) and _STORE.fullmatch(recorded_path)
        direct = bool(path_ok and refs is not None and recorded_path in refs
                      and active_row.get("inSystemProfile") is True)
        bindings = active_row.get("moduleBindings") or []
        module = bool(path_ok and bindings and active_row.get("inActiveComposition") is True
                      and module_refs is not None and recorded_path in module_refs)
        verified = direct or module
        installed = True if verified else (False if id_ok and active_row.get("inActiveComposition") is False else None)
        # A matching active-generation row carries its own source/version, NOT the draft's.
        ids = sorted({x["id"] for x in desktops if verified and x.get("outPath")==recorded_path and x.get("id")})
        matched.update(ids)
        rows.append(dict(section=section,key=key,attribute=attr,source=entry.get("source",projected.get("source")),
                         declared=b is not _UNSET,drafted=(b!=d or (section=="packages" and baseline.get(("choices",key))!=proposed.get(("choices",key)))),present_in_draft=d is not _UNSET,
                         active=installed,provenance="active-generation" if direct else "module" if module else "unverified",
                         module_bindings=bindings if module else [],
                         active_source=active_row.get("source") if verified else None,
                         version=active_row.get("desiredVersion") if verified else None,
                         configured_version=projected.get("desiredVersion"),
                         source_changed=bool(verified and projected and active_row.get("source")!=projected.get("source")),
                         editable=True, desktop_ids=ids))
    # Other identities are read-only; active manifest rows can belong to a different project.
    known = {(r["section"],r["key"]) for r in rows}
    for (sec,key),entry in live.items():
        if (sec,key) in known:
            continue
        path = entry.get("storePath",entry.get("outPath"))
        if not isinstance(path,str) or not _STORE.fullmatch(path) or not refs or path not in refs or entry.get("inSystemProfile") is not True:
            continue
        ids = sorted({x["id"] for x in desktops if x.get("outPath")==path and x.get("id")})
        matched.update(ids)
        rows.append(dict(section="system",key=key,attribute=entry.get("attribute"),source=entry.get("source"),
                         declared=False,drafted=False,active=True,provenance="system-profile",
                         version=entry.get("desiredVersion"),editable=False,desktop_ids=ids))
    for app in desktops:
        ident = app.get("id")
        if not ident or ident in matched:
            continue
        rows.append(dict(section="external",key=ident,attribute=None,source=app.get("source"),
                         declared=False,drafted=False,active=None,provenance="external-desktop",
                         version=None,editable=False,desktop_ids=[ident],title=app.get("title",ident)))
        matched.add(ident)
    for profile in profiles:
        rows.append(dict(section="user-profile",key=profile["id"],attribute=None,source=profile.get("source"),
                         declared=False,drafted=False,active=None,provenance="user-profile",
                         version=None,editable=False,desktop_ids=[]))
    return rows


def desktop_entries():
    # A launcher belongs to an output only when its own immutable file does.
    # An Exec name, similar title, or PATH resolution is not sufficient evidence.
    try:
        from gi.repository import Gio
        rows=[]
        for item in Gio.AppInfo.get_all():
            ident=item.get_id()
            if not ident or not item.should_show():
                continue
            name=getattr(item,"get_filename",lambda:None)()
            path=None
            if name:
                try:
                    parts=Path(name).resolve(strict=True).parts
                    if len(parts)>3 and parts[:3]==("/","nix","store"):
                        candidate="/nix/store/"+parts[3]
                        if _STORE.fullmatch(candidate):
                            path=candidate
                except (OSError, RuntimeError):
                    pass
            rows.append(dict(id=ident,title=item.get_display_name(),outPath=path))
        return rows
    except (ImportError, ValueError, OSError):
        return []


def user_profiles():
    try:
        data=json.loads(backend.command(*backend.NIX,"profile","list","--json",timeout=10))["elements"]
        items=data.items() if isinstance(data,dict) else enumerate(data)
        return [{"id":str(k),"source":"nix profile"} for k,v in items if v.get("active",True)]
    except (KeyError, AttributeError, OSError, ValueError, RuntimeError,backend.subprocess.SubprocessError):
        return []


def inventory(root, saved, draft, desktops=None, profiles=None):
    diagnostic=""
    try:
        desired = _eval(root,"mosaicApplications",'app: builtins.intersectAttrs { packages=null; local=null; appImages=null; editor=null; shell=null; } app')
    except (OSError, ValueError,RuntimeError,backend.subprocess.SubprocessError):
        desired,diagnostic={},"nix: сведения проекта не удалось проверить."
    active, refs, module_refs = {}, None, None
    try:
        # Resolve once: avoid combining an old /etc catalogue with a new /run/current-system.
        generation = Path("/run/current-system").resolve(strict=True)
        if not _STORE.fullmatch(str(generation)):
            raise ValueError("Неизвестный путь поколения.")
        active = json.loads((generation/"etc/mosaic-updater/provenance.json").read_bytes())
        refs = set(backend.command("nix-store","--query","--references",str((generation/"sw").resolve(strict=True)),
                                    timeout=20).splitlines())
        # Module settings (fonts, drivers, etc.) need not enter /sw. Only corroborate
        # exact output paths declared in the active manifest, not similar package names.
        bound = {row.get("storePath") for row in _projection(active).values()
                 if row.get("moduleBindings") and row.get("inActiveComposition") is True}
        if bound:
            try:
                lines = backend.command("nix-store","--query","--requisites",str(generation),timeout=20).splitlines()
                module_refs=bound.intersection(lines)
            except (OSError,ValueError,RuntimeError,backend.subprocess.SubprocessError):
                module_refs=None
        if Path("/run/current-system").resolve()!=generation:
            active, refs, module_refs = {}, None, None
    except (OSError,ValueError,RuntimeError,TimeoutError,backend.subprocess.TimeoutExpired):
        active, refs, module_refs = {}, None, None
    rows=inventory_rows(saved,draft,desired,active,refs,
                        desktop_entries() if desktops is None else desktops,
                        user_profiles() if profiles is None else profiles, module_refs)
    if diagnostic:
        for row in rows:
            row["diagnostic"]=diagnostic
    return rows
