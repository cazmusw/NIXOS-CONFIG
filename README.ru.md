# Конфигурация NixOS

## Где что менять

```text
flake.nix                 источники nixpkgs и точка входа
flake.lock                закреплённые ревизии источников
hosts/nixos/              настройки этого компьютера: диски, пользователь
modules/system/           загрузка, сеть, локаль, Nix, Docker
modules/hardware/         графика, NVIDIA, ядро, звук, питание
modules/desktop/          Labwc, вход, авторизация, порталы, тема
modules/applications/     установка и настройка приложений
settings/                 списки приложений, XML и INI рабочего стола
versions/                 выбор источников и закрепление версий
  packages.nix            каждый пакет: источник и атрибут
  craft.nix               версии и SHA256 пяти Craft-приложений
  idea.nix                версия и SHA256 IntelliJ IDEA Ultimate
  labwc.nix               версия и хеш исходников Labwc
  system.nix              семейство ядра и ветка драйвера NVIDIA
overlays/                 применение выбора пакетов
tests/                   проверки механизма выбора версий
```

`hosts/nixos/hardware-configuration.nix` содержит аппаратную конфигурацию;
при переносе на другой компьютер её нужно заменить результатом
`nixos-generate-config`. `system.stateVersion` сохранён как `26.05`.

## Выбрать stable или unstable для одного приложения

В `versions/packages.nix`:

```nix
firefox = { source = "unstable"; };
```

Остальные записи можно оставить на `stable`. Используются ревизии из
`flake.lock`, поэтому переключение источника само по себе ничего не обновляет.
Выбор применяется к системному пакету и ссылкам `pkgs.firefox` в модулях.
Внутренние зависимости пакета остаются из его исходного набора nixpkgs.

Можно выбрать альтернативный атрибут из того же источника:

```nix
firefox = { source = "stable"; attribute = "firefox-esr"; };
```

## Закрепить отдельное приложение на конкретной версии

У nixpkgs нет универсального `version = "любая версия"`: нужен рецепт сборки
из подходящей ревизии либо отдельный рецепт с исходниками и хешами.

1. Найди коммит nixpkgs, содержащий нужную версию приложения.
2. Добавь в `inputs` файла `flake.nix` независимый источник:

   ```nix
   firefox-pin.url = "github:NixOS/nixpkgs/ПОЛНЫЙ_SHA_КОММИТА";
   ```

3. В `versions/packages.nix` укажи его имя и, если нужно, проверку версии:

   ```nix
   firefox = {
     source = "firefox-pin";
     expectedVersion = "НУЖНАЯ_ВЕРСИЯ";
   };
   ```

4. Выполни `nix flake lock` в корне конфигурации. Эта команда добавит отсутствующий
   источник, сохранив уже закреплённые записи.
5. Проверь сборку командами ниже.

Значения заглавными буквами — шаблоны, замени их реальными значениями.
`expectedVersion` только проверяет версию: при несовпадении вычисление завершается
ошибкой. Для каждого приложения можно завести свой независимый input.
Для сложных пакетов смена ревизии может потребовать совместимого рецепта или модуля.

Если нужна версия, которой нет в nixpkgs, добавляй отдельный рецепт пакета:
одной смены поля `version` недостаточно, особенно для Electron, Rust и Go.

## Labwc и Craft

У Labwc сохранена сборка `0.20.3`. Меняй `version` и `hash` вместе в
`versions/labwc.nix`. Чтобы использовать готовый пакет из `packages.nix`, задай
`version = null`; тогда отдельный хеш не используется.

Для Craft меняй `version` и `sha256` в соответствующей записи `versions/craft.nix`.
URL AppImage строится автоматически. После обновления проверь запуск приложения.

IntelliJ IDEA Ultimate использует официальный архив JetBrains для Linux x86_64.
При обновлении меняй `version`, `sha256` и `buildNumber` в `versions/idea.nix`.

Ядро и NVIDIA настраиваются в `versions/system.nix`. Драйвер выбирается из
пакетов выбранного ядра, чтобы сохранить соответствие модулей.

## VibeShell

Пакет берётся из GitHub через input `vibeshell` с ревизией из `flake.lock`.
Для обновления выполни `nix flake update vibeshell`, проверь сборку и
закоммить обновлённый lock-файл.

После применения конфигурации выйди из Labwc и войди снова. UWSM запустит
пользовательские службы `mosaic-services` и `mosaic-shell` для этой сессии.
Журналы можно посмотреть командой
`journalctl --user -u mosaic-services -u mosaic-shell -b`.

