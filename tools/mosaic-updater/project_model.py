"""Lossless manifest editing without Nix evaluation, network access or system changes."""
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path

from project_storage import (ConflictError, MAX_BYTES, ModelError, _MISSING as ABSENT,
                             as_bytes, decode, digest, encode, locked_directory,
                             read, read_at, read_relative, replace_at)
from project_validation import (PKG, ROOT, SECTIONS, TYPES, choice_protected, diagnostics, incomplete_structured, legacy, protected, safe_key,
                                safe_label)

CHANNELS = ("stable","unstable")
FIELDS = frozenset({"source","group","attribute","expectedVersion","role","priority","order",
                    "mimeTypes","requires","program","title"})
RELEASE = {
    "appImages": {"version","sha256","category","title","urlTemplate"},
    "editor": {"version","sha256","category","title","buildNumber","mimeTypes","urlTemplate"},
    "shell": {"repo","ref","rev","narHash","package"},
}
REASONS = {"add":"Добавление","remove":"Удаление записи","fields":"Настройка",
           "choice":"Выбор канала","reset_choice":"Сброс выбора","promote":"Перенос выбора в группу",
           "group":"Переименование группы","release":"Изменение источника",
           "revert":"Отмена строки","rebase":"Согласование с диском","draft":"Восстановление черновика"}


def _copy(v):
    return v if v is ABSENT else deepcopy(v)


def _eq(a,b):
    if a is ABSENT or b is ABSENT: return a is b
    if type(a) is not type(b): return False
    if isinstance(a,dict):
        return a.keys()==b.keys() and all(_eq(a[k],b[k]) for k in a)
    if isinstance(a,list):
        return len(a)==len(b) and all(_eq(x,y) for x,y in zip(a,b))
    return a==b


def _index(arr):
    if not isinstance(arr,list): return None
    if any(not isinstance(i,dict) or not isinstance(i.get("name"),str) for i in arr): return None
    result={i["name"]:i for i in arr}
    return result if len(result)==len(arr) else None


def _as_map(v,path):
    if path == ("appImages",): return _index(v)
    if path in (("packages",),("choices",)) and v is ABSENT: return {}
    return v if isinstance(v,dict) else None


def _diff(base,now,path=()):
    if _eq(base,now): return
    a,b=_as_map(base,path),_as_map(now,path)
    if a is not None and b is not None:
        for k in dict.fromkeys((*a,*b)):
            yield from _diff(a.get(k,ABSENT),b.get(k,ABSENT),(*path,k))
    else:
        yield path,base,now


def _merge(base,mine,disk,path,resolutions,conflicts):
    if _eq(mine,base): return _copy(disk)
    if _eq(disk,base) or _eq(mine,disk): return _copy(mine)
    maps=[_as_map(v,path) for v in (base,mine,disk)]
    if all(isinstance(s,dict) for s in maps):
        a,b,c=maps
        out={}
        for k in dict.fromkeys((*c,*b,*a)):
            v=_merge(a.get(k,ABSENT),b.get(k,ABSENT),c.get(k,ABSENT),(*path,k),resolutions,conflicts)
            if v is not ABSENT: out[k]=v
        return list(out.values()) if path == ("appImages",) else out
    which=resolutions.get(path)
    if which not in ("mine","disk"):
        conflicts.append(path)
    return _copy(mine if which=="mine" else disk)


def _put(doc,path,v):
    if not path: raise ModelError("Нельзя заменять весь документ")
    parent=doc
    for i,k in enumerate(path[:-1]):
        if isinstance(parent,list) and path[:i] == ("appImages",):
            parent=next(x for x in parent if x.get("name")==k)
        else:
            parent=parent.setdefault(k,{})
    key=path[-1]
    if v is ABSENT:
        parent.pop(key,None)
    else:
        parent[key]=_copy(v)


def _bytes_value(v):
    return None if v is ABSENT else as_bytes({"v":v})


