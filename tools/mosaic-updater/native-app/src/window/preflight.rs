use super::*;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc,
};
impl Window {
    pub(super) fn preflight_controls(self: &Rc<Self>, l: &Loaded) {
        if !l.project.changes().is_empty() {
            self.body.append(&text(t(
                "Проверка и сборка доступны после отдельного сохранения файла.",
                "Check and build are available after saving the project file separately.",
            )));
            return;
        }
        self.button(
            &self.body,
            t("Проверить сохранённый проект…", "Check saved project…"),
            |w| {
                w.ask(
                    t(
                        "Проверить сохранённый проект в изолированной копии?",
                        "Check the saved project using a private copy?",
                    ),
                    |w| w.run_preflight(false),
                )
            },
        );
        if let Some(plan) = &l.checked {
            let info = text(&format!(
                "{} · {}\n{}\n{}",
                t("Записей в каталоге", "Catalogue records"),
                plan.catalog_count(),
                plan.derivation(),
                plan.result_path()
            ));
            info.set_selectable(true);
            self.body.append(&info);
            self.button(&self.body,t("Собрать проверенную копию…","Build checked copy…"),|w|w.ask(t("Собрать проверенную конфигурацию без активации? Это может занять время и место на диске.","Build the checked configuration without activation? This may take time and disk space."),|w|w.run_preflight(true)));
        }
    }
    fn run_preflight(self: &Rc<Self>, build: bool) {
        if self.project_busy.get() || self.dirty() {
            return;
        }
        let cancel = Arc::new(AtomicBool::new(false));
        let cancel_btn = cancel.clone();
        let popup = gtk::Window::builder()
            .transient_for(&self.window)
            .modal(true)
            .title(if build {
                t("Сборка без активации", "Build without activation")
            } else {
                t("Проверка проекта", "Check project")
            })
            .build();
        let body = gtk::Box::new(gtk::Orientation::Vertical, 8);
        body.append(&text(t(
            "Операция выполняется в изолированной копии. Рабочий проект не изменяется.",
            "Running on a private copy. The working project is unchanged.",
        )));
        let stop = gtk::Button::with_label(t("Отменить операцию", "Cancel operation"));
        stop.connect_clicked(move |b| {
            cancel_btn.store(true, Ordering::Release);
            b.set_label(t("Отменяю…", "Cancelling…"));
            b.set_sensitive(false);
        });
        let on_close = cancel.clone();
        popup.connect_close_request(move |_| {
            on_close.store(true, Ordering::Release);
            glib::Propagation::Proceed
        });
        body.append(&stop);
        popup.set_child(Some(&body));
        popup.present();
        let io = self.io;
        self.project_job(
            move |l, state| {
                let plan_id = if build {
                    l.plan_id.clone()
                } else {
                    mosaic_updater_core::project::digest_bytes(
                        glib::uuid_string_random().as_bytes(),
                    )
                };

                // Return the worker result itself so the progress window is closed
                // on validation, cancellation and Nix failures as well as success.
                let r = (|| {
                    if !l.project.changes().is_empty() {
                        return Err(t("Проект изменился.", "Project has changed.").into());
                    }
                    if build {
                        let mut plan = l
                            .checked
                            .take()
                            .ok_or(t("Сначала проверьте проект.", "Check the project first."))?;
                        let out = plan.build(&cancel)?;
                        Ok(format!(
                            "{}: {out}",
                            t("Сборка завершена без активации", "Built without activation")
                        ))
                    } else {
                        l.checked = None;
                        let result = (io.check)(&l.root, l.project.baseline(), &cancel)?;
                        l.checked = Some(result);
                        l.plan_id = plan_id.clone();
                        Ok(t(
                            "Проверка завершена. Сборка не запускалась.",
                            "Check passed. No build was started.",
                        )
                        .to_owned())
                    }
                })();
                let stage = if cancel.load(Ordering::Acquire) && r.is_err() {
                    "cancelled"
                } else {
                    match (build, r.is_ok()) {
                        (true, true) => "built",
                        (true, false) => "build-failed",
                        (false, true) => "checked",
                        (false, false) => "check-failed",
                    }
                };
                let event = crate::events::append(&l.root, state, &plan_id, stage);
                l.history = None;
                Ok(match event {
                    Ok(()) => r,
                    Err(e) => r
                        .map(|s| format!("{s} · {e}"))
                        .map_err(|why: String| format!("{why} · {e}")),
                })
            },
            move |w, r: Result<String, String>| {
                popup.close();
                match r {
                    Ok(s) => w.say(&s),
                    Err(e) => w.say(&e),
                }
            },
        );
    }
}