Super+D открывает центр приложений VibeShell. Если есть собственный
`~/.config/labwc/rc.xml`, укажи для привязки `W-d` команду
`shellctl launcher` и выполни `labwc --reconfigure`.

**Alt+Z** открывает и скрывает игровой оверлей GPU Screen Recorder. Первый вызов запускает программу без автоматической записи. При первом запуске через сочетание клавиш новый профиль использует портал Wayland для выбора источника. Существующие настройки сохраняются. Если используется личный `~/.config/labwc/rc.xml`, добавь в раздел `<keyboard>` строку `<keybind key="A-z"><action name="Execute" command="mosaic-overlay" /></keybind>` и выполни `labwc --reconfigure`.

Папки открываются в Mosaic Files. Если в пользовательском
`mimeapps.list` папки были назначены Thunar, служба меняет эту запись
через GIO. В проводнике файлы открываются приложениями для своих MIME-типов.
Пункт «Назначить по умолчанию» в центре приложений меняет обработчик
выбранного типа для текущего пользователя.

## Добавить приложение

Добавь имя атрибута в подходящую группу `settings/package-groups.nix` и запись
источника в `versions/packages.nix`. Специальные настройки приложения размещай
в `modules/applications/` и подключай через его `default.nix`.

## Среда разработки

Группа `development` в `settings/package-groups.nix` включает GNU Make для генератора CMake `Unix Makefiles`, Ninja, Meson, Autotools, отладчики и компиляторы. Для C и C++ команды `cc` и `c++` остаются за Clang. Второй компилятор доступен через `gcc` и `g++`, Fortran через `gfortran`.

Для Rust, Python, Go, JavaScript/TypeScript, Java/Kotlin, .NET, PHP, Ruby, Lua, Perl, Zig и Flutter установлены инструменты разработки. Версии пакетов задаются в `versions/packages.nix`. Зависимости конкретного проекта оставляйте в его манифесте и lock-файле.

Список общих библиотек находится в `modules/applications/packages.nix`. После переключения поколения заново войдите в сеанс и откройте IDE, чтобы она получила обновлённые `PKG_CONFIG_PATH`, `CMAKE_PREFIX_PATH`, `CPATH`, `LIBRARY_PATH` и `LIBCLANG_PATH`. Проверка окружения для Rust и SDL на Linux выполняется командами

```sh
make --version
pkg-config --modversion sdl3 alsa libudev wayland-client xkbcommon vulkan
```

Проект с `sdl3-sys` и `build-from-source-static` собирает свою версию SDL3 через CMake, даже если доступен системный пакет SDL3.

## Basalt для Blackwell

