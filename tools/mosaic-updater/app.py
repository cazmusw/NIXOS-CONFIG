"""Mosaic Updates GTK application."""

import argparse
import concurrent.futures
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("GioUnix", "2.0")
from gi.repository import Gio, GioUnix, GLib, Gtk, Pango

import backend


def desktop_inventory():
    rows = []
    flatpaks = {}
    if shutil.which("flatpak"):
        try:
            output = backend.command("flatpak", "list", "--app", "--columns=application,version", timeout=8)
            flatpaks = dict(line.split("\t", 1) for line in output.splitlines() if "\t" in line)
        except (RuntimeError, subprocess.SubprocessError):
            pass
    for app in Gio.AppInfo.get_all():
        if not app.should_show() or not app.get_id():
            continue
        executable = app.get_executable() or ""
        path = str(Path(shutil.which(executable) or executable).resolve()) if executable else ""
        store = backend.package_parts(path.split("/bin/", 1)[0]) if path.startswith("/nix/store/") else None
        version = store[1] if store else ""
        if isinstance(app, GioUnix.DesktopAppInfo):
            version = (version or app.get_string("X-AppImage-Version")
                       or flatpaks.get(app.get_string("X-Flatpak")) or "")
        rows.append((app.get_id().removesuffix(".desktop"), app.get_display_name(),
                     store[0] if store else "", Path(executable).name, version))
    return rows


