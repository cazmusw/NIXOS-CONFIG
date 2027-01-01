"""Catalogue/inventory display snapshots and native GTK intent adapters.

One existing controller still owns the project, searches, workers, tickets,
filter, pagination, drafts and effects. The native widgets only render typed
rows and emit user intents. Pure snapshots are also used by the stable view.
"""
from weakref import ref
from .presentation import PAGE_SIZE, STATES, catalogue_records, records, status_key, tr


def native_text(value):
    if "\x00" in value:
        raise ValueError("NUL in GTK text")
    value.encode("utf-8", errors="strict")
    return value


def catalog_groups(doc):
    packages = doc.get("packages", {})
    names = sorted({v["group"] for v in packages.values()
                    if isinstance(v, dict) and isinstance(v.get("group"), str)}) if isinstance(packages, dict) else []
    return ([None, "", *names], [tr("Все группы", "All groups"), tr("Без группы", "Ungrouped"), *names])


def catalog_snapshot(query, rows, doc, saved, group_filter, fetching, offset, queried):
    if not query.strip():
        return [], "hint"
    shown = []
    for r in rows:
        key = r["attribute"]
        refs, base = catalogue_records(doc, key), catalogue_records(saved, key)
        groups = {doc.get("packages", {}).get(k, {}).get("group") for s, k in refs if s == "packages"}
        if group_filter == "" and any(groups):
            continue
        if group_filter and group_filter not in groups:
            continue
        versions = "   ·   ".join(f"{s}: {v or '—'}" for s, v in r["versions"].items())
        state = tr("В проекте", "In project") if base else tr("Доступно", "Available")
        if refs != base:
            state = tr("В очереди", "Queued")
        tags = [state] + sorted(x for x in groups if isinstance(x, str))
        shown.append((key, versions + "\n" + "   ·   ".join(tags)))
    tail = "searching" if fetching else ("more" if offset is not None else ("no-results" if queried and not shown else "none"))
    return shown, tail


