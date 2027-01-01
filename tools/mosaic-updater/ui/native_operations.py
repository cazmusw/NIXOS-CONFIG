"""Rust GTK views for history; the existing Operations controller owns all state."""
from weakref import ref
from difflib import unified_diff
from .presentation import pretty, tr


def history_snapshot(items):
    return [e[k] for e in items for k in ("time","stage","plan_id")]


def preview_snapshot(review):
    # The backup and project bytes stay with the immutable Review in Python.
    return {"when":review.when,"current-sha":review.after_sha,
            "restored-sha":review.before_sha,"diff-text":review.diff}


def new_page(kind, **properties):
    from gi.repository import GObject, Gtk
    page=GObject.new(GObject.type_from_name("MosaicUpdaterNative"+kind), **properties)
    if not isinstance(page,Gtk.Box):
        raise RuntimeError("Неизвестный тип нативной страницы GTK.")
    return page


def guard(window,route):
    owner,fragment=ref(window),window._frag
    def attached(widget):
        current=owner()
        if (current is not None and not current.disposed and current.route==route
                and current._frag is fragment and current.model is not None
                and widget.get_parent() is current.content and widget.get_root() is current):
            return current
        return None
    return attached


def attach_history(window):
    from project_transaction import history
    page=new_page("History")
    attached=guard(window,"history")
    def preview(widget):
        if (current:=attached(widget)) is not None:
            current.recovery_preview(widget)
    page.connect("preview-project-restore",preview)
    window.content.append(page)
    operations=page.get_first_child()
    slot=operations.get_last_child()
    if slot.get_name()!="mosaic-history-events":
        raise RuntimeError("Нативная область истории не найдена.")
    src=window.directory
    def done(items):
        if attached(page) is not None:
            slot.append(new_page("HistoryEvents",records=history_snapshot(items)))
    window.work(lambda:history(src),done,where=window._frag)


def attach_recovery_preview(window,review,confirm):
    page=new_page("RecoveryPreview",**preview_snapshot(review))
    attached=guard(window,"history")
    def clicked(widget):
        if attached(widget) is not None:
            confirm()
    page.connect("confirm-project-restore",clicked)
    window.content.append(page)

def changes_snapshot(window,plan):
    changes=[field for c in plan.changes for field in
             (" / ".join(c.path) or "/",c.reason,pretty(c.before)+"\n→\n"+pretty(c.after))]
    bundles=[]
    for key,bundle in window.extra.items():
        bundles.extend((key,str(len(bundle))))
        for p in bundle:
            bundles.extend((p["file"]+" / "+".".join(p["path"]),window.proposal_diff(p)))
    pv=window.tx.preview if window.tx else {}
    installed=pv.get("installed_changes")
    return {"errors":list(plan.errors),"warnings":list(plan.warnings),"manifest-rows":changes,
            "bundle-rows":bundles,
            "manifest-diff":"\n".join(unified_diff(pretty(window.model.baseline_document).splitlines(),
                                pretty(window.model.document).splitlines(),fromfile="project",tofile="draft",lineterm="")) if plan.changes else "",
            "save-enabled":bool(plan.changes) and not plan.errors and not window.extra and not window.tx and not window.tx_busy,
            "tx-present":bool(window.tx),"tx-busy":bool(window.tx_busy),"tx-stage":window.tx_stage,
            "snapshot-id":pv.get("plan_id",""),"project-diff":"\n".join(pv.get("project_changes",())),
            "installed-known":installed is not None,"installed-diff":"\n".join(installed or ()),
            "profile-verified":bool(pv.get("profile_verified",False)),
            "tx-warnings":[str(w) for w in pv.get("warnings",())],
            "stage-result":pretty(window.tx_info) if window.tx_info else ""}


def attach_changes(window,plan):
    from .widgets import label
    properties=changes_snapshot(window,plan)
    # All strings are display-only and must be representable by GObject exactly.
    try:
        for value in properties.values():
            for text in ([value] if isinstance(value,str) else value if isinstance(value,list) else []):
                if "\x00" in text:raise ValueError("NUL")
                text.encode("utf-8",errors="strict")
    except ValueError:
        window.content.append(label(tr("Не удалось отобразить очередь: недопустимый текст.","Cannot display the queue: invalid text.")))
        return
    page=new_page("Changes",**properties)
    attached=guard(window,"changes")
    paths=tuple(c.path for c in plan.changes)
    extras=tuple(window.extra)
    def undo(widget,index):
        if (w:=attached(widget)) is not None and 0<=index<len(paths):
            w.mutate(lambda:w.model.revert_change(paths[index]))
    def remove(widget,index):
        if (w:=attached(widget)) is not None and 0<=index<len(extras):
            w.remove_extra(extras[index])
    page.connect("undo-change",undo);page.connect("unqueue-update",remove)
    def dispatch(widget,intent):
        w=attached(widget)
        if w is None:return
        if intent=="undo-last":w.mutate(w.model.undo)
        elif intent=="discard-all":
            w.ask(tr("Сбросить очередь?","Discard the queue?"),
                  tr("Файлы на диске не изменятся.","Files on disk will not change."),w.reset_all)
        elif intent=="save-project":
            current=w.model.plan()
            if current.changes and not current.errors and not w.extra and not w.tx and not w.tx_busy:w.save_project()
        elif intent=="prepare-snapshot" and not w.tx and not w.tx_busy and not w.model.plan().errors:w.prepare()
        elif intent=="evaluate-nix" and w.tx and not w.tx_busy and w.tx_stage not in ("built","checked"):w.run_stage("check")
        elif intent=="build-snapshot" and w.tx and not w.tx_busy and w.tx_stage=="checked":w.run_stage("build")
        elif intent=="release-snapshot" and w.tx and not w.tx_busy:w.release_tx()
        elif intent=="cancel-operation" and w.tx_busy and w.tx_cancel is not None:w.tx_cancel.set()
    for intent in ("undo-last","discard-all","save-project","prepare-snapshot","evaluate-nix","build-snapshot","release-snapshot","cancel-operation"):
        page.connect(intent,dispatch,intent)
    window.content.append(page)
    slot=page.get_first_child()
    while slot is not None and slot.get_name()!="mosaic-changes-conflicts":slot=slot.get_next_sibling()
    if slot is not None:
        slot.set_visible(bool(window.conflicts))
        if window.conflicts:window.conflict_controls(slot)