class Window(Gtk.ApplicationWindow):
    columns = ("Приложение", "Установлена", "В конфигурации", "Последняя", "Источник")

    def __init__(self, app, directory):
        super().__init__(application=app, title="Обновления Mosaic",
                         default_width=950, default_height=680)
        self.rows = {}
        self.configured = {}
        self.results = None
        self.names = []
        self.offset = 0
        self.query = ""
        self.releases = {}
        self.directory = None
        self.busy = False
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.groups = [Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _ in self.columns]

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        self.set_child(page)
        toolbar = Gtk.Box(spacing=8)
        self.path = Gtk.Entry(text=str(directory), hexpand=True,
                              placeholder_text="Папка NIXOS-CONFIG")
        self.path.set_tooltip_text("Путь к рабочей копии NIXOS-CONFIG")
        self.path.connect("activate", self.load)
        toolbar.append(self.path)
        self.browse = Gtk.Button(icon_name="folder-open-symbolic",
                                 tooltip_text="Выбрать папку NIXOS-CONFIG")
        self.browse.connect("clicked", self.choose_directory)
        toolbar.append(self.browse)
        self.open = Gtk.Button(label="Открыть конфиг")
        self.open.connect("clicked", self.load)
        toolbar.append(self.open)
        self.check = Gtk.Button(label="Проверить обновления")
        self.check.add_css_class("suggested-action")
        self.check.connect("clicked", self.check_updates)
        toolbar.append(self.check)
        page.append(toolbar)

        filters = Gtk.Box(spacing=12)
        self.search = Gtk.SearchEntry(placeholder_text="Имя приложения или пакета · Enter для поиска в Nixpkgs", hexpand=True)
        self.search.connect("search-changed", self.refilter)
        self.search.connect("activate", self.find_packages)
        filters.append(self.search)
        self.find = Gtk.Button(label="Найти в Nixpkgs")
        self.find.connect("clicked", self.find_packages)
        filters.append(self.find)
        self.back = Gtk.Button(label="К приложениям")
        self.back.connect("clicked", self.back_to_apps)
        filters.append(self.back)
        self.available = Gtk.CheckButton(label="Только с обновлениями")
        self.available.connect("toggled", self.refilter)
        filters.append(self.available)
        page.append(filters)

        table = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, vexpand=True)
        table.add_css_class("card")
        self.header = header = self.line(self.columns)
        header.add_css_class("heading")
        table.append(header)
        table.append(Gtk.Separator())
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.set_filter_func(self.visible)
        self.list.connect("row-selected", self.row_selected)
        self.empty = Gtk.Label(label="Нет приложений", margin_top=20)
        self.list.set_placeholder(self.empty)
        self.scroller = scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.set_child(self.list)
        table.append(scroller)
        page.append(table)

        self.details = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.details.add_css_class("dim-label")
        page.append(self.details)
        footer = Gtk.Box(spacing=8)
        self.spinner = Gtk.Spinner()
        footer.append(self.spinner)
        self.status = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        footer.append(self.status)
        self.more = Gtk.Button(label="Ещё")
        self.more.connect("clicked", self.fetch_more)
        footer.append(self.more)
        self.reset = Gtk.Button(label="Снять выбор")
        self.reset.connect("clicked", lambda *_: self.confirm_source(True))
        footer.append(self.reset)
        self.choose = Gtk.Button(label="Добавить в конфиг")
        self.choose.connect("clicked", lambda *_: self.confirm_source(False))
        self.choose.add_css_class("suggested-action")
        footer.append(self.choose)
        self.apply = Gtk.Button(label="Записать обновление")
        self.apply.connect("clicked", self.confirm_update)
        footer.append(self.apply)
        self.install = Gtk.Button(label="Собрать и установить…")
        self.install.connect("clicked", self.confirm_install)
        footer.append(self.install)
        page.append(footer)
        self.load()

    def line(self, values):
        box = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=7, margin_bottom=7)
        for index, value in enumerate(values):
            label = Gtk.Label(label=value or "—", xalign=0, ellipsize=Pango.EllipsizeMode.END,
                              width_chars=8, max_width_chars=24, hexpand=index == 0)
            label.set_tooltip_text(value or None)
            self.groups[index].add_widget(label)
            box.append(label)
        return box

    def visible(self, row):
        if hasattr(row, "package"):
            return True
        text = self.search.get_text().strip().casefold()
        item = row.item
        return (not self.available.get_active() or item.update) and (
            text in item.title.casefold() or text in item.name.casefold())

    def refilter(self, *_):
        self.list.invalidate_filter()
        selected = self.list.get_selected_row()
        if selected and not self.visible(selected):
            self.list.unselect_all()
        self.row_selected(self.list, self.list.get_selected_row())

    def show_rows(self):
        old = self.list.get_selected_row()
        selected = getattr(old, "key", None)
        self.results = None
        self.set_columns(self.columns)
        self.empty.set_text("Нет приложений · Enter для поиска в Nixpkgs")
        while child := self.list.get_first_child():
            self.list.remove(child)
        for key, item in sorted(self.rows.items(), key=lambda pair: (not pair[1].update, pair[1].title.casefold())):
            sources = {"nixpkgs": "NixOS", "nixpkgs-unstable": "NixOS Unstable",
                       "vibeshell": "GitHub", "discord-phoenix": "Tangled",
                       "upstream": "Официальный релиз"}
            row = Gtk.ListBoxRow()
            row.item = item
            row.key = key
            latest = item.latest or ("Нет данных" if item.check_error else "")
            line = self.line((item.title, item.installed, item.configured, latest,
                              sources.get(item.source, item.source) or "Вне конфига"))
            if item.update:
                line.get_first_child().add_css_class("accent")
            row.set_child(line)
            self.list.append(row)
            if selected == key:
                self.list.select_row(row)
        self.row_selected(self.list, self.list.get_selected_row())

    def row_selected(self, _, row):
        can_write = self.directory is not None and os.access(self.directory, os.W_OK)
        catalog = self.results is not None
        self.find.set_sensitive(not self.busy and self.directory is not None)
        self.search.set_sensitive(not self.busy or not catalog)
        self.available.set_visible(not catalog)
        self.apply.set_visible(not catalog)
        self.back.set_visible(catalog)
        self.back.set_sensitive(not self.busy)
        self.choose.set_visible(catalog)
        self.more.set_visible(catalog and self.offset < len(self.names))
        self.reset.set_visible(False)
        self.more.set_sensitive(not self.busy and self.query == self.search.get_text().strip())
        self.apply.set_sensitive(bool(can_write and not self.busy and not catalog
                                      and row and hasattr(row, "item") and row.item.update))
        self.install.set_sensitive(bool(not self.busy and self.directory is not None
                                        and (self.directory / "install.sh").is_file()))
        self.check.set_sensitive(not catalog and not self.busy and self.directory is not None)
        self.path.set_sensitive(not self.busy)
        self.browse.set_sensitive(not self.busy)
        self.open.set_sensitive(not self.busy)
        self.details.set_tooltip_text(None)
        if catalog:
            pkg = getattr(row, "package", None)
            valid = self.query == self.search.get_text().strip()
            self.choose.set_sensitive(bool(valid and can_write and not self.busy and pkg and not pkg.blocked))
            self.reset.set_visible(bool(pkg and pkg.choice))
            self.reset.set_sensitive(valid and can_write and not self.busy)
            if not valid:
                self.details.set_text("Запрос изменён. Нажмите Enter для нового поиска.")
            elif not pkg:
                self.details.set_text("")
            else:
                self.choose.set_label("Сменить источник" if pkg.configured else "Добавить в конфиг")
                detail = pkg.blocked or f"{backend.SOURCES}   {pkg.snippet}   →   {pkg.version}"
                if pkg.choice:
                    detail += f"  ·  Выбрано в конфиге: {pkg.choice}"
                self.details.set_text(detail)
            return
        if not row:
            self.details.set_text("")
            return
        item = row.item
        if item.check_error:
            self.details.set_text(item.check_error[:350])
            self.details.set_tooltip_text(item.check_error)
            return
        if item.details:
            self.details.set_text(item.details[:350])
        elif not item.source:
            self.details.set_text("Для этого приложения источник обновлений не задан в NIXOS-CONFIG.")
        elif item.latest and item.latest != item.installed and item.configured == item.latest:
            self.details.set_text("Эта версия уже записана в конфигурацию. Она появится после установки поколения.")
        else:
            self.details.set_text("")

    def work(self, status, function, done):
        self.busy = True
        self.status.set_text(status)
        self.status.set_tooltip_text(None)
        self.spinner.start()
        self.row_selected(self.list, self.list.get_selected_row())
        future = self.pool.submit(function)

        def finish():
            self.busy = False
            self.spinner.stop()
            try:
                done(future.result())
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                message = str(error)
                self.status.set_text(message)
                self.status.set_tooltip_text(message)
            self.row_selected(self.list, self.list.get_selected_row())
            return GLib.SOURCE_REMOVE

        future.add_done_callback(lambda _: GLib.idle_add(finish))

    def choose_directory(self, *_):
        dialog = Gtk.FileDialog(title="Выбрать папку NIXOS-CONFIG")
        if self.directory is not None:
            dialog.set_initial_folder(Gio.File.new_for_path(str(self.directory)))

        def finish(dialog, result):
            try:
                file = dialog.select_folder_finish(result)
            except GLib.Error as error:
                if not error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                    self.status.set_text(str(error))
                return
            directory = file.get_path()
            if directory is None:
                self.status.set_text("Выберите локальную папку NIXOS-CONFIG.")
                return
            self.path.set_text(directory)
            self.load()

        dialog.select_folder(self, None, finish)

    def load(self, *_):
        if self.busy:
            return
        input_path = self.path.get_text().strip()
        try:
            directory = backend.config_directory(input_path)
        except (OSError, RuntimeError, ValueError) as error:
            message = str(error)

            def show_error():
                self.status.set_text(message)
                self.status.set_tooltip_text(message)

            def show_inventory(rows):
                self.rows = rows
                self.show_rows()
                show_error()

            if self.rows:
                show_error()
            else:
                self.work("Читаю активное поколение…",
                          lambda: backend.items({}, desktop_inventory()), show_inventory)
            return

        def run():
            configured = backend.catalog(directory)
            return configured, backend.items(configured, desktop_inventory())

        def done(result):
            self.configured, self.rows = result
            self.directory = directory
            self.path.set_text(str(directory))
            self.releases = {}
            self.show_rows()
            self.status.set_text("Для поиска по Stable и Unstable введите имя пакета и нажмите Enter")

        self.work("Читаю активное поколение…", run, done)

    def set_columns(self, titles):
        label = self.header.get_first_child()
        for title in titles:
            label.set_text(title)
            label.set_tooltip_text(title)
            label = label.get_next_sibling()

    def back_to_apps(self, *_):
        self.search.set_text("")
        self.show_rows()
        self.status.set_text(f"Приложений и пакетов: {len(self.rows)}")

    def find_packages(self, *_):
        if self.busy or self.directory is None:
            return
        query = self.search.get_text().strip()
        if not query:
            self.search.grab_focus()
            self.status.set_text("Введите имя пакета, например ripgrep или python3Packages.requests")
            return

        def run():
            names = backend.package_matches(self.directory, query)
            return names, backend.package_page(self.directory, names[:backend.PAGE], self.configured)

        def done(result):
            self.names, packages = result
            self.query = query
            self.results = []
            self.offset = 0
            self.set_columns(("Пакет", "В конфиге", "Stable", "Unstable", "Предложение"))
            self.empty.set_text("Нет доступных пакетов. Уточните имя или посмотрите следующую страницу.")
            while child := self.list.get_first_child():
                self.list.remove(child)
            self.append_packages(packages)
            self.scroller.get_vadjustment().set_value(0)

        self.work("Ищу в Stable и Unstable из flake.lock…", run, done)

    def fetch_more(self, *_):
        names = self.names[self.offset:self.offset + backend.PAGE]
        self.work("Сравниваю версии…",
                  lambda: backend.package_page(self.directory, names, self.configured),
                  self.append_packages)

    def append_packages(self, packages):
        self.offset = min(len(self.names), self.offset + backend.PAGE)
        for pkg in packages:
            row = Gtk.ListBoxRow()
            row.package = pkg
            recommendation = ("Выбран" if pkg.choice else "—") if pkg.blocked else pkg.preferred.capitalize()
            row.set_child(self.line((pkg.name, pkg.configured, pkg.stable, pkg.unstable, recommendation)))
            self.list.append(row)
            self.results.append(pkg)
        if self.results and not self.list.get_selected_row():
            self.list.select_row(self.list.get_row_at_index(0))
        self.status.set_text(f"Пакетов: {len(self.results)}  ·  Проверено имён: {self.offset} из {len(self.names)}")

    def confirm_source(self, remove):
        pkg = getattr(self.list.get_selected_row(), "package", None)
        if not pkg or self.busy or self.query != self.search.get_text().strip():
            return
        title = f"Снять выбор источника для {pkg.name}?" if remove else f"Выбрать {pkg.name} {pkg.version}?"
        change = (f"Удалить запись о {pkg.name}. Если пакет не добавлен отдельно, он исчезнет из следующего поколения."
                  if remove else f"Записать {pkg.snippet}. Версия зависит от выбранного канала в flake.lock.")
        detail = f"{backend.SOURCES}\n{change}\nФайлы flake.lock и versions/updates.json останутся без изменений."

        def run():
            resolved = backend.write_package(self.directory, pkg, remove)
            return resolved, backend.items(resolved, desktop_inventory())

        def done(result):
            self.configured, self.rows = result
            self.releases = {}
            self.available.set_active(False)
            self.search.set_text(pkg.name)
            self.show_rows()
            self.status.set_text("Выбор сохранён. Для применения нажмите «Собрать и установить…».")

        self.ask(title, detail, lambda: self.work("Проверяю конфигурацию NixOS…", run, done))

    def check_updates(self, *_):
        if self.busy or self.directory is None:
            return

        def done(result):
            self.rows, self.releases = result
            self.show_rows()
            total = len({row.name for row in self.rows.values() if row.update})
            missing = len({row.name for row in self.rows.values() if row.check_error})
            status = f"Доступно обновлений: {total}"
            if missing:
                status += f" · Без данных: {missing}"
            self.status.set_text(status)

        self.work("Проверяю источники версий…",
                  lambda: backend.compare_sources(self.directory, self.rows), done)

    def ask(self, title, detail, accepted):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, text=title, secondary_text=detail)
        dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
        dialog.add_button("Продолжить", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def respond(window, response):
            window.close()
            if response == Gtk.ResponseType.OK:
                accepted()

        dialog.connect("response", respond)
        dialog.present()

    def confirm_update(self, *_):
        row = self.list.get_selected_row()
        if not row or not row.item.update:
            return
        item = row.item
        release = self.releases.get(item.name)
        detail = (f"Версия {item.latest} и её контрольная сумма будут сохранены в versions/updates.json."
                  if release else
                  f"Будет обновлён вход {item.source} в flake.lock. Это может обновить и другие пакеты этого источника.")

        def done(resolved):
            self.configured = resolved
            for key, row in self.rows.items():
                if row.name in resolved:
                    version = resolved[row.name]["version"]
                    self.rows[key] = replace(row, configured=version,
                                             update=row.update and row.configured == version)
            self.show_rows()
            self.status.set_text("Конфигурация проверена и записана")

        self.ask(f"Обновить {item.title}?", detail,
                 lambda: self.work("Подготавливаю и проверяю изменения…",
                                   lambda: backend.write_update(self.directory, item, release), done))

    def confirm_install(self, *_):
        script = self.directory / "install.sh"
        command = ["sudo", "bash", str(script)]

        def launch():
            terminal = shutil.which("alacritty")
            if terminal:
                subprocess.Popen([terminal, "-e", *command], cwd=self.directory, start_new_session=True)
                self.status.set_text("Установка запущена в терминале")
            else:
                self.get_clipboard().set(shlex.join(command))
                self.status.set_text("Команда установки скопирована")

        self.ask("Установить поколение NixOS?",
                 "Установщик активирует поколение в текущем сеансе. Новые версии приложений откроются при следующем запуске. Некоторые системные службы могут перезапуститься.",
                 launch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path("/mnt/main/PROJECTS/VISUAL STUDIO/NIXOS-CONFIG")
    parser.add_argument("config", type=Path, nargs="?", default=default if default.is_dir() else Path("/etc/nixos"))
    parser.add_argument("--list-json", action="store_true", help="print the local inventory")
    args = parser.parse_args()
    if args.list_json:
        try:
            root = backend.config_directory(args.config)
            configured = backend.catalog(root)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            parser.exit(1, f"{error}\n")
        print(json.dumps([asdict(row) for row in backend.items(configured, desktop_inventory()).values()],
                         ensure_ascii=False))
        return 0
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = Gtk.Application(application_id="org.mosaic.Updater")
    app.connect("activate", lambda application: (application.get_active_window() or
                                                   Window(application, args.config)).present())
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
