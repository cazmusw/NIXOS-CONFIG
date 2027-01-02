#!/usr/bin/env bash
# Install as /etc/nixos and refresh the running Mosaic services separately.
set -Eeuo pipefail

ETC_DIR=/etc
LOCK_FILE=/run/nixos-config-install.lock
SOURCE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
mode=install
profile_user=''
grub_device=''
while (( $# )); do
  case "$1" in
    --check) mode=check ;;
    --user|--grub-device)
      [[ $# -ge 2 && -n $2 && $2 != -* ]] || { echo "Пропущено значение $1" >&2; exit 2; }
      if [[ $1 == --user ]]; then profile_user=$2; else grub_device=$2; fi
      shift ;;
    -h|--help)
      echo 'sudo bash install.sh [--check] [--user ИМЯ] [--grub-device ДИСК]'
      echo 'Без --check выполняется установка и переключение системы. Для BIOS укажи диск GRUB.'
      exit 0 ;;
    *) printf 'Неизвестный аргумент: %s\n' "$1" >&2; exit 2 ;;
  esac
  shift
done

for tool in nix cp mktemp rm mv; do
  command -v "$tool" >/dev/null || { printf 'Не найдена команда: %s\n' "$tool" >&2; exit 1; }
done
for file in flake.nix flake.lock; do
  [[ -f "$SOURCE_DIR/$file" ]] || { printf 'Нет файла: %s/%s\n' "$SOURCE_DIR" "$file" >&2; exit 1; }
done

if [[ "$mode" == install ]]; then
  if [[ $(id -u) != 0 ]]; then
    printf 'Запусти установку с правами администратора:\n  sudo bash %q\n' "$SOURCE_DIR/install.sh" >&2
    exit 1
  fi
  command -v nixos-rebuild >/dev/null || { printf 'Нужна установленная NixOS.\n' >&2; exit 1; }
  command -v flock >/dev/null || { printf 'Не найдена команда flock.\n' >&2; exit 1; }
  exec 9>"$LOCK_FILE"
  flock -n 9 || { printf 'Другой установщик уже работает.\n' >&2; exit 1; }
  if [[ -L "$ETC_DIR/nixos" || ( -e "$ETC_DIR/nixos" && ! -d "$ETC_DIR/nixos" ) ]]; then
    printf '%s/nixos должен быть обычной папкой, а не ссылкой или файлом.\n' "$ETC_DIR" >&2
    exit 1
  fi
fi

