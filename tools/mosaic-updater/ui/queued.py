"""Immutable update bundles; validate all manifest fields before freezing a candidate."""
from copy import deepcopy
from .typed_fields import paired_release
from .presentation import tr


class Bundles:
    def apply_manifest(self,model,p):
        if p.get("baseline_sha256")!=model.plan().baseline_sha256:raise ValueError(tr("Устаревший снимок. Повторите проверку.","Stale snapshot. Check the update again."))
        path=tuple(p["path"]); section=path[0]; doc=model.document
        key=path[1] if len(path)>1 else section
        if section=="appImages":current=next((x for x in doc.get(section,[]) if x.get("name")==key),None)
        elif section=="packages":
            current=doc.get(section,{}).get(key)
            if path[2:]==("release",) and isinstance(current,dict):current=current.get("release")
        elif len(path)==1 and section in ("editor","shell"):current=doc.get(section)
        else:raise ValueError(tr("Недопустимый путь обновления.","Unsupported update path."))
        if current!=p["before"]:raise ValueError(tr("Эта запись изменилась в очереди.","The queued record has changed."))
        values={k:v for k,v in p["after"].items() if k not in current or v!=current[k]}
        if set(current)-p["after"].keys():raise ValueError(tr("Обновление удаляет неизвестное поле.","Update removes an existing field."))
        if values:model.set_release_fields(section,key,paired_release(section,current,values))

    def candidate(self,extra=None):
        extra=self.extra if extra is None else extra
        if not extra:return self.model.plan(),()
        from project_model import ProjectModel
        model=ProjectModel.open(self.directory,channels=self.source_options)
        current=self.model.plan()
        if model.plan().baseline_sha256!=current.baseline_sha256:raise ValueError(tr("Проект изменён на диске.","The project changed on disk."))
        if current.changes:model.restore_draft(self.model.dump_draft())
        external=[]; seen=set()
        for bundle in extra.values():
            for p in bundle:
                identity=p["file"],tuple(p["path"])
                if identity in seen:raise ValueError(tr("Два обновления затрагивают один файл или поле.","Two updates affect the same file or field."))
                seen.add(identity)
                if p["file"]=="settings/package-sources.json":self.apply_manifest(model,p)
                else:external.append(deepcopy(p))
        return model.plan(),tuple(external)
