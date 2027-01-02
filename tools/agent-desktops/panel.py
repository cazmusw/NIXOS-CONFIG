"""Private GTK viewer for existing desktops. Polls only while the panel is open."""
import base64
import json
import socket
import threading
from pathlib import Path
import gi
gi.require_version("Gtk","4.0")
gi.require_version("Gdk","4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

def request(path,op):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        s.connect(str(path))
        s.sendall(op)
        with s.makefile("rb") as f:
            return json.loads(f.read(4_000_000))

class Viewer:
    def __init__(self,app,runtime):
        self.runtime=runtime
        self.win=Gtk.ApplicationWindow(application=app,title="Рабочие столы агентов")
        self.win.set_default_size(700,555)
        bar=Gtk.HeaderBar()
        bar.set_title_widget(Gtk.Label(label="VibeShell   ·   Рабочие столы агентов"))
        self.win.set_titlebar(bar)
        scroll=Gtk.ScrolledWindow()
        self.win.set_child(scroll)
        self.body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=16)
        for side in ["top","bottom","start","end"]:
            getattr(self.body,"set_margin_"+side)(20)
        scroll.set_child(self.body)
        self.empty=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,
                           valign=Gtk.Align.CENTER,vexpand=True)
        self.empty.append(Gtk.Label(label="Нет активных столов",css_classes=["title-1"]))
        self.empty.append(Gtk.Label(label="Стол появится здесь, когда агент вызовет desktop_start.\nПросмотр не продлевает время сеанса.",justify=Gtk.Justification.CENTER,css_classes=["dim-label"]))
        self.body.append(self.empty)
        self.cards={}
        self.busy=False
        self.win.present()
        self.tick()
        GLib.timeout_add(1250,self.tick)

    def card(self,path):
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9)
        title=Gtk.Label(xalign=0,hexpand=True,css_classes=["heading"])
        status=Gtk.Label(xalign=1,css_classes=["dim-label"])
        row=Gtk.Box(spacing=8)
        row.append(title)
        row.append(status)
        box.append(row)
        image=Gtk.Picture()
        image.set_size_request(320,270)
        image.set_content_fit(Gtk.ContentFit.CONTAIN)
        box.append(image)
        actions=Gtk.Box(spacing=10)
        folder=Gtk.Button(label="Файлы проекта")
        folder.connect("clicked",lambda *_:Gio.AppInfo.launch_default_for_uri(
            (Path.home()/"Documents/AgentWorkspaces"/path.stem).as_uri(),None))
        stop=Gtk.Button(label="Остановить",css_classes=["destructive-action"])
        def confirm(btn):
            if btn.get_label()=="Остановить":
                btn.set_label("Закрыть все окна?")
                GLib.timeout_add(4000,lambda:btn.set_label("Остановить"))
            else:
                threading.Thread(target=self.stop,args=(path,),daemon=True).start()
        stop.connect("clicked",confirm)
        actions.append(folder)
        actions.append(Gtk.Label(label=path.stem[:8],hexpand=True,css_classes=["dim-label"]))
        actions.append(stop)
        box.append(actions)
        self.body.append(box)
        return box,title,status,image

    def stop(self,path):
        try:
            request(path,b"S")
        except (OSError,ValueError):
            pass

    def tick(self):
        if not self.win.get_visible():
            return False
        if not self.busy:
            self.busy=True
            threading.Thread(target=self.poll,daemon=True).start()
        return True

    def poll(self):
        frames={}
        for path in sorted(self.runtime.glob("*.sock")):
            try:
                frames[path]=request(path,b"P")
            except (OSError,ValueError):
                if path.exists():
                    frames[path]=None
        GLib.idle_add(self.paint,frames)

    def paint(self,frames):
        self.busy=False
        for path in self.cards.keys()-frames.keys():
            self.body.remove(self.cards.pop(path)[0])
        self.empty.set_visible(not frames)
        for path,f in frames.items():
            if path not in self.cards:
                self.cards[path]=self.card(path)
            _,title,status,image=self.cards[path]
            if not f:
                status.set_text("Ожидание ответа…")
                continue
            title.set_text(f["label"])
            m,s=divmod(f["idle_remaining"],60)
            status.set_text(f'{f["width"]} × {f["height"]}    ·    До остановки {m:02}:{s:02}')
            try:
                image.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(f["png"]))))
            except (GLib.Error,ValueError):
                status.set_text("Кадр недоступен")
        return False

def show(runtime):
    app=Gtk.Application(application_id="org.mosaic.AgentDesktops")
    def activate(app):
        if app.get_active_window():
            app.get_active_window().present()
        else:
            app.viewer=Viewer(app,runtime)
    app.connect("activate",activate)
    app.run([])
