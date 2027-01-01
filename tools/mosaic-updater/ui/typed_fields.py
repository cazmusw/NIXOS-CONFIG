"""A small typed vocabulary shared by GTK add/change recipe forms; no expression input."""
from decimal import Decimal
import sys
from unicodedata import decimal

import native_runtime
from .presentation import tr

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

def _source_typed_values(kind,raw):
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

def _source_field_value(rec,path):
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


def _source_paired_release(section,before,changes):
    """Submit companion values together, without replaying unknown fields."""
    out=dict(changes)
    fields=("version","expectedVersion","hash","sha256","archiveHash","url","buildNumber","src")
    if section=="shell":
        fields=("rev","narHash") if set(changes)&{"rev","narHash","repo","ref"} else ()
    elif not set(changes).intersection(fields):fields=()
    for field in fields:
        if field in before and field not in out:out[field]=before[field]
    return out

# Source-tree development retains the pre-port behavior. A packaged native operation
# must succeed or raise; a failing engine is never retried in Python.
def _native(op, **payload):
    reply = native_runtime.evaluate(op, **payload)
    if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
        raise RuntimeError(tr("Некорректный ответ модуля форм.", "Invalid form engine response."))
    if reply["ok"]:
        return reply["value"]
    messages = {
        "stale_snapshot": ("Устаревший снимок. Повторите проверку.", "Stale snapshot. Check the update again."),
        "update_path": ("Недопустимый путь обновления.", "Unsupported update path."),
        "changed_record": ("Эта запись изменилась в очереди.", "The queued record has changed."),
        "removed_field": ("Обновление удаляет неизвестное поле.", "Update removes an existing field."),
        "schema": ("Поле вне выбранной схемы.", "Field outside the selected schema."),
        "patch_pair": ("patches: нужны версия и список файлов", "patches: version and file list are required"),
        "arguments": ("arguments: неподдерживаемый параметр", "arguments: unsupported option"),
        "list_values": ("Ожидался список строк.", "A list of strings is required."),
    }
    code = reply.get("code")
    if code == "integer" and reply.get("field") in ("priority", "order"):
        raise ValueError(reply["field"] + tr(": требуется целое число", ": an integer is required"))
    if code not in messages:
        raise RuntimeError(tr("Неизвестный ответ модуля форм.", "Unknown form engine response."))
    raise ValueError(tr(*messages[code]))


def typed_values(kind, raw):
    if native_runtime.ENGINE is None:
        return _source_typed_values(kind, raw)
    # Normalize Unicode decimal glyphs as accepted by Python int and preserve its
    # digit limit before asking the Rust engine to validate sign/underscores.
    inputs = dict(raw)
    for field in ("order", "priority"):
        if field in inputs and isinstance(inputs[field], str):
            value = inputs[field]
            if not value.isascii():
                value = "".join(str(decimal(c)) if c.isdecimal() and not c.isascii() else c for c in value)
            limit = sys.get_int_max_str_digits()
            if limit and sum(c.isdigit() for c in value) > limit:
                raise ValueError(field + tr(": требуется целое число", ": an integer is required"))
            inputs[field] = value
    return _native("typed_values", recipe_kind=kind, raw=inputs)


def _projection(rec, path):
    # Include only the selected leaf. Do not copy opaque project fields to the engine.
    if path in ("patch-version", "patch-files"):
        patches = rec.get("patches")
        if not isinstance(patches, dict) or len(patches) != 1:
            return {"patches": {}}
        key, paths = next(iter(patches.items()))
        return {"patches": {key: paths if path == "patch-files" else []}}
    if path == "arguments":
        # The only form choice is one key bound to null. Other values stay opaque.
        value = rec.get(path)
        exact_key = isinstance(value, dict) and list(value) == ["codex"]
        return {path: {"codex": None if value["codex"] is None else False} if exact_key else None}
    member = rec
    keys = path.split(".")
    for key in keys:
        member = member.get(key) if isinstance(member, dict) else None
    if isinstance(member, (float, Decimal, dict)):
        member = None
    for key in reversed(keys):
        member = {key: member}
    return member


def field_value(rec, path):
    if native_runtime.ENGINE is None:
        return _source_field_value(rec, path)
    return _native("field_value", record=_projection(rec, path), path=path)


def field_values(rec, paths):
    if native_runtime.ENGINE is None:
        return {path: _source_field_value(rec, path) for path in paths}
    # One native process for the whole form, not one process per GTK control.
    return _native("field_values", fields={path: _projection(rec, path) for path in paths})


def paired_release(section, before, changes):
    if native_runtime.ENGINE is None:
        return _source_paired_release(section, before, changes)
    keys = _native("paired_release", section=section, before_keys=list(before), change_keys=list(changes))
    # Reuse original values, including unknown nested values and exact Decimal numbers.
    return {**changes, **{key: before[key] for key in keys}}
