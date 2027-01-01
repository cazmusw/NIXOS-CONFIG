"""Native controls; explicitly named entries, wrapped text, no markup from the project."""
from gi.repository import Gdk, Gtk, Pango

from .presentation import tr

def box(space=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=space)

def label(text, style=None, select=False):
    item=Gtk.Label(label=str(text),halign=Gtk.Align.FILL,xalign=0,wrap=True,selectable=select)
    item.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if style: item.add_css_class(style)
    return item

def name(widget,text):
    widget.update_property([Gtk.AccessibleProperty.LABEL],[str(text)])
    return widget

def button(text,action,icon=None):
    item=Gtk.Button()
    if icon:
        row=Gtk.Box(spacing=8); row.append(Gtk.Image.new_from_icon_name(icon))
        row.append(label(text)); item.set_child(row); name(item,text)
    else:
        item.set_child(label(text)); name(item,text)
    item.connect("clicked",lambda *_:action())
    return item

def actions(*widgets):
    flow=Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False,
                     column_spacing=6,row_spacing=4,min_children_per_line=1,max_children_per_line=6)
    for widget in widgets: flow.insert(widget,-1)
    return flow

def clear(widget):
    while child:=widget.get_first_child(): widget.remove(child)

def entry(form,title,value=""):
    form.append(label(title,"caption"))
    edit=Gtk.Entry(text=str(value or ""),hexpand=True)
    name(edit,title); form.append(edit)
    return edit

def combo(form,title,values,current=None):
    options=list(dict.fromkeys(str(v) for v in values))
    control=Gtk.DropDown.new_from_strings(options)
    if current in options: control.set_selected(options.index(current))
    control.set_hexpand(True); control.set_halign(Gtk.Align.FILL)
    form.append(label(title,"caption")); form.append(name(control,title))
    return lambda: (control.get_selected_item().get_string() if control.get_selected_item() else "")

def group(parent,title,body=None):
    card=box(6); card.add_css_class("record")
    card.append(label(title,"section-title"))
    if body: card.append(label(body,"caption"))
    parent.append(card); return card

def disclosure(parent,title,text):
    exp=Gtk.Expander(label=title); exp.set_child(label(text,"code",True)); parent.append(exp)
    return exp

# Palette of crates/mosaic-files/src/explorer-{dark,light}.css at 18522434.
# Keep text stronger than the theme's decorative accent on light surfaces.
TOKENS={
    "dark": ("#191919","#242424","#202226","#333333","#f5f5f5","#c9c9c9","#f2f2f2","#77d1ff"),
    "light":("#ffffff","#f7f7f7","#f3f3f3","#e0e0e0","#171717","#3f3f3f","#171717","#00486e"),
}

def theme(window,mode):
    if mode=="system":
        settings=Gtk.Settings.get_default()
        dark=settings.get_property("gtk-application-prefer-dark-theme") or "dark" in (settings.get_property("gtk-theme-name") or "").lower()
        # GTK >= 4.20: compositor preference, including through portals.
        if settings.find_property("gtk-interface-color-scheme"):
            scheme=settings.get_property("gtk-interface-color-scheme")
            dark=dark or "dark" in getattr(scheme,"value_nick","")
        mode="dark" if dark else "light"
    canvas,card,nav,selected,ink,muted,focus,accent=TOKENS[mode]
    css=f"""
    .mosaic-apps {{background:{canvas};color:{ink};font-family:"Segoe UI","Noto Sans",sans-serif;}}
    .mosaic-apps .chrome,.mosaic-apps .rail {{background:{nav};color:{ink};padding:8px;}}
    .mosaic-apps .record {{padding:12px;background:{card};border-radius:4px;}}
    .mosaic-apps label {{color:{ink};}}
    .mosaic-apps .caption {{color:{muted};}}
    .mosaic-apps .page-title {{font-size:1.42em;font-weight:600;}}
    .mosaic-apps .section-title {{font-size:1.08em;font-weight:600;}}
    .mosaic-apps .code {{font-family:monospace;}}
    .mosaic-apps button,.mosaic-apps entry,.mosaic-apps dropdown>button {{
      color:{ink};background-image:none;background-color:{card};box-shadow:none;
      text-shadow:none;border-radius:4px;padding:4px 8px;min-height:28px;}}
    .mosaic-apps button:hover,.mosaic-apps .current {{background:{selected};}}
    .mosaic-apps .rail button {{border-left:3px solid transparent;}}
    .mosaic-apps .rail button.current {{border-left-color:{accent};}}
    .mosaic-apps :focus-visible {{outline:3px solid {focus};outline-offset:-3px;}}
    .mosaic-apps flowboxchild {{padding:0;}}
    """
    provider=Gtk.CssProvider(); provider.load_from_data(css.encode())
    display=window.get_display()
    if getattr(window,"provider",None): Gtk.StyleContext.remove_provider_for_display(display,window.provider)
    Gtk.StyleContext.add_provider_for_display(display,provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window.provider=provider