@dataclass(frozen=True)
class Change:
    path: tuple
    _before: bytes | None
    _after: bytes | None
    reason: str

    @property
    def before(self):
        return None if self._before is None else decode(self._before)["v"]

    @property
    def after(self):
        return None if self._after is None else decode(self._after)["v"]

    @property
    def kind(self):
        if self._before is None: return "add"
        if self._after is None: return "remove"
        return "replace"


@dataclass(frozen=True)
class Plan:
    baseline_sha256: str
    content: bytes
    changes: tuple
    errors: tuple
    warnings: tuple
    plan_id: str

    @property
    def affected_packages(self):
        return tuple(sorted({c.path[1] for c in self.changes if len(c.path)>1
                             and c.path[0] in ("packages","choices","appImages","local")}))


def _locked_channels(root):
    # Only known nixpkgs flake inputs, not arbitrary user-supplied strings or other flakes.
    path=root/"flake.lock"
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_BYTES: return CHANNELS
    try:
        lock=decode(read_relative(root,"flake.lock"))
        nodes=lock["nodes"]
        inp=nodes[lock["root"]]["inputs"]
        extra=[k for k,v in inp.items() if isinstance(v,str) and safe_key(k) and
               nodes.get(v,{}).get("locked",{}).get("repo")=="nixpkgs"]
        return tuple(dict.fromkeys((*CHANNELS,*extra)))
    except (ValueError,OSError,KeyError,AttributeError,TypeError):
        return CHANNELS


def _resource(name):
    for path in (ROOT/"resources"/name,ROOT.parents[1]/"versions"/name):
        if path.is_file(): return decode(path.read_bytes())
    raise ModelError("Нет проверенного ресурса миграции: "+name)


def _legacy_checks(root):
    try:
        signatures=_resource("legacy-package-inputs.json")
        if not signatures: raise ModelError("Пустой список файлов миграции")
        for path,sha in signatures.items():
            if digest(read_relative(root,path))!=sha:
                raise ModelError("Изменён файл старой конфигурации: "+path)
        if (root/"flake.nix").is_file() and not (root/"versions/read-manifest.nix").is_file():
            raise ModelError("Старая версия проекта не читает новый формат package-sources.json")
    except (OSError,ModelError,TypeError) as exc:
        return "Нужен явный перенос старой конфигурации: "+str(exc)
    return ""


def _format_problem(root,raw):
    doc=decode(raw)
    if legacy(doc):
        return _legacy_checks(root)
    if incomplete_structured(doc) and (root/"flake.nix").exists():
        # The Nix resolver inherits frozen packages when this section is absent.
        # Materialising just a new package would instead discard that baseline.
        return ("В неполном документе отсутствует packages. Нужен явный перенос "
                "полного состава проекта перед редактированием.")
    return ""


def _effective_doc(raw,legacy_problem=""):
    obj=decode(raw)
    if not legacy(obj): return obj
    if legacy_problem: return {"choices":obj}
    known=_resource("legacy-package-baseline.json")
    if not isinstance(known.get("packages"),dict) or not known["packages"]:
        raise ModelError("Неполная схема переноса старого проекта")
    known["choices"]={**known.get("choices",{}),**obj}
    return known


