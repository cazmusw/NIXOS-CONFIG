"""Queue and prepare/check/build controller. No elevation or shell command paths."""
from copy import deepcopy
from manifest import pack
from difflib import unified_diff
import json
import threading
from gi.repository import Gtk
from .presentation import pretty
from .queued import Bundles
from .widgets import actions, box, button, disclosure, group, label, tr


class Operations(Bundles):
    def stage_update(self,key,result):
        try:
            if key in self.extra:raise ValueError(tr("Уже в очереди.","Already queued."))
            changes=deepcopy(result["changes"])
            external=[p for p in changes if p["file"]!="settings/package-sources.json"]
            manifest=[p for p in changes if p["file"]=="settings/package-sources.json"]
            if len(manifest)>1:raise ValueError(tr("Неподдерживаемая группа полей.","Unsupported field group."))
            if external:
                # A cross-file shell update must remain indivisible. No half-save to disk.
                candidate=dict(self.extra); candidate[key]=changes
                self.candidate(candidate)  # rejects overlapping or stale manifest proposals
                self.extra=candidate; self.count_changes();self.render()
                self.say(tr("Обновление в очереди для проверки и сборки. Файлы проекта не изменены.","Update queued for checking and building. Project files unchanged."))
            elif manifest:
                self.mutate(lambda:self.apply_manifest(self.model,manifest[0]))
        except (ValueError,TypeError,KeyError,RuntimeError,OSError) as exc:self.say(str(exc),True)

    def page_changes(self):
        plan=self.model.plan()
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_operations import attach_changes
            return attach_changes(self,plan)
        for err in plan.errors:group(self.content,tr("Ошибка проверки","Validation error"),err)
        for msg in plan.warnings:group(self.content,tr("Предупреждение","Warning"),msg)
        if not plan.changes and not self.extra:self.content.append(label(tr("Очередь пуста. Можно проверить текущий проект.","No pending edits. You can still check the current project.")))
        if getattr(self,"conflicts",None):self.conflict_controls()
        for c in plan.changes:
            row=group(self.content," / ".join(c.path) or "/",c.reason)
            disclosure(row,tr("Было → станет","Before → after"),pretty(c.before)+"\n→\n"+pretty(c.after))
            row.append(button(tr("Отменить эту строку","Undo this change"),lambda p=c.path:self.mutate(lambda:self.model.revert_change(p))))
        for key,bundle in self.extra.items():
            row=group(self.content,key,tr("Только во временном плане сборки; запись нескольких файлов в проект недоступна.","Build snapshot only; multi-file project saving is unavailable."))
            for p in bundle:
                disclosure(row,p["file"]+" / "+".".join(p["path"]),self.proposal_diff(p))
            row.append(button(tr("Исключить обновление","Unqueue update"),lambda k=key:self.remove_extra(k)))
        if plan.changes:
            disclosure(self.content,tr("Сравнить package-sources.json","Compare package-sources.json"),
                "\n".join(unified_diff(pretty(pack(self.model.baseline_document)).splitlines(),pretty(pack(self.model.document)).splitlines(),fromfile="project",tofile="draft",lineterm="")))
        bar=actions(button(tr("Отменить последнюю правку","Undo last manifest edit"),lambda:self.mutate(self.model.undo)),
                    button(tr("Сбросить всё","Discard all"),lambda:self.ask(tr("Сбросить очередь?","Discard the queue?"),tr("Файлы на диске не изменятся.","Files on disk will not change."),self.reset_all)))
        self.content.append(bar)
        p=group(self.content,tr("Рабочая копия","Working copy"),
                 tr("Сохраняет только файл проекта. Без сборки и переключения.","Save the project file only. Does not build or switch generations."))
        save=button(tr("Сохранить проект","Save project"),self.save_project)
        save.set_sensitive(bool(plan.changes) and not plan.errors and not self.extra and not self.tx and not self.tx_busy)
        p.append(save)
        p=group(self.content,tr("Проверка и установка","Check and install"),tr("Снимок фиксирует текущую очередь. Следующие правки остаются для следующего снимка.","The snapshot freezes this queue. Later edits belong to the next snapshot."))
        if self.tx:
            pv=self.tx.preview
            p.append(label(tr("План: ","Plan: ")+pv["plan_id"],"code",True))
            disclosure(p,tr("Файлы проекта → снимок","Project → snapshot"),"\n".join(pv["project_changes"]) or tr("Без изменений","No changes"))
            installed=pv["installed_changes"]
            disclosure(p,tr("Система → снимок","System → snapshot"),tr("Сравнение с установленной системой недоступно.","Installed system comparison unavailable.") if installed is None else "\n".join(installed) or tr("Без изменений","No changes"))
            for warn in pv.get("warnings",()):p.append(label(str(warn),"caption"))
            p.append(label(tr("Профиль машины подтверждён","Machine profile verified") if pv["profile_verified"] else tr("Профиль машины не подтверждён","Machine profile not verified")))
        if self.tx_info:disclosure(p,tr("Результат этапа","Stage result"),pretty(self.tx_info))
        if self.tx_busy:
            p.append(label(tr("Выполняется: ","Running: ")+self.tx_stage))
            p.append(button(tr("Отменить ожидание","Cancel operation"),lambda:self.tx_cancel.set()))
        elif not self.tx:
            b=button(tr("1. Подготовить снимок","1. Prepare snapshot"),self.prepare);b.set_sensitive(not plan.errors);p.append(b)
        else:
            verify=button(tr("2. Проверить Nix","2. Evaluate Nix"),lambda:self.run_stage("check"))
            build=button(tr("3. Собрать без переключения","3. Build without switching"),lambda:self.run_stage("build"))
            build.set_sensitive(self.tx_stage=="checked");verify.set_sensitive(self.tx_stage not in ("built","checked"))
            p.append(actions(verify,build,button(tr("Освободить снимок","Release snapshot"),self.release_tx)))
        apply=button(tr("4. Применить","4. Apply"),lambda:None);apply.set_sensitive(False);p.append(apply)
        p.append(label(tr("Активация отключена: нет проверенной системной службы с Polkit. Активное поколение не изменится.","Activation is disabled: no verified Polkit service is available. The active generation will not change."),"caption"))

    def proposal_diff(self,p):
        return "\n".join(unified_diff(pretty(p["before"]).splitlines(),pretty(p["after"]).splitlines(),
                                      fromfile="project",tofile="proposal",lineterm=""))

    def remove_extra(self,key):
        self.extra.pop(key,None);self.render()

    def reset_all(self):
        self.extra.clear();self.conflicts=();self.mutate(self.model.reset)

    def save_project(self):
        from project_model import ConflictError
        if self.tx or self.tx_busy or self.extra:return
        try:
            saved,warning=self.revisions.save(self.model)
            self.conflicts=();self.inv=[];self.inv_fetched=False
            try:self.persist()
            except (ValueError,OSError) as exc:warning=(warning+" "+str(exc)).strip()
            self.say(warning or (tr("Файл проекта сохранён. Активное поколение прежнее.","Project saved. The active generation is unchanged.") if saved else tr("Нет изменений для записи.","No changes to save.")),bool(warning))
        except ConflictError as exc:
            self.conflicts=exc.paths;self.resolutions={};self.say(str(exc),True)
        except (ValueError,RuntimeError,OSError) as exc:self.say(str(exc),True)
        self.render()

    def conflict_controls(self,parent=None):
        p=group(self.content if parent is None else parent,tr("Конфликт с диском","Conflicting edits on disk"),
                tr("Выберите значение для каждого поля. Согласование меняет только очередь.","Choose a value for each field. Resolving changes only the queue."))
        fragment=self._frag
        def current():
            return parent is None or (not self.disposed and self.route=="changes" and self._frag is fragment
                                      and parent.get_root() is self)
        for path in self.conflicts:
            p.append(label(" / ".join(path) or "/"))
            p.append(label(self.resolutions.get(path,"—")))
            def choose(v,k=path):
                if current():self.resolutions[k]=v;self.render()
            p.append(actions(button(tr("Оставить моё","Keep mine"),lambda f=choose:f("mine")),
                             button(tr("Взять с диска","Use disk"),lambda f=choose:f("disk"))))
        def resolve():
            if not current():return
            if len(self.resolutions)!=len(self.conflicts):
                self.say(tr("Нужно выбрать каждое поле.","Choose a resolution for each field."));return
            def op():self.model.rebase(self.resolutions);self.conflicts=()
            self.mutate(op)
        p.append(actions(button(tr("Согласовать","Resolve"),resolve),
                         button(tr("Отмена","Cancel"),lambda:self.dismiss_conflicts() if current() else None)))

    def dismiss_conflicts(self):
        self.conflicts=();self.render()

    def prepare(self):
        from project_transaction import Transaction
        if self.tx_busy or self.tx:return
        try:plan,proposals=self.candidate()
        except (ValueError,RuntimeError,OSError) as exc:self.say(str(exc),True);return
        if plan.errors:self.say("\n".join(plan.errors),True);return
        self.tx_cancel=threading.Event();self.tx_busy=True;self.tx_stage=tr("подготовка","preparing")
        self.tx_info=None;self.render();src=self.directory
        def run():
            tx=Transaction.prepare(src,plan.content,plan.baseline_sha256,proposals=proposals)
            if self.tx_cancel.is_set():
                tx.close();raise ValueError(tr("Подготовка отменена.","Preparation cancelled."))
            return tx
        def done(tx):
            self.tx=tx;self.tx_busy=False;self.tx_stage="prepared"
            self.say(tr("Снимок готов. Проверьте перечень файлов.","Snapshot prepared. Review the file list."))
            if self.route=="changes":self.render()
        self.work(run,done,self.stage_error,executor=self.worker)

    def run_stage(self,stage):
        if self.tx_busy or not self.tx or stage not in ("check","build"):return
        self.tx_busy=True;self.tx_cancel=threading.Event()
        self.tx_stage=stage;tx=self.tx;cancel=self.tx_cancel;self.render()
        def done(result):
            self.tx_info=result;self.tx_busy=False;self.tx_stage=result["status"]
            self.say(tr("Этап завершён. Система не переключалась.","Stage completed. The system was not switched."))
            if self.route=="changes":self.render()
        self.work(lambda:tx.check(cancel) if stage=="check" else tx.build(cancel),done,self.stage_error,executor=self.worker)

    def stage_error(self,exc):
        self.tx_busy=False;self.tx_info={"error":str(exc)};self.tx_stage="failed"
        self.say(str(exc),True)
        if self.route=="changes":self.render()

    def release_tx(self):
        if self.tx and not self.tx_busy:
            self.tx.close();self.tx=None;self.tx_info=None;self.tx_stage=""
            self.say(tr("Снимок освобождён. Рабочая очередь сохранена.","Snapshot released. Your queue is intact."));self.render()

    def page_history(self):
        import native_runtime
        if native_runtime.SHELL_LIBRARY is not None:
            from .native_operations import attach_history
            return attach_history(self)
        from project_transaction import history
        p=group(self.content,tr("Операции проекта","Project operations"),tr("Этапы перечислены отдельно. Сборка не означает активацию.","Stages are recorded separately. A build does not imply activation."))
        def done(items,p=p):
            if not items:p.append(label(tr("Записанных операций пока нет.","No operations recorded yet.")))
            for e in items:disclosure(p,e["time"]+" · "+e["stage"],tr("План: ","Plan: ")+e["plan_id"])
        self.work(lambda:history(self.directory),done,where=self._frag)
        p=group(self.content,tr("Восстановление файлов проекта","Restore project files"),
                tr("Доступна одна локальная копия package-sources.json перед последним сохранением в этом окне программы. Другие файлы, документы и поколения не меняются.",
                   "The editor retains one private copy of package-sources.json from before its last save. No other files, documents or generations are restored."))
        p.append(button(tr("Предпросмотр восстановления","Preview project restore"),lambda:self.recovery_preview(p)))
        group(self.content,tr("Возврат к поколению","Generation rollback"),
              tr("Недоступен без проверенной системной службы. Восстановление файла не переключает поколение.",
                 "Unavailable without a verified system service. Restoring the project file does not switch generations."))

    def recovery_preview(self,parent):
        if self.tx or self.tx_busy or self.extra or self.saved_draft or self.model.plan().changes:
            self.say(tr("Сначала завершите снимок и сохраните или отмените черновик.","Release the snapshot and save or discard any draft first."));return
        rev=self.revisions;ch=self.source_options;origin=self._frag
        def show(review):
            if not review:self.say(tr("Нет сохранённой копии для восстановления.","No restorable project copy."));return
            self.render() # Remove any earlier preview and its confirmation button.
            # Shared confirmation remains authoritative for both GTK implementations.
            def confirm():
                self.ask(tr("Восстановить package-sources.json?","Restore package-sources.json?"),
                         tr("Файл проекта будет заменён показанной версией. Активное поколение не изменится.",
                            "Replace only the project file with the version shown. The active generation will not change."),
                         lambda:self.restore_revision(rev,review,ch))
            import native_runtime
            if native_runtime.SHELL_LIBRARY is not None:
                from .native_operations import attach_recovery_preview
                return attach_recovery_preview(self,review,confirm)
            card=group(self.content,tr("Предпросмотр: settings/package-sources.json","Preview: settings/package-sources.json"),
                       review.when+"\n"+tr("Сейчас: ","Current: ")+review.after_sha+"\n"+tr("Будет: ","Restored: ")+review.before_sha)
            # Diff is visible before a separate confirmation; no silent activation.
            card.append(label(review.diff or tr("Меняется только формат JSON.","Only JSON formatting differs."),"code",True))
            card.append(button(tr("Восстановить только этот файл…","Restore this file only…"),
                               confirm))
        self.work(lambda:rev.inspect(ch),show,where=origin)

    def restore_revision(self,rev,review,channels):
        if self.revisions is not rev or self.tx or self.tx_busy or self.extra or self.saved_draft or self.model.plan().changes:
            self.say(tr("Состояние изменилось. Нужен новый предпросмотр.","The state changed. Preview again."),True);return
        try:
            warning=rev.restore(review,channels)
            from project_model import ProjectModel
            self.model=ProjectModel.open(self.directory,channels=channels)
            self.inv=[];self.inv_fetched=False;self.conflicts=();self.extra={};self.result_updates={}
            self.say(tr("Файл проекта восстановлен. Поколение не изменилось.","Project file restored. Generation unchanged.")+(" "+warning if warning else ""),bool(warning))
            self.render()
        except (ValueError,OSError) as exc:self.say(str(exc),True)
