"""Bind the installed Rust GTK shell by public GType, preserving normal GTK ownership."""
import ctypes
from gi.repository import GObject, Gtk
from .presentation import PAGES

_module = None

def attach_shell(window, immutable_library):
    global _module
    if _module is None:
        # An absolute Nix Store constant from package.nix, never user-supplied.
        module = ctypes.CDLL(immutable_library)
        register = module.mosaic_updater_register_shell_v1
        register.argtypes, register.restype = [], ctypes.c_int
        if register() != 1:
            raise RuntimeError("Не удалось зарегистрировать нативное окно GTK.")
        _module = module  # keep the module alive for the lifetime of the GType

    frame = GObject.new(GObject.type_from_name("MosaicUpdaterNativeShell"))
    if not isinstance(frame,Gtk.Box):
        raise RuntimeError("Неизвестный тип нативного окна GTK.")
    window.frame = frame
    refs = {}
    pending = [frame]
    while pending:
        widget = pending.pop()
        name = widget.get_name()
        if name.startswith("mosaic-apps-"):
            refs[name.removeprefix("mosaic-apps-")] = widget
        child = widget.get_first_child()
        while child is not None:
            pending.append(child)
            child = child.get_next_sibling()
    for key in ("menu","title_label","queue_link","middle","sidebar","side_scroll","scroll","content","status"):
        setattr(window,key,refs[key])
    window.nav = {k:refs["nav-"+k] for k,*_ in PAGES}
    window.set_child(frame)


def attach_overview(window):
    """Display an immutable snapshot, with only explicit intent callbacks.

    Native widgets have no access to the project model, filesystem or drafts.
    Old pages can outlive a render; only the currently attached one may act.
    """
    from pathlib import Path
    from weakref import ref
    gen = Path("/run/current-system")
    generation = str(gen.resolve()) if gen.is_symlink() else ""
    page = GObject.new(GObject.type_from_name("MosaicUpdaterNativeOverview"), **{
        "project-folder": str(window.directory),
        "active-generation": generation,
        "last-error": window.last_error,
        "recovered-draft": bool(window.saved_draft),
    })
    if not isinstance(page, Gtk.Box):
        raise RuntimeError("Неизвестный тип нативной страницы GTK.")
    owner = ref(window)

    def dispatch(widget, intent):
        active = owner()
        if (active is None or active.disposed or active.route != "overview" or
                widget.get_parent() is not active.content):
            return
        if intent == "restore-draft" and active.saved_draft:
            active.mutate(lambda: active.model.restore_draft(active.saved_draft), restore=True)
        elif intent == "discard-draft" and active.saved_draft:
            from .presentation import tr
            store, draft = active.draft_store, active.saved_draft

            def discard_confirmed():
                # The modal authorizes this recovered draft, not a future project.
                if not active.disposed and active.draft_store is store and active.saved_draft == draft:
                    active.drop_recovered()

            active.ask(tr("Удалить черновик?", "Discard draft?"),
                       tr("Проект не изменится.", "The project will not change."),
                       discard_confirmed)
        elif intent == "find-application":
            active.search_focus()
        elif intent == "check-updates":
            active.navigate("updates")
        elif intent == "open-history":
            active.navigate("history")

    for intent in ("restore-draft", "discard-draft", "find-application", "check-updates", "open-history"):
        page.connect(intent, dispatch, intent)
    window.content.append(page)
