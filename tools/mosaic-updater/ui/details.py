"""Application details and typed forms. JSON is inspectable, never an executable editor."""
import json
from pathlib import Path
from gi.repository import Gio, Gtk
from .presentation import catalogue_records, pretty, records
from .typed_fields import paired_release
from .widgets import actions, box, button, combo, disclosure, entry, group, label, name, tr


class Details:
    def show_detail(self,section,key):
        self.detail_id=(section,key);self.render();self.scroll.get_vadjustment().set_value(0)

    def detail_page(self,section,key):
        self.content.append(button(tr("Назад","Back"),lambda:self.navigate(self.route),"go-previous-symbolic"))
        doc=self.model.document; base=self.model.baseline_document
        mine={(s,k):v for s,k,v in records(doc)}; saved={(s,k):v for s,k,v in records(base)}
        row=next((r for r in self.rows if r["attribute"]==key),{}) if section=="catalog" else {}
        if section=="catalog":
            refs=catalogue_records(doc,key)
            if len(refs)>1:
                group(self.content,key,tr("Несколько записей проекта используют этот атрибут. Выберите точный ключ.","Several project entries use this attribute. Choose the exact key."))
                for target,name_ in refs:
                    self.content.append(button(target+" / "+name_,lambda s=target,k=name_:self.show_detail(s,k)))
                return
            if refs:section,key=refs[0]
            elif ("packages",key) in mine:
                self.content.append(button(tr("Ключ занят другой записью: ","Key already belongs to a different entry: ")+key,lambda:self.show_detail("packages",key)))
                return
        rec=mine.get((section,key)); old=saved.get((section,key)); props=rec if isinstance(rec,dict) else {}
        inv=next((r for r in self.inv if r["section"]==section and r["key"]==key),{})
        if inv.get("diagnostic"):self.content.append(label(inv["diagnostic"],"caption"))
        heading=group(self.content,props.get("title") or inv.get("title") or key,section+" · "+key)
        heading.prepend(Gtk.Image(icon_name="application-x-executable-symbolic",halign=Gtk.Align.START))
        unknown=tr("неизвестно","unknown")
        source=doc.get("choices",{}).get(key) or props.get("source") or row.get("preferred") or self.default_source
        active=inv.get("version") or unknown
        configured=inv.get("configured_version") or ((old or {}).get("expectedVersion") or (old or {}).get("version") if isinstance(old,dict) else None) or unknown
        heading.append(label(tr("Активная версия: ","Active version: ")+str(active)+"\n"+tr("В проекте: ","In project: ")+str(configured)))
        if rec!=old:heading.append(label(tr("Есть изменение в очереди","Change queued")))
        can_launch=inv.get("active") is True
        if can_launch:
            for ident in inv.get("desktop_ids",[]):
                heading.append(button(tr("Запустить: ","Launch: ")+ident,lambda i=ident:self.launch_record(section,key,i)))
        if section in ("catalog","packages","choices"):
            meta=group(self.content,tr("Закреплённый источник","Pinned source"))
            attr=props.get("attribute",key); select=combo(meta,tr("Источник карточки","Card source"),self.source_options,source)
            out=label("","caption",True); meta.append(out)
            def fetch():
                src=select()
                if not src:return
                tag=object();out._request=tag;out.set_text(tr("Получение сведений…","Retrieving details…"))
                def done(data):
                    if out._request is not tag:return
                    fields=((tr("Доступная версия","Available version"),data.get("version")),
                            (tr("Доступность","Availability"),tr("Доступно","Available") if data.get("available") else data.get("reason") or unknown),
                            (tr("Описание","Description"),data.get("description")),
                            (tr("Лицензия","License"),data.get("license")),(tr("Сайт проекта","Homepage"),data.get("homepage")),(tr("Команда запуска","Launch command"),data.get("mainProgram")))
                    out.set_text("\n".join(f"{n}: {', '.join(str(x) for x in v) if isinstance(v,list) else v or unknown}" for n,v in fields))
                self.work(lambda:self.catalog.card(attr,src),done,lambda e:out.set_text(str(e)) if out._request is tag else None,where=self._frag)
            meta.append(button(tr("Сверить источник","Show source details"),fetch));fetch()

        if section=="catalog" and not row.get("protected"):
            opts=tuple(s for s in self.source_options if s in row.get("versions",{}) and s not in row.get("unavailable",{}))
            if opts:
                form=group(self.content,tr("Добавить в проект","Add to project"))
                src=combo(form,tr("Канал установки","Package channel"),opts,self.default_source)
                g=entry(form,tr("Группа","Group"))
                form.append(button(tr("Добавить в очередь","Queue addition"),lambda:self.mutate(lambda:self.model.add_package(key,src(),g.get_text().strip()))))
            else:self.content.append(label(tr("Нет доступного канала для этой платформы.","No channel available for this platform.")))
        elif section=="catalog":
            self.content.append(label(tr("Закреплённая сборка: изменение через каталог запрещено.","Protected assembly: changes through the catalogue are disabled.")))
        elif section=="packages" and isinstance(rec,dict):
            self.package_form(key,rec,doc.get("choices",{}))
            if self.advanced:
                from .recipe_editor import recipe_editor
                recipe_editor(self,self.content,key,rec)
            note=tr("Пользовательские документы и старые поколения сохранятся. Транзитивные зависимости проверяются вычислением.",
                    "User documents and previous generations are kept. Transitive dependencies require evaluation.")
            why=list(self.model.consequences(key))
            if why:disclosure(self.content,tr("Связи и последствия","Dependencies and impact"),"\n".join(why))
            self.content.append(button(tr("Отменить добавление","Undo addition") if old is None else tr("Удалить из конфигурации","Remove from configuration"),
                                      lambda:self.ask(tr("Убрать запись из очереди проекта?","Remove this record from the proposed project?"),"\n".join(why+[note]),lambda:self.mutate(lambda:self.model.remove_package(key)))))
        elif section=="choices" and rec is not None:
            p=group(self.content,tr("Отдельный выбор канала","Separate channel override"))
            get=combo(p,tr("Канал","Channel"),[s for s in self.source_options if s in ("stable","unstable")],rec)
            e=entry(p,tr("Группа для переноса","Group for promotion"))
            p.append(actions(button(tr("Изменить выбор","Change override"),lambda:self.mutate(lambda:self.model.set_choice(key,get()))),
                             button(tr("Перенести в группу","Move into group"),lambda:self.mutate(lambda:self.model.promote_choice(key,e.get_text().strip()))),
                             button(tr("Сбросить выбор канала","Reset override"),lambda:self.mutate(lambda:self.model.reset_choice(key)))))
        elif section not in ("catalog","packages","choices"):
            self.content.append(label(tr("Этот раздел не удаляется через список пакетов.","This section cannot be removed through the package list."),"caption"))
        if self.advanced and isinstance(rec,dict) and section in ("appImages","editor","shell","packages","runtime"):self.release_form(section,key,rec)
        if self.advanced and isinstance(props.get("settings"), dict):
            from project_storage import decode, encode
            panel=group(self.content,tr("Настройки приложения (JSON)","Application settings (JSON)"),
                        tr("Попадут в Nix store. Не вводите секреты.","Stored in the Nix store. Do not enter secrets."))
            view=Gtk.TextView(monospace=True,wrap_mode=Gtk.WrapMode.WORD_CHAR)
            buf=view.get_buffer()
            buf.set_text(encode(props["settings"]))
            scroll=Gtk.ScrolledWindow(min_content_height=220)
            scroll.set_child(view)
            panel.append(scroll)
            def queue_settings():
                raw=buf.get_text(*buf.get_bounds(),False).encode("utf-8")
                self.model.set_settings(key,decode(raw))
            panel.append(button(tr("Добавить настройки в очередь","Queue settings"),lambda:self.mutate(queue_settings)))
        if section!="catalog":
            disclosure(self.content,tr("Исходная запись","Original record"),pretty(old))
            disclosure(self.content,tr("Предлагаемая запись","Proposed record"),pretty(rec))

    def launch_record(self,section,key,ident):
        from apps_catalog import inventory
        from .desktops import desktop_records,launch_verified
        src=self.directory; base=self.model.baseline_document; draft=self.model.document
        def verified():
            desktops=desktop_records()
            ok=any(r["section"]==section and r["key"]==key and r.get("active") is True and ident in r.get("desktop_ids",[])
                   for r in inventory(src,base,draft,desktops))
            paths={r["immutable_file"] for r in desktops if r["id"]==ident}
            return paths.pop() if ok and len(paths)==1 else None
        def done(ok):
            if not ok:raise ValueError(tr("Ярлык больше не подтверждён.","The launch entry could not be verified."))
            launch_verified(ok)
        self.work(verified,done,where=self._frag)

    def package_form(self,key,rec,choices):
        from project_validation import protected
        p=group(self.content,tr("Настройки пакета","Package settings"))
        get=None
        if key in choices:
            p.append(button(tr("Открыть отдельный выбор канала","Open channel override"),lambda:self.show_detail("choices",key)))
        elif not protected(rec):
            get=combo(p,tr("Канал (общий lock-файл не меняется)","Channel (does not update the lockfile)"),self.source_options,rec.get("source","stable"))
        else:p.append(label(tr("Источник закреплён рецептом.","Source pinned by its recipe.")))
        editor={"group":entry(p,tr("Группа · пусто для отсутствующей группы","Group · leave blank for no group"),rec.get("group"))}
        if self.advanced:
            for field in ("attribute","role","priority","order","expectedVersion"):
                editor[field]=entry(p,field,rec.get(field))
        def stage():
            def edit():
                changed={}
                for k,widget in editor.items():
                    text=widget.get_text().strip()
                    try:val=(int(text) if k in ("order","priority") else text) if text else None
                    except ValueError:raise ValueError(k+tr(": требуется целое число",": expected an integer")) from None
                    if val!=rec.get(k):changed[k]=val
                if get and get()!=rec.get("source","stable"):changed["source"]=get()
                if changed:self.model.edit_package(key,**changed)
            self.mutate(edit)
        p.append(button(tr("В очередь","Queue changes"),stage))

    def release_form(self,section,key,rec):
        from project_model import RELEASE
        typ=rec.get("type","nixpkgs")
        payload=rec
        if section=="packages":
            if typ in ("fetchzip","tarball"):fields=("expectedVersion","archiveHash")
            elif isinstance(rec.get("release"),dict):
                payload=rec["release"]; fields=[f for f in ("version","buildNumber","url","hash","src") if f in payload]
            else:return
        else:fields=sorted(f for f in RELEASE[section] if f in rec)
        if not fields:return
        p=group(self.content,tr("Параметры источника","Source fields"),
                tr("Рецепты и команды не редактируются здесь. Хеш проверяется при сборке.","Recipes and commands cannot be edited here. The hash is verified at build time."))
        if section=="editor":p.append(label(tr("Изменение MIME-типов влияет на редактор по умолчанию.","Changing MIME types affects the default editor.")))
        controls={}
        for f in fields:
            v=payload.get(f)
            if isinstance(v,dict) and f=="src":
                for k in ("url","hash"):controls[(f,k)]=entry(p,"src."+k,v.get(k))
            elif f=="mimeTypes" and isinstance(v,list):controls[(f,)]=entry(p,"MIME · CSV",", ".join(v))
            elif isinstance(v,str):controls[(f,)]=entry(p,f,v)
        def apply():
            changes={}
            for path,e in controls.items():
                field=path[0];value=e.get_text().strip()
                if len(path)==2:
                    if value!=payload[field].get(path[1]):changes.setdefault(field,dict(payload[field]))[path[1]]=value
                else:
                    if field=="mimeTypes":value=[x.strip() for x in value.split(",") if x.strip()]
                    if value!=payload.get(field):changes[field]=value
            if changes:self.model.set_release_fields(section,key,paired_release(section,payload,changes))
        p.append(button(tr("Проверить поля и добавить в очередь","Validate fields and queue"),lambda:self.mutate(apply)))