work_dir=''
stage_dir=''
backup_dir=''
old_moved=0
new_installed=0
success=0
cleanup() {
  local status=$?
  trap - EXIT INT TERM HUP
  # Restore config files if publishing or switching the generation failed.
  if [[ "$mode" == install && "$success" == 0 && "$new_installed" == 1 ]]; then
    local failed_dir
    failed_dir=$(mktemp -d "$ETC_DIR/nixos.failed.XXXXXXXX")
    if mv -T -- "$ETC_DIR/nixos" "$failed_dir/config"; then
      printf 'Новый конфиг сохранён для диагностики: %s/config\n' "$failed_dir" >&2
    else
      printf 'Не удалось переместить новый конфиг. Резервная копия: %s\n' "$backup_dir" >&2
    fi
    printf 'Если новое поколение уже выбрано, для отката: sudo nixos-rebuild switch --rollback\n' >&2
  fi
  if [[ "$success" == 0 && "$old_moved" == 1 ]]; then
    if [[ ! -e "$ETC_DIR/nixos" && ! -L "$ETC_DIR/nixos" ]] && mv -T -- "$backup_dir" "$ETC_DIR/nixos"; then
      printf 'Исходный /etc/nixos восстановлен.\n' >&2
    else
      printf 'Восстанови конфиг вручную из: %s\n' "$backup_dir" >&2
    fi
  fi
  [[ -z "$stage_dir" ]] || rm -rf -- "$stage_dir"
  [[ -z "$work_dir" ]] || rm -rf -- "$work_dir"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

# Freeze the input before building. This also supports running from /etc/nixos.
work_dir=$(mktemp -d "${TMPDIR:-/tmp}/nixos-install.XXXXXXXX")
mkdir -- "$work_dir/config"
cp -a -- "$SOURCE_DIR/." "$work_dir/config/"
profile_dir="$work_dir/config/hosts/nixos"
[[ -d $profile_dir && ! -L $work_dir/config/hosts && ! -L $profile_dir ]] || { echo "Нет каталога профиля" >&2; exit 1; }
bash "$profile_dir/prepare-profile.sh" "$profile_user" "$grub_device" > "$work_dir/profile.nix"
[[ -s $work_dir/profile.nix ]] || { echo "Пустой аппаратный профиль" >&2; exit 1; }
mv -T -- "$work_dir/profile.nix" "$profile_dir/hardware-configuration.nix"
flake="path:$work_dir/config#nixosConfigurations.nixos.config.system.build.toplevel"
# Keep both stages on the local daemon by default, including under sudo.
export NIX_REMOTE="${NIX_REMOTE:-daemon}"
printf 'Сборка конфигурации nixos…\n'
system=$(nix --extra-experimental-features 'nix-command flakes' build \
  "$flake" --no-link --no-update-lock-file --print-build-logs --print-out-paths --max-jobs 1 --cores 1)

if [[ "$mode" == check ]]; then
  printf 'Сборка успешна. /etc/nixos не изменён, система не переключалась.\n'
  success=1
  exit 0
fi

# Stage on the same filesystem as /etc/nixos so publishing uses rename.
stage_dir=$(mktemp -d "$ETC_DIR/.nixos-install.XXXXXXXX")
cp -a -- "$work_dir/config/." "$stage_dir/"
chown -R root:root -- "$stage_dir"
chmod -R go-w -- "$stage_dir"
chmod 755 -- "$stage_dir"
if [[ -d "$ETC_DIR/nixos" ]]; then
  backup_dir=$(mktemp -d "$ETC_DIR/nixos.backup.$(date +%Y%m%d-%H%M%S).XXXXXXXX")
  rmdir -- "$backup_dir"
  mv -T -- "$ETC_DIR/nixos" "$backup_dir"
  old_moved=1
  printf 'Резервная копия: %s\n' "$backup_dir"
fi
mv -T -- "$stage_dir" "$ETC_DIR/nixos"
stage_dir=''
new_installed=1
printf 'Применение нового поколения NixOS…\n'
nixos-rebuild switch --flake "path:$ETC_DIR/nixos#nixos" --no-update-lock-file --max-jobs 1 --cores 1
success=1
printf 'Поколение NixOS активировано. Уже открытые приложения нужно запустить заново.\n'
[[ -z "$backup_dir" ]] || printf 'Предыдущие файлы: %s\n' "$backup_dir"

desktop_user=${SUDO_USER:-}
if [[ -z "$desktop_user" || "$desktop_user" == root ]]; then
  # A root login has no original sudo user. Only select a desktop if its
  # owner can be identified without guessing between local Wayland sessions.
  declare -A desktop_uids=()
  while read -r session uid rest; do
    [[ "$uid" =~ ^[1-9][0-9]*$ ]] || continue
    if properties=$(loginctl show-session "$session" -p Active -p Remote -p Type -p Class) &&
      [[ $'\n'"$properties"$'\n' == *$'\nActive=yes\n'* &&
         $'\n'"$properties"$'\n' == *$'\nRemote=no\n'* &&
         $'\n'"$properties"$'\n' == *$'\nType=wayland\n'* &&
         $'\n'"$properties"$'\n' == *$'\nClass=user\n'* ]]; then
      desktop_uids[$uid]=1
    fi
  done < <(loginctl list-sessions --no-legend --no-pager)
  case ${#desktop_uids[@]} in
    0) printf 'Обновление текущей сессии пропущено: активный локальный сеанс Wayland не найден.\n'; exit 0 ;;
    1) desktop_user=$(id -nu "${!desktop_uids[@]}") ;;
    *) printf 'Обновление текущей сессии пропущено: несколько активных сеансов Wayland. Запусти установщик через sudo из нужного сеанса.\n'; exit 0 ;;
  esac
fi

runtime="/run/user/$(id -u -- "$desktop_user")"
if [[ ! -S "$runtime/bus" ]]; then
  printf 'Обновление текущей сессии пропущено: шина пользователя %s недоступна.\n' "$desktop_user"
  exit 0
fi
desktop_cmd=(runuser -u "$desktop_user" -- env XDG_RUNTIME_DIR="$runtime"
  DBUS_SESSION_BUS_ADDRESS="unix:path:$runtime/bus")
# UWSM reload sends SIGHUP to labwc without closing Wayland clients.
labwc_unit=wayland-wm@labwc.desktop.service
if "${desktop_cmd[@]}" systemctl --user is-active --quiet "$labwc_unit"; then
  if ! "${desktop_cmd[@]}" systemctl --user reload "$labwc_unit"; then
    printf 'Не удалось перечитать настройки labwc. Выполни labwc -r в текущем сеансе.\n' >&2
  fi
fi
if ! "${desktop_cmd[@]}" bash -s -- "$system" < "$work_dir/config/restart-mosaic.sh"; then
  printf 'Поколение NixOS активировано. Ошибка обновления VibeShell в текущем сеансе.\n' >&2
  exit 1
fi
