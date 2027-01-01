"""Workspace routes and read-only views. No browsing callback saves a project."""
import json
from pathlib import Path
from gi.repository import Gio, GLib, Gtk
from .presentation import DEBOUNCE_MS, PAGE_SIZE, lock_inputs, pretty, records
from .widgets import actions, box, button, clear, combo, disclosure, entry, group, label, name, theme, tr


class Pages:
    def page_overview(self):
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_shell import attach_overview
            return attach_overview(self)
        group(self.content,tr("Рабочая копия","Project folder"),str(self.directory))
        gen=Path("/run/current-system")
        group(self.content,tr("Активное поколение","Active generation"),
              str(gen.resolve()) if gen.is_symlink() else tr("Не удалось подтвердить","Not verified"))
        if self.last_error:group(self.content,tr("Последняя ошибка","Last error"),self.last_error)
        if self.saved_draft:
            row=group(self.content,tr("Найден сохранённый черновик","Recovered draft available"),
                tr("Восстановление вернёт изменения в очередь, не применяя их.","Restore to the queue without applying changes."))
            row.append(actions(button(tr("Восстановить черновик","Restore draft"),lambda:self.mutate(lambda:self.model.restore_draft(self.saved_draft),restore=True)),
                button(tr("Удалить черновик","Discard draft"),lambda:self.ask(tr("Удалить черновик?","Discard draft?"),tr("Проект не изменится.","The project will not change."),self.drop_recovered))))
        group(self.content,tr("Как вносить изменения","Working with changes"),
              tr("Добавьте приложения в очередь. Перед записью сравните исходный и предлагаемый файлы. Сохранение не переключает поколение.",
                 "Queue the apps you want. Review the proposed changes before saving. Saving never switches the active generation."))
        self.content.append(actions(button(tr("Найти приложение","Find an application"),self.search_focus,"system-search-symbolic"),
                            button(tr("Проверить обновления","Check updates"),lambda:self.navigate("updates")),
                            button(tr("Журнал","History"),lambda:self.navigate("history"))))

    def drop_recovered(self):
        self.draft_store.clear();self.saved_draft=None;self.render()

    def page_catalog(self):
        import native_runtime
        from .native_catalog import catalog_groups
        ids,captions=catalog_groups(self.model.document)
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_catalog import attach_catalog
            return attach_catalog(self,ids,captions)
        self.search_entry=name(Gtk.Entry(text=self.search_text,placeholder_text=tr("Найти приложение или pkgs.атрибут","Search for an application or pkgs.attribute")),tr("Поиск по закреплённым источникам","Search pinned sources"))
        self.content.append(self.search_entry)
        self.search_entry.connect("changed",self.search_changed)
        self.search_entry.connect("activate",lambda *_:self.submit_search())
        self.catalog_results=box(6)
        selector=name(Gtk.DropDown.new_from_strings(captions),tr("Группа результатов","Result group"))
        selector.set_selected(ids.index(self.group_filter) if self.group_filter in ids else 0)
        def selected(control,*_):
            self.group_filter=ids[control.get_selected()];self.display_results()
        selector.connect("notify::selected",selected);self.content.append(selector)
        self.content.append(self.catalog_results);self.display_results()

    def search_changed(self,e):
        self.search_text=e.get_text(); self.search_version+=1
        self.ticket=self.catalog.begin(self.search_text); self.rows=[];self.offset=None;self.queried=False;self.fetching=False
        if self.debounce: GLib.source_remove(self.debounce);self.debounce=0
        self.display_results()
        if self.search_text.strip(): self.debounce=GLib.timeout_add(DEBOUNCE_MS,self.submit_search)

    def submit_search(self):
        if self.debounce:GLib.source_remove(self.debounce);self.debounce=0
        if self.ticket and self.search_text.strip() and not self.fetching:self.fetch_page(0)
        return GLib.SOURCE_REMOVE

    def fetch_page(self,offset):
        cat,ticket=self.catalog,self.ticket;self.fetching=True;self.display_results()
        def done(data):
            if self.ticket!=ticket or not cat.current(ticket):return
            self.fetching=False;self.queried=True
            if data is not None:
                self.rows=(self.rows if offset else [])+data["rows"];self.offset=data["next_offset"]
            if self.route=="catalog" and not self.detail_id:self.display_results()
        def fail(exc):
            if self.ticket==ticket and cat.current(ticket):
                done(None);self.say(str(exc),True)
        self.work(lambda:cat.page(ticket,offset,PAGE_SIZE),done,fail)

    def display_results(self):
        import native_runtime
        from .native_catalog import catalog_snapshot, catalog_is_attached, display_native_catalog
        if native_runtime.SHELL_LIBRARY is not None and not catalog_is_attached(self):return
        doc=self.model.document if self.model and self.search_text.strip() else {}
        saved=self.model.baseline_document if self.model and self.search_text.strip() else {}
        rows,tail=catalog_snapshot(self.search_text,self.rows,doc,saved,self.group_filter,self.fetching,self.offset,self.queried)
        if native_runtime.SHELL_LIBRARY is not None:return display_native_catalog(self,rows,tail)
        pane=self.catalog_results;clear(pane)
        for key,body in rows:
            row=group(pane,key,body)
            row.append(button(tr("Открыть карточку","Open details")+" · "+key,lambda k=key:self.show_detail("catalog",k)))
        if tail=="hint":pane.append(label(tr("Ищите по имени, например vlc. Допустимы вложенные атрибуты.","Search by package name, for example vlc. Nested attributes are supported."),"caption"))
        elif tail=="searching":pane.append(label(tr("Идёт поиск…","Searching…")))
        elif tail=="more":pane.append(button(tr("Показать ещё","Show more"),lambda:self.fetch_page(self.offset)))
        elif tail=="no-results":pane.append(label(tr("Ничего не найдено.","No results.")))

    def page_mine(self):
        import native_runtime
        from .native_catalog import mine_snapshot
        rows,self.mine_page,total=mine_snapshot(self.model.document,self.model.baseline_document,self.inv,self.mine_page)
        start=self.mine_page*PAGE_SIZE
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_catalog import attach_inventory
            return attach_inventory(self,rows,start,total)
        self.content.append(button(tr("Сверить с активным поколением","Compare with active generation"),self.read_inventory))
        if not total:self.content.append(label(tr("Нет записей. Найдите приложение в каталоге.","No entries. Find an application in the catalogue.")))
        if self.advanced:
            from .recipe_editor import recipe_editor
            recipe_editor(self,self.content)
        if total:self.content.append(label(tr("Записи: ","Records: ")+f"{start+1}–{min(start+PAGE_SIZE,total)} / {total}","caption"))
        for s,k,body in rows:
            row=group(self.content,k,body)
            row.append(button(tr("Открыть","Details")+" · "+k,lambda s=s,k=k:self.show_detail(s,k)))
        if total>PAGE_SIZE:
            prev=button(tr("Назад · страница","Previous page"),lambda:self.mine_move(-1))
            nxt=button(tr("Дальше · страница","Next page"),lambda:self.mine_move(1))
            prev.set_sensitive(start>0);nxt.set_sensitive(start+PAGE_SIZE<total)
            self.content.append(actions(prev,nxt))

    def mine_move(self,n):self.mine_page+=n;self.render();self.scroll.get_vadjustment().set_value(0)

    def read_inventory(self):
        from apps_catalog import inventory
        from .desktops import desktop_records
        src=self.directory; base=self.model.baseline_document; draft=self.model.document
        self.say(tr("Проверяю происхождение и активное поколение…","Checking package origins and active generation…"))
        def done(rows):
            if self.model.document!=draft:return
            self.inv=rows;self.inv_fetched=True
            diag=next((x.get("diagnostic") for x in rows if x.get("diagnostic")),None)
            self.say(diag or tr("Сведения о поколении обновлены.","Generation details refreshed."),bool(diag))
            if self.route=="mine":self.render()
        self.work(lambda:inventory(src,base,draft,desktop_records()),done)

    def page_sources(self):
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_updates import attach_sources
            return attach_sources(self)
        for key,node in lock_inputs(self.lock).items():
            card=group(self.content,key,node.get("rev") or tr("Ревизия неизвестна","Unknown revision"))
            disclosure(card,tr("Закрепление flake.lock","Lock details"),pretty(node))
        for s,k,v in records(self.model.document):
            if s in ("local","appImages","editor","shell","runtime","updater") or (s=="packages" and isinstance(v,dict) and v.get("type","nixpkgs")!="nixpkgs"):
                self.content.append(button(k+" · "+s,lambda s=s,k=k:self.show_detail(s,k)))

    def page_groups(self):
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_groups import attach_groups
            return attach_groups(self)
        groups={};roles={}
        for k,r in self.model.document.get("packages",{}).items():
            if isinstance(r,dict):
                groups.setdefault(r.get("group"),[]).append(k)
                if isinstance(r.get("role"),str):roles.setdefault(r["role"],[]).append(k)
        for key,members in sorted(groups.items(),key=lambda i:i[0] or ""):
            card=group(self.content,key or tr("Без группы","Ungrouped"),", ".join(sorted(members)))
            if key:
                exp=Gtk.Expander(label=tr("Переименовать группу","Rename group")); form=box();exp.set_child(form);card.append(exp)
                e=entry(form,tr("Новое имя","New name"),key)
                form.append(button(tr("Добавить в очередь","Queue rename"),lambda k=key,e=e:self.mutate(lambda:self.model.rename_group(k,e.get_text().strip()))))
        for key,members in sorted(roles.items()):group(self.content,tr("Роль: ","Role: ")+key,", ".join(sorted(members)))
        for s in ("modules","desktopModules"):
            if s in self.model.document:disclosure(self.content,s,pretty(self.model.document[s]))
        if not groups and not roles:self.content.append(label(tr("Группы и роли не заданы.","No groups or roles declared.")))

    def page_updates(self):
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_updates import attach_updates
            return attach_updates(self)
        self.content.append(label(tr("Проверки сравнивают источники во временной копии. Ничего не записывается автоматически.","Checks compare source revisions in a temporary copy. Nothing is written automatically."),"caption"))
        p=group(self.content,tr("Каналы nixpkgs","nixpkgs channels")); channel=combo(p,tr("Вход flake","Flake input"),self.source_options,self.default_source)
        p.append(button(tr("Сравнить канал","Compare channel"),lambda:self.update_check("channel",channel())))
        p=group(self.content,tr("Отдельный релиз","Individual release")); release=entry(p,tr("Ключ записи","Record key"))
        p.append(button(tr("Проверить релиз","Check release"),lambda:self.update_check("release",release.get_text().strip())))
        p=group(self.content,tr("Оболочка","Shell")); p.append(button(tr("Проверить ветку оболочки","Check shell branch"),lambda:self.update_check("shell","shell")))
        for key,r in self.result_updates.items():
            text=f"{r.get('current') or '—'} → {r.get('latest') or '—'}"
            p=group(self.content,key,text+"   ·   "+str(r.get("status","")))
            if r.get("error"):p.append(label(r["error"],"caption"))
            if r.get("last_success"):p.append(label(tr("Последняя успешная проверка: ","Last successful check: ")+str(r["last_success"])))
            if r.get("affected"):disclosure(p,tr("Затронутые пакеты","Affected packages"),pretty(r["affected"]))
            if r.get("changes"):
                disclosure(p,tr("Предложенные изменения","Proposed changes"),pretty(r["changes"]))
                p.append(button(tr("В очередь","Queue update"),lambda k=key,r=r:self.stage_update(k,r)))

    def update_check(self,kind,key):
        if not key:return
        src=self.updater; k=kind+" / "+key
        self.say(tr("Проверяю источник…","Checking source…"))
        def done(result):
            if result.get("status")=="stale":return
            self.result_updates[k]=result
            self.say(tr("Сравнение готово.","Comparison ready."))
            if self.route=="updates":self.render()
        self.work(lambda:src.check_shell() if kind=="shell" else (src.check_channel(key) if kind=="channel" else src.check_release(key)),done)

    def page_settings(self):
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_settings import attach_settings
            return attach_settings(self)
        p=group(self.content,tr("Рабочая копия","Working copy"))
        path=entry(p,tr("Папка проекта","Project folder"),str(self.directory))
        p.append(actions(button(tr("Открыть","Open"),lambda:self.open_project(path.get_text())),button(tr("Выбрать папку…","Choose folder…"),self.choose_directory)))
        if self.model:
            p=group(self.content,tr("Параметры окна","Window preferences"),tr("Действуют в этом окне, не изменяют проект.","Apply to this window only; do not modify the project."))
            c=combo(p,tr("Канал по умолчанию","Default channel"),self.source_options,self.default_source)
            t=combo(p,tr("Тема","Theme"),("system","dark","light"),self.theme_mode)
            advanced=Gtk.CheckButton(label=tr("Расширенный редактор","Advanced editor"),active=self.advanced)
            p.append(advanced)
            def apply():
                self.default_source=c();self.theme_mode=t();theme(self,self.theme_mode);self.advanced=advanced.get_active()
                self.say(tr("Параметры окна изменены.","Window preferences updated."))
            p.append(button(tr("Сохранить параметры окна","Use these preferences"),apply))
            p.append(button(tr("Очистить кеш поиска","Clear search cache"),self.clear_search_cache))
            p.append(label(tr("Ограничения сборки задаёт Nix daemon. Это окно не меняет системные настройки.","Build limits are managed by the Nix daemon. This window does not change system settings."),"caption"))

    def clear_search_cache(self):
        from apps_catalog import Catalog
        self.catalog.begin("");self.catalog=Catalog(self.directory)
        self.search_text="";self.rows=[];self.offset=None;self.ticket=None;self.fetching=False;self.queried=False
        self.say(tr("Кеш поиска очищен.","Search cache cleared."))

    def choose_directory(self):
        dlg=Gtk.FileChooserNative.new(tr("Папка проекта","Project folder"),self,Gtk.FileChooserAction.SELECT_FOLDER,tr("Открыть","Open"),tr("Отмена","Cancel"))
        def done(d,response):
            if response==Gtk.ResponseType.ACCEPT and d.get_file() and d.get_file().get_path():self.open_project(d.get_file().get_path())
            d.destroy()
        dlg.connect("response",done);dlg.show()
