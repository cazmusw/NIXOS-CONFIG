"""Expanded recipe editing, explicitly opted in by the user."""
from gi.repository import Gtk
from project_validation import RECIPE_PATHS
from manifest import TO_DISK, TO_MODEL
from .typed_fields import FIELDS,COMMON,field_values,typed_values
from .widgets import box,button,clear,combo,entry,group,label,tr

def recipe_editor(self,parent,key=None,rec=None):
    rec=rec or {}
    exp=Gtk.Expander(label=tr("Редактор типа сборки","Build-type editor"))
    parent.append(exp);outer=box();exp.set_child(outer)
    keyfield=None if key else entry(outer,tr("Ключ новой записи","New entry key"))
    typ=combo(outer,tr("Тип сборки","Build type"),sorted(TO_MODEL),TO_DISK.get(rec.get("type","nixpkgs"),rec.get("type")))
    form=box()
    def show():
        clear(form)
        kind=TO_MODEL[typ()]
        if kind not in FIELDS:
            form.append(label(tr("Неизвестный тип. Только чтение.","Unknown type. Read only.")));return
        form.append(label(tr("Результат сначала попадёт в очередь. Перед записью проверьте различия.","This form changes the queue only. Review the diff before saving."),"caption"))
        editors={}
        for field,val in field_values(rec,COMMON+FIELDS[kind]).items():
            if field in ("source","builderSource"):
                editors[field]=combo(form,field,self.source_options,val or self.default_source)
            elif field=="recipe":
                editors[field]=combo(form,field,["",RECIPE_PATHS[kind]],val)
            elif field=="arguments":
                editors[field]=combo(form,field,["","codex = null"],val)
            else:
                e=entry(form,field,val); editors[field]=e.get_text
        def stage():
            def op():
                fields=typed_values(kind,{f:fn() for f,fn in editors.items()})
                if key:
                    # Preserve multi-version patch maps, including versions not shown.
                    if kind=="github" and isinstance(rec.get("patches"),dict):
                        fields["patches"]={**rec["patches"],**fields.get("patches",{})}
                    self.model.change_package_type(key,kind,fields)
                else:self.model.add_typed_package(keyfield.get_text().strip(),kind,fields)
            self.mutate(op)
        form.append(button(tr("Проверить и добавить форму в очередь","Validate and queue form"),stage))
    outer.append(button(tr("Показать поля выбранного типа","Show fields for selected type"),show))
    outer.append(form)
