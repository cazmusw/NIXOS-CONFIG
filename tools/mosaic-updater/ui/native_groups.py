"""Narrow bridge for the optional Rust Groups page; it never receives the document."""
from weakref import ref

from .presentation import pretty, tr


def _text(value):
    # GObject properties are NUL-terminated UTF-8. Never truncate a name and
    # accidentally rename a different group; show a diagnostic instead.
    if "\x00" in value:
        raise ValueError("NUL")
    value.encode("utf-8", errors="strict")
    return value


def group_snapshot(doc):
    records = []
    packages = doc.get("packages", {})
    if isinstance(packages, dict):
        for key, record in packages.items():
            if not isinstance(record, dict):
                continue
            records.append(_text(key))
            for field in ("group", "role"):
                value = record.get(field)
                records.extend(("1", _text(value)) if isinstance(value, str) else ("0", ""))
    return {"records": records,
            "modules-text": _text(pretty(doc["modules"])) if "modules" in doc else "",
            "desktop-modules-text": _text(pretty(doc["desktopModules"])) if "desktopModules" in doc else ""}


def attach_groups(window):
    from gi.repository import GObject, Gtk
    from .widgets import label

    try:
        properties = group_snapshot(window.model.document)
    except ValueError:
        window.content.append(label(tr("Не удалось отобразить группы: недопустимый текст.",
                                       "Cannot display groups: invalid text.")))
        return
    page = GObject.new(GObject.type_from_name("MosaicUpdaterNativeGroups"), **properties)
    if not isinstance(page, Gtk.Box):
        raise RuntimeError("Неизвестный тип нативной страницы групп GTK.")
    owner = ref(window)
    # Accept only groups actually represented by a rename form on this snapshot.
    fields = properties["records"]
    eligible = frozenset(fields[i+2] for i in range(0,len(fields),5)
                         if fields[i+1]=="1" and fields[i+2])

    def rename(widget, old, raw_new):
        active = owner()
        if (active is not None and not active.disposed and active.route == "groups"
                and active.model is not None and widget.get_parent() is active.content
                and old in eligible):
            active.mutate(lambda: active.model.rename_group(old, raw_new.strip()))

    page.connect("rename-group", rename)
    window.content.append(page)
