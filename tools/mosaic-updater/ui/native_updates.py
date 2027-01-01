"""Bind read-only native source and update cards to the existing Python authority.

Only plain display text and bounded row IDs are sent to GTK. Proposal values and
exact Decimal numbers never round-trip through Rust or a GObject signal.
"""
from copy import deepcopy
from weakref import ref
from project_model import _eq
from .presentation import lock_inputs, pretty, records, tr


def _text(value):
    # GObject strings cannot represent NUL or invalid Unicode. Do not truncate a
    # target's visible key and accidentally give a different record authority.
    if "\x00" in value:
        raise ValueError("NUL")
    value.encode("utf-8", errors="strict")
    return value


def _source_records(doc):
    return tuple((section, key, value) for section, key, value in records(doc)
                 if section in ("local", "appImages", "editor", "shell") or
                 (section == "packages" and isinstance(value, dict) and value.get("type", "nixpkgs") != "nixpkgs"))


def source_snapshot(doc, lock):
    pins = []
    for key, node in lock_inputs(lock).items():
        pins.extend((_text(key), _text(str(node.get("rev") or "")), _text(pretty(node))))
    targets = _source_records(doc)
    captions = [_text(value) for section, key, _ in targets for value in (section, key)]
    return {"pinned-rows": pins, "record-rows": captions}, targets


def update_snapshot(results, channels, default):
    data = []
    targets = []
    for key, result in results.items():
        # Freeze the exact Python object used for each displayed preview. The
        # widget receives neither the file/path nor the proposed value object.
        frozen = deepcopy(result)
        targets.append((key, result, frozen))
        data.extend(map(_text, (
            key, str(frozen.get("current") or "—"), str(frozen.get("latest") or "—"),
            str(frozen.get("status", "")), str(frozen.get("error") or ""),
            str(frozen.get("last_success") or ""),
            pretty(frozen["affected"]) if frozen.get("affected") else "",
            pretty(frozen["changes"]) if frozen.get("changes") else "",
        )))
    return {"result-rows": data, "source-options": [_text(channel) for channel in channels],
            "default-source": _text(default)}, tuple(targets)


def source_target_matches(doc, target):
    section, key, record = target
    matching = [value for s, k, value in _source_records(doc) if s == section and k == key]
    return len(matching) == 1 and _eq(matching[0], record)


def update_target_matches(results, target):
    key, original, frozen = target
    current = results.get(key)
    return current is original and _eq(current, frozen)


def _page(window, name, properties):
    from gi.repository import GObject, Gtk
    page = GObject.new(GObject.type_from_name(name), **properties)
    if not isinstance(page, Gtk.Box):
        raise RuntimeError("Неизвестный тип нативной страницы GTK.")
    owner, fragment, model, route = ref(window), window._frag, window.model, window.route

    def attached(widget):
        active = owner()
        if (active is not None and not active.disposed and active.route == route and
                active.detail_id is None and active._frag is fragment and active.model is model and
                widget.get_parent() is active.content and widget.get_root() is active):
            return active
        return None

    return page, attached


def _invalid(window):
    from .widgets import label
    window.content.append(label(tr("Не удалось отобразить источники: недопустимый текст.",
                                   "Cannot display sources: invalid text.")))


def attach_sources(window):
    try:
        properties, targets = source_snapshot(window.model.document, window.lock)
    except (TypeError, ValueError):
        _invalid(window)
        return
    page, attached = _page(window, "MosaicUpdaterNativeSources", properties)

    def opened(widget, index):
        active = attached(widget)
        if active is None or not 0 <= index < len(targets):
            return
        target = targets[index]
        section, key, _ = target
        # Open only the unique, exact, still eligible record represented by
        # the displayed button: detail_page identifies records by section/key.
        if source_target_matches(active.model.document, target):
            active.show_detail(section, key)

    page.connect("open-source", opened)
    window.content.append(page)


def attach_updates(window):
    try:
        properties, targets = update_snapshot(window.result_updates, window.source_options, window.default_source)
    except (TypeError, ValueError):
        _invalid(window)
        return
    page, attached = _page(window, "MosaicUpdaterNativeUpdates", properties)
    allowed = frozenset(properties["source-options"])

    def check_channel(widget, key):
        active = attached(widget)
        if active is not None and key and key in allowed and key in active.source_options:
            active.update_check("channel", key)

    def check_release(widget, key):
        active = attached(widget)
        if active is not None and (key := key.strip()):
            # Unsupported names are reported by Updates, as in the original UI.
            active.update_check("release", key)

    def check_shell(widget):
        if (active := attached(widget)) is not None:
            active.update_check("shell", "shell")

    def stage_result(widget, index):
        active = attached(widget)
        if active is None or not 0 <= index < len(targets):
            return
        target = targets[index]
        key = target[0]
        if not update_target_matches(active.result_updates, target):
            active.say(tr("Проверка устарела. Повторите сравнение.", "The preview is stale. Check again."), True)
            return
        current = active.result_updates[key]
        if current.get("changes"):
            active.stage_update(key, current)

    page.connect("check-channel", check_channel)
    page.connect("check-release", check_release)
    page.connect("check-shell", check_shell)
    page.connect("stage-result", stage_result)
    window.content.append(page)
