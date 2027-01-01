"""One GTK window, main-thread rendering and cancellable background work."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import gi
gi.require_version("Gtk","4.0")
from gi.repository import Gio, GLib, Gtk
import backend
from .presentation import PAGES, DraftStore, channels, navigation_layout
from .widgets import actions, box, button, clear, label, name, theme, tr
from .pages import Pages
from .details import Details
from .operations import Operations
from .revisions import Revisions


class Window(Operations, Details, Pages, Gtk.ApplicationWindow):
    def __init__(self, app, directory):
        super().__init__(application=app,title=tr("Приложения Mosaic","Mosaic Applications"),
                         default_width=990,default_height=700)
        self.add_css_class("mosaic-apps")
        self.directory=Path(directory); self.model=None; self.catalog=None; self.updater=None
        self.lock={}; self.source_options=(); self.default_source="stable"; self.advanced=False
        self.route="overview"; self.epoch=0; self.disposed=False; self.loading=False
        self.tx=None; self.tx_busy=False; self.tx_stage=""; self.tx_info=None; self.tx_cancel=None
        self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix="mosaic-read")
        self.worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="mosaic-stage")
        self.rows=[]; self.offset=None; self.ticket=None; self.debounce=0; self.search_version=0
        self.group_filter=None;self.search_text=""; self.queried=False; self.fetching=False; self.detail_id=None
        self.inv=[]; self.inv_fetched=False; self.result_updates={}; self.extra={}
        self.conflicts=();self.resolutions={};self.mine_page=0;self.revisions=None
        self.last_error=""; self.draft_store=None; self.saved_draft=None; self.theme_mode="system"
        self._frag=None; self._layout=None; self._layout_refresh=0; self.last_status=""

        for key,*_ in PAGES:
            self.action(key,lambda k=key:self.navigate(k))
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_shell import attach_shell
            attach_shell(self,native_runtime.SHELL_LIBRARY)
        else:
            self.build_source_shell()
        self.action("search",self.search_focus)
        app.set_accels_for_action("win.search",["<Primary>f"])
        app.set_accels_for_action("win.changes",["<Primary>Return"])
        app.set_accels_for_action("win.overview",["<Alt>Home"])
        theme(self,self.theme_mode)
        self.connect("realize",self.realized); self.connect("close-request",self.closing)
        self.navigate("overview"); self.open_project(directory)

    def build_source_shell(self):
        """Stable window, retained until the Rust widget passes the packaged GUI gates."""
        self.frame=box(0); self.set_child(self.frame)
        toolbar=Gtk.Box(spacing=8); toolbar.add_css_class("chrome"); self.frame.append(toolbar)
        self.menu=Gtk.MenuButton(icon_name="open-menu-symbolic")
        name(self.menu,tr("Навигация","Navigation"))
        menu=Gio.Menu()
        self.nav={}
        for key,ru,en,icon in PAGES:
            menu.append(tr(ru,en),"win."+key)
        self.menu.set_menu_model(menu); toolbar.append(self.menu)
        # GTK CSD or the window manager already supplies the window title.
        toolbar.append(Gtk.Box(hexpand=True))
        self.queue_link=button("0",lambda:self.navigate("changes"))
        toolbar.append(self.queue_link)
        self.middle=Gtk.Box(hexpand=True,vexpand=True); self.frame.append(self.middle)
        self.sidebar=box(3); self.sidebar.add_css_class("rail")
        self.side_scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_width=220, width_request=220)
        self.side_scroll.set_child(self.sidebar); self.middle.append(self.side_scroll)
        for key,ru,en,icon in PAGES:
            b=button(tr(ru,en),lambda k=key:self.navigate(k),icon)
            nav_label=b.get_child().get_last_child()
            nav_label.set_wrap(False); nav_label.set_single_line_mode(True)
            b.set_size_request(-1,42)
            b.set_halign(Gtk.Align.FILL); self.sidebar.append(b); self.nav[key]=b
        self.scroll=Gtk.ScrolledWindow(hexpand=True,vexpand=True,hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        self.content=box(12); self.content.set_margin_start(16); self.content.set_margin_end(16)
        self.content.set_margin_top(16); self.content.set_margin_bottom(16)
        self.scroll.set_child(self.content); self.middle.append(self.scroll)
        self.status=label("","caption"); self.status.add_css_class("chrome"); self.frame.append(self.status)

    def action(self,key,fn):
        a=Gio.SimpleAction.new(key,None); a.connect("activate",lambda *_:fn()); self.add_action(a)

    def realized(self,*_):
        surface=self.get_surface()
        if surface:
            surface.connect("notify::width",self.queue_responsive)
            self.connect("notify::scale-factor",self.queue_responsive)
            self.queue_responsive()
            # Font/DPI changes need new measurement even at the same width.
            settings=self.get_settings()
            self._font_handlers=[(settings,settings.connect("notify::"+prop,self.queue_responsive))
                                 for prop in ("gtk-font-name","gtk-xft-dpi") if settings.find_property(prop)]

    def queue_responsive(self,*_):
        # GdkSurface width notifications may be emitted during GTK's layout
        # pass. Never invalidate that pass's measurement from its callback.
        if self.disposed or self._layout_refresh:return
        def refresh():
            self._layout_refresh=0
            if not self.disposed and self.get_surface():
                self.responsive(self.get_surface().get_width())
            return GLib.SOURCE_REMOVE
        self._layout_refresh=GLib.idle_add(refresh)

    def responsive(self,width):
        # With GTK_POLICY_NEVER GtkScrolledWindow's horizontal measure uses
        # the child minimum and ignores min-content-width (GTK 4.22.5).
        # An explicit widget size request makes the adaptive rail a real
        # allocation constraint, not just a property on the scroll container.
        # Measure the actual translated labels including theme padding rather
        # than guessing from character counts. Allow a non-overlay scrollbar.
        _,natural,_,_=self.sidebar.measure(Gtk.Orientation.HORIZONTAL,-1)
        scrollbar=self.side_scroll.get_vscrollbar()
        bar=scrollbar.measure(Gtk.Orientation.HORIZONTAL,-1)[1] if scrollbar else 0
        rail,compact=navigation_layout(width,natural+bar)
        if self.side_scroll.get_min_content_width()!=rail:
            self.side_scroll.set_min_content_width(rail)
        if self.side_scroll.get_size_request()[0]!=rail:
            self.side_scroll.set_size_request(rail,-1)
        if self._layout==compact:return
        focus=self.get_focus()
        nav_focus=bool(focus and (focus is self.sidebar or focus.is_ancestor(self.sidebar)))
        menu_focus=bool(focus and (focus is self.menu or focus.is_ancestor(self.menu)))
        self._layout=compact; self.side_scroll.set_visible(not compact); self.menu.set_visible(compact)
        if compact and nav_focus:self.menu.grab_focus()
        elif not compact and menu_focus:self.nav[self.route].grab_focus()

    def navigate(self,route):
        if route not in self.nav:return
        self.detail_id=None; self.route=route; self.render()
        adj=self.scroll.get_vadjustment(); adj.set_value(adj.get_lower())

    def render(self):
        if self.disposed:return
        self._frag=object(); clear(self.content)
        for key,b in self.nav.items():
            (b.add_css_class if key==self.route else b.remove_css_class)("current")
        page=next(p for p in PAGES if p[0]==self.route)
        self.content.append(label(tr(page[1],page[2]),"page-title"))
        if self.model is None and self.route not in ("settings","overview"):
            self.content.append(label(tr("Откройте рабочую копию во вкладке «Настройки».","Open a project in Settings.")))
        elif self.model and self.route in ("mine","catalog","groups","sources","updates") and any(
                "неверный тип" in problem for problem in self.model.plan().errors):
            self.content.append(label(tr("В проекте неверный тип поля. Исправьте указанные ошибки перед редактированием.","The project has invalid field types. Correct the listed errors before editing.")))
            self.content.append(button(tr("Показать диагностику","Show diagnostics"),lambda:self.navigate("changes")))
        elif self.detail_id is not None: self.detail_page(*self.detail_id)
        else: getattr(self,"page_"+self.route)()
        self.count_changes()

    def count_changes(self):
        n=(len(self.model.plan().changes) if self.model else 0)+len(self.extra)
        text=tr(f"Изменения · {n}",f"Changes · {n}")
        self.queue_link.set_child(label(text)); name(self.queue_link,text)

    def say(self,message,error=False):
        if self.disposed:return
        self.last_status=str(message)
        if error:self.last_error=str(message)
        self.status.set_text(str(message)[:1100])
        if hasattr(self.status,"announce"):
            self.status.announce(str(message)[:350],Gtk.AccessibleAnnouncementPriority.MEDIUM)

    def work(self,fn,done,fail=None,executor=None,where=None):
        epoch=self.epoch
        def finish(f):
            if self.disposed or epoch!=self.epoch or (where is not None and where is not self._frag):
                return GLib.SOURCE_REMOVE
            try: done(f.result())
            except Exception as exc:  # boundary for worker and GObject callbacks
                if fail: fail(exc)
                else:self.say(str(exc),True)
            return GLib.SOURCE_REMOVE
        f=(executor or self.pool).submit(fn)
        f.add_done_callback(lambda future:GLib.idle_add(finish,future))

    def open_project(self,path):
        if self.tx_busy or self.tx:
            self.say(tr("Сначала завершите подготовленный план.","Release the prepared plan first.")); return
        if self.model and (self.model.plan().changes or self.extra):
            self.say(tr("Сохраните или отмените текущую очередь перед сменой проекта.","Save or discard this queue before changing projects."));return
        if self.debounce: GLib.source_remove(self.debounce); self.debounce=0
        self.conflicts=(); self.resolutions={}; self.mine_page=0;self.group_filter=None
        self.epoch+=1; self.loading=True; self.model=None; self.saved_draft=None
        self.inv=[]; self.inv_fetched=False; self.rows=[]; self.queried=False; self.search_text=""
        self.search_version+=1; self.fetching=False; self.ticket=None; self.offset=None
        self.result_updates={}; self.extra={}; self.detail_id=None
        self.directory=Path(path).expanduser()
        self.say(tr("Открываю проект…","Opening project…")); self.render()
        def read():
            from apps_catalog import Catalog
            from apps_updates import Updates
            from project_model import ProjectModel
            entered=Path(path).expanduser().absolute()
            if any(p.is_symlink() for p in (entered,*entered.parents)):raise ValueError(tr("Откройте проект по настоящему пути, без символических ссылок.","Open the real project path without symbolic links."))
            root=backend.config_directory(path)
            from project_storage import decode,read_at,DIR
            import os
            fd=os.open(root,DIR)
            try:lock=decode(read_at(fd,"flake.lock")[0])
            finally:os.close(fd)
            ch=channels(lock)
            m=ProjectModel.open(root,channels=ch)
            store=DraftStore(root)
            try: draft,warning=store.read(),""
            except (OSError,ValueError) as e: draft,warning=None,str(e)
            return root,lock,ch,m,Catalog(root),Updates(root),store,draft,warning
        def done(data):
            (self.directory,self.lock,self.source_options,self.model,self.catalog,self.updater,
             self.draft_store,self.saved_draft,warning)=data
            self.revisions=Revisions(self.directory)
            self.loading=False; self.last_error=""; self.default_source="stable" if "stable" in self.source_options else next(iter(self.source_options),"")
            self.say(warning or tr("Проект открыт. Файлы не изменены.","Project open. No files changed."),bool(warning)); self.render()
        def fail(exc):
            self.loading=False; self.say(str(exc),True); self.render()
        self.work(read,done,fail)

    def mutate(self,op,restore=False):
        if self.model is None:return
        if self.saved_draft and not restore:
            self.say(tr("Сначала восстановите или удалите сохранённый черновик в «Обзоре».","Restore or discard the recovered draft in Overview first."));return
        try:
            op()
            self.inv_fetched=False;self.inv=[]
            try:self.persist()
            except (OSError,ValueError) as err:
                self.render();self.say(tr("В очереди, но не сохранено для восстановления: ","Queued, but crash recovery could not be saved: ")+str(err),True);return
            self.say(tr("Очередь обновлена. Рабочая копия и система не изменены.","Queue updated. The project and system are unchanged."))
            self.render()
        except (ValueError,RuntimeError,OSError,TypeError) as e:
            self.say(str(e),True)

    def persist(self):
        if self.model.plan().changes: self.draft_store.write(self.model.dump_draft())
        else:self.draft_store.clear()
        self.saved_draft=None

    def ask(self,title,detail,accept):
        dlg=Gtk.MessageDialog(transient_for=self,modal=True,text=title,secondary_text=detail)
        dlg.add_button(tr("Отмена","Cancel"),Gtk.ResponseType.CANCEL)
        dlg.add_button(tr("Продолжить","Continue"),Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.CANCEL)
        def answer(d,code):
            d.close()
            if code==Gtk.ResponseType.OK:accept()
        dlg.connect("response",answer);dlg.present()

    def search_focus(self):
        self.navigate("catalog")
        if self.model and getattr(self,"search_entry",None) and self.search_entry.get_root() is self:self.search_entry.grab_focus()

    def closing(self,*_):
        if self.tx_busy:
            self.say(tr("Сначала отмените ожидание на странице «Изменения».","Cancel the running operation in Changes first."))
            return True
        if self.extra and not getattr(self,"_close_approved",False):
            def close_anyway():self._close_approved=True;self.close()
            self.ask(tr("Закрыть окно?","Close window?"),tr("Выбранные обновления нескольких файлов не сохраняются после закрытия. Обычный черновик останется.","Multi-file update selections are session-only. Your manifest draft will be retained."),close_anyway);return True
        if self.tx:self.tx.close();self.tx=None
        self.disposed=True; self.epoch+=1
        if self._layout_refresh:GLib.source_remove(self._layout_refresh);self._layout_refresh=0
        for settings,handler in getattr(self,"_font_handlers",[]):settings.disconnect(handler)
        self._font_handlers=[]
        if self.debounce:GLib.source_remove(self.debounce)
        self.pool.shutdown(wait=False,cancel_futures=True);self.worker.shutdown(wait=False,cancel_futures=True)
        return False