class ProjectModel:
    @classmethod
    def open(cls,project_root,channels=None):
        root=Path(project_root).absolute()
        if root.is_symlink(): raise ModelError("Корень проекта не должен быть символической ссылкой")
        # Storage opens each path component with O_NOFOLLOW; never resolve
        # through a link here, or later opens would unknowingly bless the target.
        return cls(root,read(root),tuple(channels) if channels is not None else _locked_channels(root))

    def __init__(self,root,raw,channels):
        self.root=root
        self.channels=tuple(channels)
        self._set_base(raw)

    def _set_base(self,raw):
        self._raw=raw
        self._legacy_problem=_format_problem(self.root,raw)
        self._base=_effective_doc(raw,self._legacy_problem)
        self._doc=deepcopy(self._base)
        self._history=[]
        self._reasons={}

    @property
    def document(self): return deepcopy(self._doc)

    @property
    def baseline_document(self): return deepcopy(self._base)

    def _begin(self):
        original=decode(self._raw)
        if self._legacy_problem: raise ModelError(self._legacy_problem)
        if not any(k in original for k in SECTIONS) and not legacy(original):
            raise ModelError("Неизвестный формат проекта: редактирование отключено")
        if legacy(original) and not self._base.get("packages"):
            raise ModelError("Для переноса старого проекта нужна проверенная исходная конфигурация")
        if self._doc.get("formatVersion",1) != 1:
            raise ModelError("Неподдерживаемая версия документа; только чтение")
        return deepcopy(self._doc)

    def _append(self,doc,reason):
        for k in ("packages","choices"):
            if k not in self._base and doc.get(k) == {}: doc.pop(k)
        if _eq(doc,self._doc): return False
        previous_errors=diagnostics(self._doc,self.channels,self.root,self._base)[0]
        errors=diagnostics(doc,self.channels,self.root,self._base)[0]
        # Role replacement is a *plan* invariant: temporarily incomplete edits are allowed.
        new=[e for e in errors if e not in previous_errors and not e.startswith("role.")]
        if new: raise ModelError("\n".join(new))
        if len(self._history)>=256:
            raise ModelError("Очередь достигла 256 действий. Сохраните проект или сбросьте очередь.")
        self._history.append((self._doc,self._reasons))
        self._reasons=self._reasons.copy()
        for p,_,_ in _diff(self._doc,doc): self._reasons[p]=REASONS[reason]
        self._doc=doc
        return True

    def _pkg(self,doc,k,mutate=True):
        if not safe_key(k): raise ModelError("Неверный ключ приложения")
        packages=doc.get("packages",{})
        if not isinstance(packages,dict): raise ModelError("packages: нужен объект")
        r=packages.get(k)
        if not isinstance(r,dict): raise ModelError(f"packages.{k}: запись отсутствует или неверна")
        if mutate and (not isinstance(r.get("type","nixpkgs"),str) or r.get("type","nixpkgs") not in TYPES):
            raise ModelError(f"packages.{k}: неизвестный тип; только чтение")
        return r

    def _choices(self,doc):
        choices=doc.setdefault("choices",{})
        if not isinstance(choices,dict): raise ModelError("choices: нужен объект")
        return choices

    def effective(self,key):
        if not safe_key(key): raise ModelError("Неверный ключ")
        pack=self._doc.get("packages",{})
        rec=pack.get(key) if isinstance(pack,dict) else None
        choices=self._doc.get("choices",{})
        override=choices.get(key) if isinstance(choices,dict) else None
        return {"package":deepcopy(rec),"choice":deepcopy(override),
                "source":override or (rec.get("source","stable") if isinstance(rec,dict) else None)}

    def add_package(self,key,source,group):
        if not safe_key(key) or not safe_label(group) or source not in self.channels:
            raise ModelError("Недопустимый ключ, группа или источник")
        d=self._begin()
        p=d.setdefault("packages",{})
        if not isinstance(p,dict): raise ModelError("packages: нужен объект")
        if key in p: raise ModelError("Запись уже существует")
        if key in self._choices(d): raise ModelError("Сначала перенесите отдельный выбор в группу")
        p[key]={"source":source,"group":group}
        return self._append(d,"add")

    @staticmethod
    def _checked_fields(kind,fields):
        if not isinstance(kind,str) or kind not in TYPES or not isinstance(fields,dict):
            raise ModelError("Неизвестный тип сборки")
        special={
            "nixpkgs":set(), "appimage":{"release"}, "archive":{"release"},
            "github":{"repo","release","patches"},
            "fetchzip":{"expectedVersion","archiveHash","urlTemplate","changelogTemplate"},
            "tarball":{"expectedVersion","archiveHash","urlTemplate","toolNameTemplate","replace"},
            "sourceOverride":{"builderSource","recipe","arguments","release"},
            "binaryRecipe":{"builderSource","recipe","release"},
        }
        if set(fields) - (FIELDS | special[kind]):
            raise ModelError("Поле не входит в проверенную схему выбранного типа")
        if "release" in fields:
            release=fields["release"]
            allowed={"version","url","hash","buildNumber","src"}
            if not isinstance(release,dict) or set(release)-allowed:
                raise ModelError("Неизвестное поле релиза")
            if "src" in release and (not isinstance(release["src"],dict) or set(release["src"])!={"url","hash"}):
                raise ModelError("src: нужны URL и хеш")

    def add_typed_package(self,key,kind,fields):
        """One reviewed form, never a free-form expression or a Nix fragment."""
        self._checked_fields(kind,fields)
        if not safe_key(key): raise ModelError("Неверный ключ приложения")
        d=self._begin()
        p=d.setdefault("packages",{})
        if not isinstance(p,dict) or key in p or key in self._choices(d):
            raise ModelError("Запись уже существует или раздел недоступен")
        p[key]={**deepcopy(fields),"type":kind}
        return self._append(d,"add")

    def change_package_type(self,key,kind,fields):
        """Explicit advanced edit. Never drop unrecognised data from a previous type."""
        self._checked_fields(kind,fields)
        d=self._begin()
        rec=self._pkg(d,key)
        if key in self._choices(d): raise ModelError("Сначала сбросьте отдельный выбор")
        # Keep previous metadata (including any future nested extensions).
        # Inactive fields are not executed by the target handler. Removing them
        # here would silently drop state if the user later restored a build type.
        for field,value in fields.items():
            if field=="release" and isinstance(rec.get("release"),dict):
                for k,v in value.items():
                    if k=="src" and isinstance(rec["release"].get(k),dict) and isinstance(v,dict):
                        rec["release"][k].update(deepcopy(v))
                    else:
                        rec["release"][k]=deepcopy(v)
            else:
                rec[field]=deepcopy(value)
        rec["type"]=kind
        return self._append(d,"fields")

    def edit_package(self,key,**fields):
        d=self._begin()
        rec=self._pkg(d,key)
        if not fields or set(fields)-FIELDS: raise ModelError("Поле недоступно для редактирования")
        if "source" in fields and key in self._choices(d):
            raise ModelError("Есть отдельный выбор: измените choices или перенесите его в группу")
        if "source" in fields and protected(rec) and fields["source"] != rec.get("source"):
            raise ModelError("Источник закреплённой сборки требует отдельной проверки")
        for field,val in fields.items():
            if val is None and field not in ("source",): rec.pop(field,None)
            else: rec[field]=_copy(val)
        return self._append(d,"fields")

    def set_package_field(self,key,field,value):
        if not isinstance(field,str): raise ModelError("Неверное имя поля")
        return self.edit_package(key,**{field:value})

    def set_choice(self,key,source):
        d=self._begin()
        facts=self.effective(key)
        if source not in CHANNELS or choice_protected(facts["package"]):
            raise ModelError("Выбор канала недоступен для этой записи")
        self._choices(d)[key]=source
        return self._append(d,"choice")

    def reset_choice(self,key):
        d=self._begin()
        if key not in self._choices(d): raise ModelError("Нет отдельного выбора")
        del d["choices"][key]
        return self._append(d,"reset_choice")

    def promote_choice(self,key,group):
        d=self._begin()
        if not safe_key(key) or not safe_label(group): raise ModelError("Неверный ключ или группа")
        choices=self._choices(d)
        if key not in choices: raise ModelError("Нет отдельного выбора")
        p=d.setdefault("packages",{})
        if not isinstance(p,dict): raise ModelError("packages: нужен объект")
        if key not in p: p[key]={}
        r=self._pkg(d,key)
        if protected(r) or "role" in r: raise ModelError("Нельзя заменить закреплённую запись отдельным выбором")
        r.update(source=choices.pop(key),group=group)
        return self._append(d,"promote")

    def remove_package(self,key):
        d=self._begin()
        self._pkg(d,key)
        del d["packages"][key]
        return self._append(d,"remove")

    def rename_group(self,old,new):
        if not all(safe_label(k) for k in (old,new)): raise ModelError("Неверная группа")
        d=self._begin()
        pp=d.get("packages",{})
        if not isinstance(pp,dict): raise ModelError("packages: нужен объект")
        for key,rec in pp.items():
            if isinstance(rec,dict) and rec.get("group")==old:
                self._pkg(d,key)["group"]=new
        return self._append(d,"group")

    def set_release_fields(self,section,key,values):
        if not isinstance(values,dict) or not values: raise ModelError("Нужен набор полей")
        d=self._begin()
        import native_runtime
        from project_release import package_release_suffix
        if native_runtime.ENGINE is not None:
            from project_release import plan_release
            parent=self._pkg(d,key) if section=="packages" else None
            if parent is not None:
                rec=parent if package_release_suffix(parent)==() else parent.get("release")
            elif section=="appImages":
                idx=_index(d.get(section))
                rec=idx.get(key) if idx is not None else None
            else:
                rec=d.get(section)
            sync=plan_release(section,parent.get("type","nixpkgs") if parent is not None else "",
                              rec,values,parent,_eq,ABSENT)
            if sync: parent["expectedVersion"]=deepcopy(values["version"])
        else:
            # Standalone unbuilt source tree; no fallback from an installed engine error.
            if section=="packages":
                rec=self._pkg(d,key)
                suffix=package_release_suffix(rec)
                if suffix==():
                    accepted={"expectedVersion","archiveHash"}
                elif suffix==("release",):
                    rec=rec.get("release")
                    accepted={"version","hash","url","buildNumber","src"}
                else:
                    raise ModelError("Для этого типа нет отдельного релиза")
            elif section in RELEASE:
                accepted=RELEASE[section]
                if section=="appImages":
                    idx=_index(d.get(section))
                    rec=idx.get(key) if idx is not None else None
                else:
                    rec=d.get(section)
            else:
                raise ModelError("Раздел только для чтения")
            if not isinstance(rec,dict) or set(values)-accepted:
                raise ModelError("Неизвестная запись или поле источника")
            changed={k for k,v in values.items() if not _eq(v,rec.get(k,ABSENT))}
            if section=="shell" and changed & {"rev","narHash","repo","ref"} and not {"rev","narHash"} <= values.keys():
                raise ModelError("Для закрепления оболочки укажите полную ревизию и narHash вместе")
            if changed & {"version","expectedVersion","url","archiveHash","hash","sha256","buildNumber","src"}:
                needed=set()
                if section in ("appImages","editor") and "sha256" in rec:
                    needed={"version","sha256"} | ({"buildNumber"} if "buildNumber" in rec else set())
                elif section=="packages":
                    needed=({"expectedVersion","archiveHash"} if "archiveHash" in accepted else
                            {"version","src"} if "src" in rec else {"version","hash"})
                    if "url" in rec: needed.add("url")
                    if "buildNumber" in rec: needed.add("buildNumber")
                if needed - values.keys():
                    raise ModelError("Связанные поля релиза нужны вместе: "+", ".join(sorted(needed)))
            if section=="packages" and "version" in changed:
                parent=d["packages"][key]
                if "expectedVersion" in parent:
                    if parent["expectedVersion"]!=rec.get("version"):
                        raise ModelError("Существующее закрепление отличается от релиза. Сначала согласуйте expectedVersion.")
                    parent["expectedVersion"]=values["version"]
        for k,v in values.items():
            if k=="src":
                if not isinstance(v,dict) or set(v)!={"url","hash"}:
                    raise ModelError("src: нужны URL и хеш")
                rec.setdefault("src",{}).update(deepcopy(v))
            else:
                rec[k]=deepcopy(v)
        return self._append(d,"release")

    def consequences(self,key):
        facts=self.effective(key)
        r=facts["package"]
        result=[]
        if facts["choice"] is not None: result.append(f"choices.{key}: отдельный выбор останется")
        if isinstance(r,dict):
            for f in ("role","module","program","mimeTypes","session","requires"):
                if f in r: result.append(f"packages.{key}.{f}: "+encode(r[f]).strip())
        for s in ("modules","desktopModules"):
            values=self._doc.get(s,[])
            if not isinstance(values,list): continue
            for m in values:
                if isinstance(m,dict) and isinstance(m.get("requires"),list) and key in m["requires"]:
                    result.append(f"{s}: {m.get('path','?')} требует {key}")
        pk=self._doc.get("packages",{})
        if isinstance(pk,dict):
            for k,rec in pk.items():
                if isinstance(rec,dict) and isinstance(rec.get("requires"),list) and key in rec["requires"]:
                    result.append(f"packages.{k}.requires: {key}")
        for s in ("editor","shell"):
            r=self._doc.get(s)
            if isinstance(r,dict) and key in (r.get("package"),r.get("name"),r.get("program")):
                result.append(f"{s}: использует {key}")
        return tuple(result)

    def undo(self):
        if not self._history: return False
        self._doc,self._reasons=self._history.pop()
        return True

    def reset(self):
        self._doc=deepcopy(self._base)
        self._history=[]
        self._reasons={}

    def revert_change(self,path):
        path=tuple(path)
        doc=self._begin()
        for p,a,_ in _diff(self._base,self._doc):
            if p==path:
                _put(doc,p,a)
                return self._append(doc,"revert")
        raise ModelError("Строка больше не находится в очереди")

    def _change_reason(self,p):
        for n in range(len(p),0,-1):
            if p[:n] in self._reasons:return self._reasons[p[:n]]
        return REASONS["fields"]

    def plan(self):
        changes=tuple(Change(p,_bytes_value(a),_bytes_value(b),self._change_reason(p))
                      for p,a,b in _diff(self._base,self._doc))
        content=as_bytes(self._doc) if changes else self._raw
        sha=digest(self._raw)
        errors,warnings=diagnostics(self._doc,self.channels,self.root,self._base)
        if self._legacy_problem: errors=(self._legacy_problem,)+errors
        if any(c.path[0]=="editor" for c in changes): warnings+=("editor: проверьте редактор по умолчанию и MIME-ассоциации",)
        if any(c.path[0]=="shell" for c in changes): warnings+=("shell: требуется проверка совместимости оболочки с патчами композитора",)
        return Plan(sha,content,changes,errors,warnings,digest(sha.encode()+b"\x00"+content))

    def _rebase(self,raw,resolutions):
        if raw==self._raw: return
        problem=_format_problem(self.root,raw)
        if problem: raise ModelError(problem)
        disk=_effective_doc(raw)
        conflicts=[]
        merged=_merge(self._base,self._doc,disk,(),resolutions,conflicts)
        if conflicts: raise ConflictError(conflicts)
        history=[]
        for historic,reasons in self._history:
            # Even if an intermediate edit conflicted but the final edit did not,
            # undo must never reintroduce that obsolete outside value.
            rebased=_merge(self._base,historic,disk,(),resolutions,[])
            if not history or not _eq(rebased,history[-1][0]):
                history.append((rebased,reasons.copy()))
        self._set_base(raw)
        if not _eq(merged,disk):
            self._history=history or [(deepcopy(disk),{})]
            self._doc=merged
            self._reasons={p:REASONS["rebase"] for p,_,_ in _diff(disk,merged)}

    def rebase(self,resolutions=None):
        self._rebase(read(self.root),resolutions or {})
        return self.plan()

    def save(self):
        with locked_directory(self.root) as fd:
            current=read_at(fd)[0]
            self._rebase(current,{})
            p=self.plan()
            if not p.changes: return False
            if p.errors: raise ModelError("\n".join(p.errors))
            if legacy(decode(self._raw)):
                problem=_legacy_checks(self.root)
                if problem: raise ModelError(problem)
            replace_at(fd,current,p.content)
            self._set_base(p.content)
            return True

    def dump_draft(self):
        p=self.plan()
        return as_bytes({"v":1,"project":str(self.root),"base":p.baseline_sha256,
                         "plan":p.plan_id,"content":p.content.decode("utf-8")})

    def restore_draft(self,raw):
        self._begin()
        if not _eq(self._base,self._doc): raise ModelError("Перед восстановлением сохраните текущую очередь")
        draft=decode(raw)
        if (draft.get("v")!=1 or draft.get("project")!=str(self.root) or
                draft.get("base")!=digest(self._raw) or read(self.root)!=self._raw):
            raise ConflictError([()], "Снимок черновика не совпадает с проектом")
        content=draft.get("content")
        if not isinstance(content,str): raise ModelError("Неверный черновик")
        content=content.encode("utf-8")
        if digest(draft["base"].encode()+b"\x00"+content)!=draft.get("plan"):
            raise ModelError("Контрольная сумма черновика не совпадает")
        doc=_effective_doc(content,self._legacy_problem)
        # Reconstruct the *allowed* data surface only. A draft is not authority
        # to change previously unknown fields, modules, recipe code or file paths.
        self._check_draft_delta(doc)
        self._append(doc,"draft")
        return self.plan()

    def _check_draft_delta(self,doc):
        conversions=set()
        oldpack=self._base.get("packages",{})
        newpack=doc.get("packages",{})
        if not isinstance(oldpack,dict) or not isinstance(newpack,dict):
            raise ModelError("Некорректный раздел packages в черновике")
        for key in oldpack.keys() & newpack.keys():
            a,b=oldpack[key],newpack[key]
            if not isinstance(a,dict) or not isinstance(b,dict) or a.get("type","nixpkgs")==b.get("type","nixpkgs"):
                continue
            # Reconstruct the conversion via the same restricted API; changing
            # the type in a draft cannot smuggle an edit to opaque extensions.
            fields={k:v for k,v in b.items() if k!="type" and not _eq(v,a.get(k,ABSENT))}
            temp=ProjectModel(self.root,self._raw,self.channels)
            temp.change_package_type(key,b.get("type","nixpkgs"),fields)
            if not _eq(temp.document["packages"][key],b):
                raise ModelError("Неподдерживаемое изменение типа в черновике")
            conversions.add(key)
        for p,a,b in _diff(self._base,doc):
            if len(p)>1 and p[0]=="packages" and p[1] in conversions: continue
            if len(p)==2 and p[0]=="choices" and safe_key(p[1]):
                if b is ABSENT or (b in CHANNELS and not choice_protected(doc.get("packages",{}).get(p[1]))): continue
            if len(p)>=2 and p[0]=="packages" and safe_key(p[1]):
                if len(p)==2:
                    if b is ABSENT and isinstance(a,dict) and a.get("type","nixpkgs") in TYPES: continue
                    if a is ABSENT and isinstance(b,dict):
                        kind=b.get("type","nixpkgs")
                        self._checked_fields(kind,{k:v for k,v in b.items() if k!="type"})
                        continue
                rec=self._pkg(self._base,p[1])
                if len(p)==3 and p[2] in FIELDS:
                    if p[2]=="source" and protected(rec): raise ModelError("Черновик перезаписывает источник специальной сборки")
                    continue
                if len(p)==3 and p[2]=="archiveHash" and rec.get("type") in ("fetchzip","tarball"): continue
                if len(p) in (4,5) and p[2]=="release" and p[-1] in {"url","hash","version","buildNumber"}: continue
            if p and p[0] in RELEASE:
                index=2 if p[0]=="appImages" else 1
                if len(p)==index+1 and p[index] in RELEASE[p[0]]: continue
            raise ModelError("Черновик меняет поле вне редактора: "+".".join(p))
