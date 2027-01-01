"""Immutable update bundles; validate all manifest fields before freezing a candidate."""
from copy import deepcopy
import native_runtime
from project_model import _eq
from project_release import package_release_suffix
from .typed_fields import _native, paired_release
from .presentation import tr


class Bundles:
    def apply_manifest(self,model,p):
        baseline_matches = p.get("baseline_sha256") == model.plan().baseline_sha256
        raw_path = p.get("path")
        path = tuple(raw_path) if isinstance(raw_path,(list,tuple)) and all(isinstance(k,str) for k in raw_path) else ()
        section = path[0] if path else ""
        key = path[1] if len(path)>1 else section
        doc = model.document
        current = None
        if section == "packages" and len(path) in (2,3) and isinstance(doc.get(section),dict):
            package = doc[section].get(key)
            if path[2:] != package_release_suffix(package):
                # The frozen address must be the one ProjectModel actually edits;
                # a package root and a nested release are not interchangeable.
                path = ()
            else:
                current = package.get("release") if path[2:] else package
        elif section == "appImages" and len(path)==2 and isinstance(doc.get(section),list):
            matching = [x for x in doc[section] if isinstance(x,dict) and x.get("name")==key]
            if len(matching)==1:
                current = matching[0]
        elif section in ("editor","shell","runtime") and len(path)==1:
            current = doc.get(section)
        after = p.get("after")
        matches = isinstance(after,dict) and isinstance(current,dict) and _eq(current,p.get("before"))
        changed = {k:v for k,v in after.items() if k not in current or not _eq(v,current[k])} if matches else {}
        if native_runtime.ENGINE is not None:
            # Only field names and exact equality facts cross the process boundary.
            # The Rust result is a pure plan. File access and the original values
            # remain with ProjectModel, which independently validates the update.
            keys = _native("validate_manifest_update", path=path, baseline_matches=baseline_matches,
                           record_matches=matches, before_keys=list(current) if matches else [],
                           after_keys=list(after) if matches else [], changed_keys=list(changed))
            values = {k: changed[k] if k in changed else current[k] for k in keys}
        else:
            if not baseline_matches:
                raise ValueError(tr("Устаревший снимок. Повторите проверку.","Stale snapshot. Check the update again."))
            if not ((len(path)==1 and section in ("editor","shell","runtime")) or
                    (len(path)==2 and section in ("packages","appImages") and key) or
                    (len(path)==3 and section=="packages" and key and path[2]=="release")):
                raise ValueError(tr("Недопустимый путь обновления.","Unsupported update path."))
            if not matches:
                raise ValueError(tr("Эта запись изменилась в очереди.","The queued record has changed."))
            if set(current)-after.keys():
                raise ValueError(tr("Обновление удаляет неизвестное поле.","Update removes an existing field."))
            values = paired_release(section,current,changed)
        if values:
            model.set_release_fields(section,key,values)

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
