"""A small typed vocabulary shared by GTK add/change recipe forms; no expression input."""
COMMON=("source","group","attribute","expectedVersion","role","priority","order","program","requires","mimeTypes")
FIELDS={
    "nixpkgs":(), "appimage":("release.version","release.url","release.hash"),
    "archive":("release.version","release.buildNumber","release.url","release.hash"),
    "github":("repo","release.version","release.hash","patch-version","patch-files"),
    "fetchzip":("archiveHash","urlTemplate","changelogTemplate"),
    "tarball":("archiveHash","urlTemplate","toolNameTemplate","replace.from","replace.to"),
    "sourceOverride":("builderSource","recipe","arguments","release.version","release.src.url","release.src.hash"),
    "binaryRecipe":("builderSource","recipe","release.version","release.url","release.hash"),
}

def typed_values(kind,raw):
    if kind not in FIELDS or set(raw)-set(COMMON+FIELDS[kind]):
        raise ValueError("Field outside the selected schema")
    result={}; pv=raw.get("patch-version","").strip(); files=raw.get("patch-files","").strip()
    if bool(pv)!=bool(files):raise ValueError("patches: нужны версия и список файлов")
    if pv:result["patches"]={pv:[i.strip() for i in files.split(",") if i.strip()]}
    for field,text in raw.items():
        text=text.strip()
        if not text or field in ("patch-files","patch-version"):continue
        value=text
        if field in ("priority","order"):
            try:value=int(text)
            except ValueError:raise ValueError(field+": требуется целое число") from None
        if field=="arguments":
            if text!="codex = null":raise ValueError("arguments: unsupported option")
            value={"codex":None}
        if field in ("requires","mimeTypes"):value=[i.strip() for i in text.split(",") if i.strip()]
        obj=result
        keys=field.split(".")
        for key in keys[:-1]:obj=obj.setdefault(key,{})
        obj[keys[-1]]=value
    return result

def field_value(rec,path):
    if path=="arguments":return "codex = null" if rec.get("arguments")=={"codex":None} else ""
    if path.startswith("patch-"):
        patch=rec.get("patches",{})
        if not isinstance(patch,dict) or len(patch)!=1:return ""
        version,paths=next(iter(patch.items()))
        return version if path=="patch-version" else ", ".join(paths)
    v=rec
    for part in path.split("."):
        if not isinstance(v,dict):return ""
        v=v.get(part,"")
    return ", ".join(v) if isinstance(v,list) else str(v) if isinstance(v,(str,int)) else ""


def paired_release(section,before,changes):
    """Submit companion values together, without replaying unknown fields."""
    out=dict(changes)
    fields=("version","expectedVersion","hash","sha256","archiveHash","url","buildNumber","src")
    if section=="shell":
        fields=("rev","narHash") if set(changes)&{"rev","narHash","repo","ref"} else ()
    elif not set(changes).intersection(fields):fields=()
    for field in fields:
        if field in before and field not in out:out[field]=before[field]
    return out
