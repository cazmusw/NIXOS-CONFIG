"""Read-only Mosaic update checks. Changes are proposals, never writes to the project."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from threading import Lock

import backend
import native_runtime
from apps_catalog import _eval, _eval_clean, context, _source, _projection, project_input, source_snapshot

_REV = re.compile(r"[0-9a-f]{40}")
_NAR = re.compile(r"sha256-[A-Za-z0-9+/]{43}=")
_DIGEST = re.compile(r"(?:[a-fA-F0-9]{64}|sha256-[A-Za-z0-9+/]{43}=)")
_ALLOWED = frozenset(("flake.lock",backend.SOURCES,backend.SETTINGS))


class PreviewError(ValueError):
    """A fixed diagnostic safe for display (not a raw process or HTTP error)."""


class Unavailable(PreviewError):
    """No known provider or verifiable pin for this item."""


def _unique(items):
    result = {}
    for k,v in items:
        if k in result:
            raise PreviewError("Повторяющийся ключ JSON.")
        result[k]=v
    return result


def _read(root,name):
    if name not in _ALLOWED:
        raise PreviewError("Неизвестный файл проекта.")
    raw=project_input(root,name)
    if name==backend.SOURCES:
        # The producing preview and the consuming editor must see *the same*
        # typed manifest. Unknown decimal extensions may not round-trip via float.
        from project_storage import decode
        doc=decode(raw)
    else:
        doc=json.loads(raw,object_pairs_hook=_unique)
    if not isinstance(doc,dict):
        raise PreviewError(f"Ожидался объект в {name}.")
    return doc,sha256(raw).hexdigest()


def _proposal(file,path,before,after,hash_):
    return dict(file=file,path=list(path),before=deepcopy(before),after=deepcopy(after),baseline_sha256=hash_)


def _node(lock, name):
    nodes=lock["nodes"]
    ref=nodes[lock["root"]]["inputs"].get(name)
    if not isinstance(ref,str):
        raise Unavailable("Вход отсутствует или следует за другим входом; независимое обновление не определено.")
    return nodes[ref]


def _pinned(node):
    pin=node.get("locked",{})
    if not _REV.fullmatch(pin.get("rev","")) or not _NAR.fullmatch(pin.get("narHash","")):
        raise Unavailable("В источнике нет полной ревизии и narHash.")
    return pin


def _packages(root):
    manifest = _eval_clean(root, "mosaicApplications",
        "app: builtins.intersectAttrs { packages=null; local=null; appImages=null; editor=null; shell=null; } app")
    rows = {(k if sec=="packages" else sec+":"+k): entry for (sec,k),entry in _projection(manifest).items()}
    # Include direct packages supplied by modules, even when they have no manifest key.
    profile = _eval_clean(root, "nixosConfigurations.nixos.config.environment.systemPackages",
        "ps: map (p: { name=p.pname or p.name; storePath=p.outPath; version=p.version or null; }) ps")
    for item in profile:
        record=rows.setdefault("system:"+item["name"], {"storePath":[], "desiredVersion":[]})
        record["storePath"].append(item["storePath"])
        if item.get("version") is not None:
            record["desiredVersion"].append(item["version"])
    for key in rows:
        if key.startswith("system:"):
            for field in ("storePath","desiredVersion"):
                rows[key][field]=sorted(set(rows[key][field]))
    return rows


def _current_version(entry):
    return entry.get("expectedVersion") or entry.get("version") or ""


def _release_target(doc,name):
    if name=="idea" and isinstance(doc.get("editor"),dict):
        return ("editor",),doc["editor"]
    if isinstance(doc.get("appImages"),list):
        items=[x for x in doc["appImages"] if isinstance(x,dict) and x.get("name")==name]
        if len(items)>1:
            raise PreviewError("Имя AppImage не уникально.")
        if items:
            return ("appImages",name),items[0]
    entry=doc.get("packages",{}).get(name,{})
    if entry:
        if name in backend.REPOSITORIES:
            repo=backend.REPOSITORIES[name]
            expected_templates={
                "xpipe":"https://github.com/xpipe-io/xpipe/releases/download/{version}/xpipe-portable-linux-x86_64.tar.gz",
                "proton-ge-bin":"https://github.com/GloriousEggroll/proton-ge-custom/releases/download/{version}/{toolName}.tar.gz"}
            if (entry.get("repo",repo)!=repo or (name in expected_templates and
                    entry.get("urlTemplate", expected_templates[name])!=expected_templates[name])):
                raise Unavailable("Рецепт указывает другой источник; автоматический релиз не предлагается.")
        if name=="labwc" and isinstance(entry.get("release"),dict):
            return ("packages",name,"release"),entry["release"]
        if name in ("xpipe","proton-ge-bin") and "archiveHash" in entry:
            return ("packages",name),entry
    return None,None


def _affected(old,new):
    if native_runtime.ENGINE is not None:
        return native_runtime.evaluate("affected",old=old,new=new)
    keys=("storePath","desiredVersion","source","inSystemProfile")
    return [dict(key=name,before={k:old.get(name,{}).get(k) for k in keys},
                 after={k:new.get(name,{}).get(k) for k in keys})
            for name in sorted(old.keys()|new.keys())
            if any(old.get(name,{}).get(k)!=new.get(name,{}).get(k) for k in keys)]


class Updates:
    def __init__(self,root):
        self.root=Path(root)
        self._lock=Lock()
        self._last={}
        self._generation={}

    def _checked(self,key,method):
        with self._lock:
            seq=self._generation.get(key,0)+1
            self._generation[key]=seq
        try:
            result=method()
            failure=None
        except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError,backend.subprocess.SubprocessError) as err:
            failure=err
            result={}
        now=datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            prev=self._last.get(key,{})
            record=dict(status="error",current=None,latest=None,checked_at=now,last_success=None,
                        error="",changes=[],affected=[],kind=key[0],target=key[1])
            if failure is not None:
                record.update(status="unavailable" if isinstance(failure,Unavailable) else "error",
                              current=prev.get("current"),latest=prev.get("latest"),
                              last_success=prev.get("last_success"),error=(str(failure) if isinstance(failure,PreviewError) else "Проверка не удалась. Проверьте доступность источника, Nix и формат проекта."))
            else:
                record.update(result,last_success=now)
            if seq!=self._generation[key]:
                return dict(record,status="stale",changes=[])
            if failure is None:
                self._last[key]=deepcopy(record)
            return record

    def check_release(self,name):
        return self._checked(("release",name),lambda:self._release(name))

    def _release(self,name):
        if name not in backend.REPOSITORIES and name!="idea":
            raise Unavailable("Для этой сборки нет проверенного источника отдельных релизов.")
        doc,md=_read(self.root,backend.SOURCES)
        path,before=_release_target(doc,name)
        if path is None:
            # Wineland is still read by versions/windows-runners.nix. The legacy updater
            # otherwise applies only to original flat-choice manifests, never a removed app.
            if name!="proton-wineland" and any(k in doc for k in ("packages","editor","appImages","shell","choices")):
                raise Unavailable("В проекте нет отдельного поддерживаемого закрепления.")
            file=backend.SETTINGS
            updates,digest=_read(self.root,file)
            before=updates.get(name,{})
            current=_eval(self.root,"mosaicUpdaterCatalog").get(name,{}).get("version","")
            path=(name,)
        else:
            file,digest=backend.SOURCES,md
            current=_current_version(before)
        if not current:
            raise Unavailable("Текущая версия неизвестна.")
        release=backend.upstream(name)
        if not release or not release.version:
            raise Unavailable("Источник не сообщил версию.")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9+._-]{0,80}",release.version):
            raise PreviewError("Некорректная версия релиза.")
        # Provider naming schemes differ. Report an unorderable change as such rather
        # than declaring a new suffix an upgrade (e.g. preview -> LTS).
        if native_runtime.ENGINE is not None:
            status=native_runtime.evaluate("release_status", current=current, latest=release.version)
        else:
            version = re.compile(r"([A-Za-z-]*)([0-9]+(?:[.-][0-9]+)*)")
            r,c=version.fullmatch(release.version),version.fullmatch(current)
            status="same" if release.version==current else "changed"
            if status!="same" and r and c and r[1]==c[1]:
                latest_key=tuple(map(int,re.split(r"[.-]",r[2])))
                current_key=tuple(map(int,re.split(r"[.-]",c[2])))
                status="update" if latest_key>current_key else "downgrade" if latest_key<current_key else "changed"
        changes=[]
        if status!="same":
            pin=backend.pin(name,release)
            if not any(_DIGEST.fullmatch(v) for k,v in pin.items() if k in ("hash","archiveHash","sha256") and isinstance(v,str)):
                raise PreviewError("Не удалось проверить хеш требуемого типа.")
            after={**before,**pin}
            if "url" in before:
                after["url"]=release.url
            if file==backend.SETTINGS and name not in updates:
                # Root replacement expresses an absent key without confusing it with JSON null.
                changes=[_proposal(file,(),updates,{**updates,name:after},digest)]
            else:
                changes=[_proposal(file,path,before,after,digest)]
        if _read(self.root,file)[1]!=digest or _read(self.root,backend.SOURCES)[1]!=md:
            raise PreviewError("Исходный проект изменился во время проверки.")
        return dict(status=status,current=current,latest=release.version,changes=changes,
                    affected=[dict(key=name)],url=release.url)

    def check_channel(self,name):
        return self._checked(("channel",name),lambda:self._input(name,False))

    def check_shell(self):
        return self._checked(("shell","vibeshell"),lambda:self._input("vibeshell",True))

    def _input(self,name,shell):
        original,ld=_read(self.root,"flake.lock")
        manifest,md=_read(self.root,backend.SOURCES)
        if shell:
            inp="vibeshell"
        else:
            channels=context(self.root)["channels"]
            matches=[(key,v) for key,v in channels.items() if name in (key,v["input"])]
            if len(matches)!=1:
                raise Unavailable("Это не независимый канал пакетов.")
            inp=matches[0][1]["input"]
        _source(inp)
        node=_node(original,inp)
        before=_pinned(node)
        shell_entry=manifest.get("shell")
        if shell:
            original_spec=node["original"]
            if original_spec.get("type")!="github" or not original_spec.get("ref"):
                raise Unavailable("Нужен явно закреплённый репозиторий и ветка оболочки.")
            if shell_entry is not None:
                repo=original_spec["owner"]+"/"+original_spec["repo"]
                if (shell_entry.get("repo") not in (repo,"github:"+repo,"https://github.com/"+repo)
                    or original_spec["ref"]!=shell_entry.get("ref") or
                    any(before[k]!=shell_entry.get(k) for k in ("rev","narHash"))):
                    raise PreviewError("Ветка, репозиторий или закрепление shell не совпадает с flake.lock.")
        with source_snapshot(self.root) as staged:
            if _read(staged,"flake.lock")[1]!=ld or _read(staged,backend.SOURCES)[1]!=md:
                raise PreviewError("Проект изменился во время подготовки.")
            old={} if shell else _packages(staged)
            backend.update_inputs(staged,inp)
            from project_transaction import verify_lock_sources, TransactionError
            try:
                verify_lock_sources(staged)
            except TransactionError:
                raise PreviewError("Новый lock содержит неподдерживаемый или незакреплённый источник.") from None
            candidate,_=_read(staged,"flake.lock")
            target=_node(candidate,inp)
            if target.get("original")!=node.get("original"):
                raise PreviewError("Источник входа неожиданно изменился.")
            updated=_pinned(target)
            old_inputs=original["nodes"][original["root"]]["inputs"]
            new_inputs=candidate["nodes"][candidate["root"]]["inputs"]
            if old_inputs.keys()!=new_inputs.keys():
                raise PreviewError("Изменился список несвязанных входов.")
            for key,ref in old_inputs.items():
                if key!=inp and isinstance(ref,str) and _node(original,key).get("locked")!=_node(candidate,key).get("locked"):
                    raise PreviewError("Изменился несвязанный вход: "+key)
            new={} if shell else _packages(staged)
        if _read(self.root,"flake.lock")[1]!=ld or _read(self.root,backend.SOURCES)[1]!=md:
            raise PreviewError("Проект изменился во время проверки. Повторите сравнение.")
        changes=[_proposal("flake.lock",(),original,candidate,ld)] if original!=candidate else []
        if shell and shell_entry is not None and any(before[k]!=updated[k] for k in ("rev","narHash")):
            after={**shell_entry,**{k:updated[k] for k in ("rev","narHash")}}
            changes.append(_proposal(backend.SOURCES,("shell",),shell_entry,after,md))
        return dict(status="changed" if changes else "same",current=before["rev"],latest=updated["rev"],
                    narHash=updated["narHash"],changes=changes,affected=_affected(old,new),
                    note=("Требуется сборка оболочки с текущими патчами перед активацией." if shell else
                          "Обновляется весь вход; перечислены изменившиеся записи проекта и прямые системные пакеты, не все транзитивные зависимости."))
