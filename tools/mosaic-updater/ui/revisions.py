"""One private, exact pre-save copy of package-sources.json per project.

Separate from the transaction log: no URL, manifest or private path is put in
the log and no file other than the user-owned manifest is ever restored.
"""
from contextlib import ExitStack,contextmanager
from dataclasses import dataclass, field
import fcntl
from datetime import datetime, timezone
from difflib import unified_diff
from pathlib import Path
import os

from project_model import ProjectModel
from project_storage import (ConflictError, ModelError, as_bytes, decode, digest,
                             locked_directory, read, read_at, replace_at)
from .presentation import DraftStore, tr


@dataclass(frozen=True)
class Review:
    when: str
    before_sha: str
    after_sha: str
    diff: str=field(repr=False)
    before: bytes=field(repr=False)
    after: bytes=field(repr=False)


class Revisions:
    def __init__(self,root,state=None):
        self.root=Path(root).absolute()
        state=Path(state or os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")
        self.store=DraftStore(self.root,state/"mosaic-applications"/"project-backups")

    @contextmanager
    def _record_lock(self,create):
        # Serialise receipt publication together with its project save. flock
        # on the opened private directory survives atomic receipt replacement.
        # Always acquire this before the project's own manifest lock.
        with self.store._dir(create) as fd:
            fcntl.flock(fd,fcntl.LOCK_EX)
            yield

    def save(self,model):
        if model.root!=self.root:raise ModelError("Неверный проект")
        if not model.plan().changes:return False,""
        with ExitStack() as stack:
            try:stack.enter_context(self._record_lock(True))
            except (ValueError,OSError) as exc:
                saved=model.save()
                return saved,tr("Копия для восстановления недоступна: ","Recovery backup unavailable: ")+str(exc)
            return self._save_locked(model)

    def _save_locked(self,model):
        plan=model.rebase()
        if not plan.changes:return False,""
        original=read(self.root)
        if digest(original)!=plan.baseline_sha256:raise ConflictError([()])
        if not model.save():return False,""
        # Save may have rebased again under its lock. An unexpected post-image
        # must never qualify the earlier pre-image as a restorable backup.
        try:
            actual=read(self.root)
            if actual!=plan.content:
                raise ConflictError([()],"Проект изменился во время сохранения")
            self.store.write(as_bytes({
                "v":1, "key":self.store.path.stem,
                "time":datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "before_sha":digest(original),"after_sha":digest(actual),
                "before":original.decode("utf-8"),
            }))
        except (ValueError,OSError) as exc:
            return True,tr("Проект сохранён, но копия для восстановления не подтверждена: ",
                           "Project saved, but its recovery copy could not be verified: ")+str(exc)
        return True,""

    def inspect(self,channels):
        raw=self.store.read()
        if raw is None:return None
        obj=decode(raw)
        if (set(obj)!={"v","key","time","before_sha","after_sha","before"} or type(obj["v"]) is not int
                or obj["v"]!=1 or obj["key"]!=self.store.path.stem
                or not all(isinstance(obj[k],str) for k in ("time","before","before_sha","after_sha"))):
            raise ModelError("Неверная копия восстановления")
        try:
            when=datetime.fromisoformat(obj["time"])
            if when.tzinfo is None:raise ValueError("timezone missing")
            before=obj["before"].encode("utf-8")
        except (ValueError,UnicodeError) as exc:
            raise ModelError("Повреждённая копия восстановления") from exc
        original=decode(before); before_sha=digest(before)
        if before_sha!=obj["before_sha"]:raise ModelError("Контрольная сумма копии не совпадает")
        current=read(self.root); after_sha=digest(current)
        if current==before:return None
        if after_sha!=obj["after_sha"]:
            raise ConflictError([()],"Файл изменился после сохранения. Восстановление остановлено")
        model=ProjectModel.open(self.root,channels=channels)
        # A local recovery record is evidence, not permission to insert opaque
        # commands, paths or unknown field edits. Validate the reverse delta
        # using exactly the ordinary editor's typed draft boundary.
        body={"v":1,"project":str(self.root),"base":after_sha,
              "plan":digest(after_sha.encode()+b"\x00"+before),
              "content":obj["before"]}
        plan=model.restore_draft(as_bytes(body))
        if plan.errors:raise ModelError("\n".join(plan.errors))
        from manifest import pack
        if pack(model.document)!=original:
            raise ModelError("Восстановленный документ отличается от сохранённой копии")
        # Show canonical values, including precision-preserving numeric text,
        # without an unrelated complete diff for formatting changes.
        from project_storage import encode
        preview="\n".join(unified_diff(encode(decode(current)).splitlines(),encode(original).splitlines(),
                                       fromfile="project/settings/package-sources.json",
                                       tofile="backup/settings/package-sources.json",lineterm=""))
        if len(preview)>512*1024:raise ModelError("Сравнение слишком велико для безопасного просмотра в окне")
        return Review(when.isoformat(),before_sha,after_sha,preview,before,current)

    def restore(self,approved,channels):
        if not isinstance(approved,Review):raise ModelError("Нет подтверждённого сравнения")
        # Inspect again after explicit confirmation; both project and backup
        # must still match the exact bytes that produced the displayed diff.
        with self._record_lock(False):
            return self._restore_locked(approved,channels)

    def _restore_locked(self,approved,channels):
        current=self.inspect(channels)
        if current!=approved:raise ConflictError([()],"План восстановления устарел")
        with locked_directory(self.root) as fd:
            if read_at(fd)[0]!=approved.after:raise ConflictError([()])
            replace_at(fd,approved.after,approved.before)
            if read_at(fd)[0]!=approved.before:
                raise ConflictError([()],"Не удалось подтвердить восстановленный файл")
        # Leave the receipt inert (inspect sees the exact pre-image). Never
        # delete another window's newer receipt in a post-restore callback.
        return ""