[Basalt](https://github.com/jesdga95/basalt) устанавливается из официального архива Linux x64. Версия и SHA-256 закреплены в `versions/desktop-apps.nix`. В окружении движка доступны cuBLAS 13, FFmpeg и Python с зависимостями сервера. Для проверки без переключения поколения выполните `nix run .#basalt -- doctor`.

После установки поколения выберите модель в [руководстве Basalt](https://github.com/jesdga95/basalt/blob/v0.11.0/docs/install.md). Пример для Qwen4 требует свободного места под веса. Запускайте команды в отдельном доступном для записи каталоге вне репозитория.

```sh
basalt doctor
hf download jesdga/Qwen4-35B-A3B-Basalt Qwen4-35B-A3B-NVFP4.basalt --local-dir models
basalt serve --model "$PWD/models/Qwen4-35B-A3B-NVFP4.basalt" --host 127.0.0.1 --port 8080
```

Сборка системы не скачивает модели и не запускает сервер.

## GitHub по HTTPS

Git использует GNOME Keyring для `https://github.com`. При первом запросе в графическом сеансе введите логин GitHub и действующий токен в поле пароля Git. После успешной авторизации Git сохранит запись в связке ключей. Истёкший или отозванный токен потребуется заменить. Не добавляйте токен в URL, файлы Nix или Git.

## Запуск Windows-приложений

При открытии `.exe` из Mosaic используется Proton. `LoliLand.exe` запускается
через Wine с отдельным профилем в `mosaic-shell/windows-wine` под `XDG_DATA_HOME`
или `~/.local/share`. На XWayland лаунчер использует X11. Данные прежнего
профиля Proton остаются доступны в `mosaic-shell/windows-proton`.

`Claude Setup.exe` и `ClaudeSetup.exe` открываются через Wine в своём профиле.
Mosaic подготавливает Wine Mono, затем запускает официальный установщик с
`--exe`, чтобы тот загрузил и проверил подпись EXE-пакета Anthropic.

Ярлыки, которые установщики Wine добавляют в меню «Пуск», появятся в
центре приложений VibeShell при следующем открытии по `Win+D`.
Ярлык запускает программу с её исходным профилем Wine.

## Установка одним скриптом

Из папки этой конфигурации:

```sh
# Сначала только собрать и проверить, без изменения системных файлов.
bash ./install.sh --check

# Установить и активировать новое поколение NixOS.
sudo bash ./install.sh
```

Скрипт работает с конфигурацией рядом с собой, независимо от текущей папки.
Сначала он создаёт временный снимок файлов и собирает систему, не обновляя
`flake.lock`. При успешной сборке переносит прежний `/etc/nixos` в отдельную
папку `/etc/nixos.backup.ДАТА.СЛУЧАЙНЫЙ_СУФФИКС`, устанавливает новую копию
и выполняет `nixos-rebuild switch`. Системные приложения обновляются для новых
запусков сразу. Активные системные службы могут перезапуститься. В сеансе
пользователя, запустившего `sudo`, скрипт обновляет `mosaic-shell.service`
и `mosaic-services.service` с `KillMode=process`. Для применения новой версии
labwc нужно выйти из графического сеанса и войти снова.

При ошибке активации поколения скрипт восстанавливает прежнюю папку
конфигурации и сохраняет новую в `/etc/nixos.failed.*/config`. Ошибка
перезапуска VibeShell в пользовательском сеансе отдельно выводится в терминал.
Откат активированного поколения выполняется командой

```sh
sudo nixos-rebuild switch --rollback
```

Эта команда откатывает системное поколение. После успешной установки исходные
файлы можно вернуть из указанной резервной копии отдельно от отката поколения.
Скрипт не перезагружает компьютер. Он также поддерживает повторный запуск из
самого `/etc/nixos`. Если `/etc/nixos` — символическая ссылка, установка
останавливается до изменения файлов.

Справочник: [параметры nixos-rebuild](https://github.com/NixOS/nixpkgs/blob/master/pkgs/by-name/ni/nixos-rebuild-ng/nixos-rebuild.8.scd).

## Проверка и применение

Выполняй из корня этой папки:

```sh
# Проверка вычисления полной системной derivation, без сборки и переключения.
nix eval --raw .#nixosConfigurations.nixos.config.system.build.toplevel.drvPath

# Проверки выбора источников, закрепления и ошибок версии.
nix eval --impure --json --expr 'import ./tests/versions.nix { flake = builtins.getFlake (toString ./.); }'

# Собрать систему без переключения.
nix build .#nixosConfigurations.nixos.config.system.build.toplevel --no-link

# Применить после успешной сборки, если решишь использовать этот конфиг.
sudo nixos-rebuild switch --flake .#nixos
```

Если добавляешь конфиг в Git, перед проверкой добавь новые файлы в индекс:
flake из Git не видит неотслеживаемые файлы.

Для обновления конкретного канала: `nix flake update nixpkgs` или
`nix flake update nixpkgs-unstable`. Независимые `*-pin` при этом не обновляются.

Справочники: [закрепление inputs](https://nix.dev/manual/nix/2.34/command-ref/new-cli/nix3-flake-lock.html),
[переопределение пакетов](https://nixos.org/manual/nixpkgs/stable/#sec-pkg-overrideAttrs).

## Поиск пакетов в Mosaic Updater

Введите имя, например `ripgrep` или `python3Packages.requests`, и нажмите Enter
или «Найти в Nixpkgs». Updater сравнит версии в Stable и Unstable из текущего
`flake.lock`. При равных версиях он предпочитает Stable. Проверку обновлений
источников можно запустить отдельно кнопкой «Проверить обновления».

После подтверждения Updater проверит конфигурацию во временной копии и запишет
выбор в `settings/package-sources.json`. Например, `{"ripgrep": "unstable"}`
добавляет ripgrep из Unstable. Выбор сохраняет канал, поэтому при следующем
обновлении `flake.lock` версия может измениться. Поиск и выбор не меняют
`flake.lock` и `versions/updates.json`.

Нажмите «Собрать и установить…», чтобы применить изменения. «Снять выбор»
вернёт пакет из основной группы к исходному источнику или уберёт добавленный
пакет из списка для следующей сборки.

Если имя осталось в группе, но его запись удалена из `versions/packages.nix`,
при вычислении Nix выводит предупреждение и пропускает этот пакет. Явный
выбор в `settings/package-sources.json` имеет приоритет над группой.
