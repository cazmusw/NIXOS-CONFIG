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
