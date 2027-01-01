"""Bind the real Rust Settings GType to the existing, unprivileged controller."""
from weakref import ref
from gi.repository import GObject, Gtk
from .widgets import theme, tr


def attach_settings(window):
    page = GObject.new(GObject.type_from_name("MosaicUpdaterNativeSettings"), **{
        "project-folder": str(window.directory),
        "has-model": window.model is not None,
        "source-options": list(window.source_options),
        "default-source": window.default_source,
        "theme-mode": window.theme_mode,
        "advanced": window.advanced,
    })
    if not isinstance(page, Gtk.Box):
        raise RuntimeError("Неизвестный тип нативной страницы GTK.")
    owner, fragment = ref(window), window._frag

    def attached(widget):
        current = owner()
        if (current is None or current.disposed or current.route != "settings" or
                current._frag is not fragment or widget.get_parent() is not current.content or
                widget.get_root() is not current):
            return None
        return current

    def open_project(widget, path):
        if (current := attached(widget)) is not None:
            current.open_project(path)

    def choose_directory(widget):
        if (current := attached(widget)) is not None:
            current.choose_directory()

    def preferences(widget, source, mode, advanced):
        current = attached(widget)
        if current is None or current.model is None:
            return
        if mode not in ("system", "dark", "light") or source not in (current.source_options or ("",)):
            return
        current.default_source = source
        current.theme_mode = mode
        theme(current, mode)
        current.advanced = advanced
        current.say(tr("Параметры окна изменены.", "Window preferences updated."))

    def clear_cache(widget):
        current = attached(widget)
        if current is not None and current.model is not None:
            current.clear_search_cache()

    page.connect("open-project", open_project)
    page.connect("choose-directory", choose_directory)
    page.connect("use-preferences", preferences)
    page.connect("clear-search-cache", clear_cache)
    window.content.append(page)