def mine_snapshot(doc, saved, inventory, page):
    base = {(s, k): v for s, k, v in records(saved)}
    curr = {(s, k): v for s, k, v in records(doc)}
    inv = {(r["section"], r["key"]): r for r in inventory}
    entries = sorted(base.keys() | curr.keys() | inv.keys())
    page = max(0, min(page, max(0, (len(entries) - 1) // PAGE_SIZE)))
    start = page * PAGE_SIZE
    shown = []
    for s, k in entries[start:start + PAGE_SIZE]:
        r = inv.get((s, k), {})
        a = curr.get((s, k), base.get((s, k), {}))
        source = (a.get("source") if isinstance(a, dict) else None) or r.get("source") or "—"
        st = status_key((s, k) in base, (s, k) in curr, r.get("active"),
                        "external" if s in ("external", "user-profile") else r.get("provenance"),
                        r.get("version"), r.get("configured_version"), base.get((s, k)) != curr.get((s, k)))
        if r.get("source_changed") and st == "installed":
            st = "different"
        shown.append((s, k, f"{s}   ·   {source}   ·   {tr(*STATES[st])}"))
    return shown, page, len(entries)


def _widget(type_name, properties):
    from gi.repository import GObject, Gtk
    widget = GObject.new(GObject.type_from_name(type_name), **properties)
    if not isinstance(widget, Gtk.Box):
        raise RuntimeError("Неизвестный тип нативной страницы GTK.")
    return widget


def _named(parent, suffix):
    for child in _children(parent):
        if child.get_name() == "mosaic-apps-" + suffix:
            return child
    raise RuntimeError("Отсутствует обязательный элемент GTK: " + suffix)


def _children(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from _children(child)
        child = child.get_next_sibling()


def _attached(window, widget, route, fragment):
    return (window is not None and not window.disposed and window.route == route and
            window.detail_id is None and window.model is not None and window._frag is fragment and
            widget is not None and widget.get_parent() is window.content and widget.get_root() is window)


def _diagnostic(parent):
    from .widgets import label
    parent.append(label(tr("Не удалось отобразить записи: недопустимый текст.",
                           "Cannot display records: invalid text.")))


def attach_catalog(window, ids, captions):
    owner, fragment = ref(window), window._frag
    try:
        properties = {"query": native_text(window.search_text),
                      "group-captions": [native_text(caption) for caption in captions],
                      "group-index": ids.index(window.group_filter) if window.group_filter in ids else 0}
    except ValueError:
        _diagnostic(window.content)
        return
    page = _widget("MosaicUpdaterNativeCatalog", properties)
    from gi.repository import Gtk
    entry = _named(page, "catalog-search")
    selector = _named(page, "catalog-group")
    results = _named(page, "catalog-results")
    if not isinstance(entry, Gtk.Entry) or not isinstance(selector, Gtk.DropDown) or not isinstance(results, Gtk.Box):
        raise RuntimeError("Неверные элементы каталога GTK.")
    window.search_entry = entry
    window.catalog_results = results
    window._catalog_fragment = fragment

    def attached(widget):
        active = owner()
        if _attached(active, widget, "catalog", fragment) and active.search_entry is entry and active.catalog_results is results:
            return active
        return None

    def changed(widget, text):
        active = attached(widget)
        if active is not None and text == entry.get_text():
            active.search_changed(entry)

    def submit(widget):
        active = attached(widget)
        if active is not None and entry.get_text() == active.search_text:
            active.submit_search()

    def select(widget, index):
        active = attached(widget)
        if active is not None and 0 <= index < len(ids) and index == selector.get_selected():
            active.group_filter = ids[index]
            active.display_results()

    page.connect("search-changed", changed)
    page.connect("submit-search", submit)
    page.connect("group-changed", select)
    window.content.append(page)
    window.display_results()


def catalog_is_attached(window):
    # Delayed debounce/fetch may finish after navigation. Keep the controller's
    # result state, but never render or accept events through a detached view.
    pane = getattr(window, "catalog_results", None)
    page = pane.get_parent() if pane is not None else None
    return _attached(window, page, "catalog", getattr(window, "_catalog_fragment", None))


def display_native_catalog(window, rows, tail):
    from gi.repository import GLib
    from .widgets import clear
    if not catalog_is_attached(window):
        return
    pane = window.catalog_results
    clear(pane)
    try:
        typed = GLib.Variant("a(ss)", [(native_text(key), native_text(body)) for key, body in rows])
    except ValueError:
        _diagnostic(pane)
        return
    page = _widget("MosaicUpdaterNativeCatalogResults", {"rows": typed, "tail": tail})
    owner, fragment, pane_ref = ref(window), window._frag, ref(pane)
    epoch, ticket, version = window.epoch, window.ticket, window.search_version
    group_filter, next_offset, catalogue = window.group_filter, window.offset, window.catalog
    keys = frozenset(key for key, _ in rows)

    def attached(widget):
        active = owner()
        if (active is not None and active._frag is fragment and catalog_is_attached(active) and
                widget.get_parent() is active.catalog_results and active.catalog_results is pane_ref() and
                active.epoch == epoch and active.ticket == ticket and active.search_version == version and
                active.group_filter == group_filter and active.catalog is catalogue):
            return active
        return None

    def details(widget, key):
        active = attached(widget)
        if active is not None and key in keys:
            active.show_detail("catalog", key)

    def more(widget):
        active = attached(widget)
        if (active is not None and tail == "more" and next_offset is not None and
                active.offset == next_offset and not active.fetching and ticket is not None and catalogue.current(ticket)):
            active.fetch_page(next_offset)

    page.connect("open-details", details)
    page.connect("show-more", more)
    pane.append(page)


def attach_inventory(window, rows, start, total):
    from gi.repository import GLib, Gtk
    previous, following = start > 0, start + PAGE_SIZE < total
    try:
        typed = GLib.Variant("a(sss)", [(native_text(s), native_text(k), native_text(body)) for s, k, body in rows])
    except ValueError:
        _diagnostic(window.content)
        return
    count = tr("Записи: ", "Records: ") + f"{start+1}–{min(start+PAGE_SIZE,total)} / {total}" if total else ""
    page = _widget("MosaicUpdaterNativeInventory", {"rows": typed, "count-caption": count,
                  "advanced": window.advanced, "paging": total > PAGE_SIZE,
                  "previous": previous, "following": following})
    owner, fragment = ref(window), window._frag
    epoch, current_page = window.epoch, window.mine_page
    keys = frozenset((s, k) for s, k, _ in rows)

    def attached(widget):
        active = owner()
        if (_attached(active, widget, "mine", fragment) and active.epoch == epoch and
                active.mine_page == current_page):
            return active
        return None

    def compare(widget):
        active = attached(widget)
        if active is not None:
            active.read_inventory()

    def details(widget, section, key):
        active = attached(widget)
        if active is not None and (section, key) in keys:
            active.show_detail(section, key)

    def move(widget, direction):
        active = attached(widget)
        if active is not None and ((direction == -1 and previous) or (direction == 1 and following)):
            active.mine_move(direction)

    page.connect("compare-generation", compare)
    page.connect("open-record", details)
    page.connect("move-page", move)
    window.content.append(page)
    # This existing advanced form is deliberately not rewritten as part of the list migration.
    if window.advanced:
        anchor = _named(page, "inventory-advanced")
        if not isinstance(anchor, Gtk.Box):
            raise RuntimeError("Неверный контейнер расширенного редактора GTK.")
        from .recipe_editor import recipe_editor
        recipe_editor(window, anchor)
