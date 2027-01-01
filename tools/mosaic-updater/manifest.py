"""One disk format. Derive the editor's typed views from the application map."""
from project_storage import ModelError
from project_validation import TYPES, safe_key

SINGLE = {"shell": "mosaic-shell-tools", "updater": "mosaic-updater", "runtime": "proton-wineland"}
VIEWS = {"packages", "choices", "appImages", "editor", "local", *SINGLE}
TO_DISK = {"nixpkgs": "package", "appimage": "appimageOverride"}
TO_MODEL = {TO_DISK.get(t, t): t for t in TYPES}


def unpack(document):
    apps = document.get("applications")
    if (document.get("formatVersion") != 2 or not isinstance(apps, dict)
            or VIEWS.intersection(document)):
        raise ModelError("Нужен package-sources.json версии 2 с объектом applications")
    doc = {k: v for k, v in document.items() if k != "applications"}
    doc["packages"] = {}
    for key, record in apps.items():
        if not safe_key(key) or not isinstance(record, dict):
            raise ModelError(f"applications.{key}: некорректная запись")
        item = record.copy()
        kind = item.pop("type", None)
        if not isinstance(kind, str) or not isinstance(item.get("settings", {}), dict):
            raise ModelError(f"applications.{key}: проверьте type и settings")
        if "channelOverride" in item:
            if kind != "package":
                raise ModelError(f"{key}: переопределение канала доступно только для package")
            doc.setdefault("choices", {})[key] = item.pop("channelOverride")
        if kind in TO_MODEL:
            if kind != "package":
                item["type"] = TO_MODEL[kind]
            doc["packages"][key] = item
        elif kind == "selection" and set(item) == {"source"}:
            doc.setdefault("choices", {})[key] = item["source"]
        elif kind == "local":
            doc.setdefault("local", {})[key] = item
        elif kind in SINGLE and SINGLE[kind] == key:
            doc[kind] = item
        elif kind in ("appimage", "editor") and "name" not in item:
            item["name"] = key
            if kind == "appimage":
                doc.setdefault("appImages", []).append(item)
            elif "editor" in doc:
                raise ModelError("Допустим только один редактор")
            else:
                doc["editor"] = item
        else:
            raise ModelError(f"applications.{key}: неподдерживаемый тип или поля {kind}")
    return doc


def pack(doc):
    apps = {}

    def add(key, kind, item):
        if key in apps:
            raise ModelError(f"Повторяется идентификатор приложения {key}")
        apps[key] = {"type": kind, **item}

    for key, record in doc.get("packages", {}).items():
        item = record.copy()
        kind = item.pop("type", "nixpkgs")
        add(key, TO_DISK.get(kind, kind), item)
    for key, source in doc.get("choices", {}).items():
        if key in apps:
            apps[key]["channelOverride"] = source
        else:
            add(key, "selection", {"source": source})
    for key, item in doc.get("local", {}).items():
        add(key, "local", item)
    for kind, records in (("appimage", doc.get("appImages", [])),
                          ("editor", [doc["editor"]] if doc.get("editor") else [])):
        for record in records:
            item = record.copy()
            add(item.pop("name"), kind, item)
    for kind, key in SINGLE.items():
        if kind in doc:
            add(key, kind, doc[kind])
    return {"formatVersion": 2, "applications": apps,
            **{k: v for k, v in doc.items() if k not in VIEWS and k != "formatVersion"}}
