#!/usr/bin/env bash
# Run as the authenticated desktop user, with that user's systemd bus.
set -Eeuo pipefail

if (( EUID == 0 )); then
  printf 'Запусти restart-mosaic.sh от пользователя рабочего стола или используй install.sh с правами root.\n' >&2
  exit 1
fi
system=$(readlink -f -- "${1:-/nix/var/nix/profiles/system}")
units=(mosaic-services.service mosaic-shell.service)

refresh_files_launcher() {
  local desktop_id=org.mosaic.Files.desktop
  local desktop="${XDG_DATA_HOME:-$HOME/.local/share}/applications/$desktop_id"
  local current="/nix/var/nix/profiles/system/sw/share/applications/$desktop_id"
  if [[ ! -x "$system/sw/bin/mosaic-files" || ! -f "$system/sw/share/applications/$desktop_id" ]]; then
    return 0
  fi
  if [[ ! -e "$desktop" && ! -L "$desktop" ]]; then
    mkdir -p -- "${desktop%/*}"
    ln -s -- "$current" "$desktop"
  elif [[ $(readlink -- "$desktop" || true) != "$current" ]]; then
    printf 'Используется пользовательский ярлык проводника: %s\n' "$desktop" >&2
    return 1
  fi
}

close_previous_files() {
  local bus=org.mosaic.Files result pid running new ctl windows epoch id app
  result=$(busctl --user --timeout=2s call org.freedesktop.DBus /org/freedesktop/DBus \
    org.freedesktop.DBus GetConnectionUnixProcessID s "$bus" 2>/dev/null) || return 0
  [[ $result =~ ^u\ ([0-9]+)$ ]] || return 1
  pid=${BASH_REMATCH[1]}
  running=$(readlink -f -- "/proc/$pid/exe") || return 0
  new=$(readlink -f -- "$system/sw/bin/mosaic-files")
  [[ ${running%/*} != "${new%/*}" ]] || return 0

  ctl="$system/sw/bin/shellctl"
  windows=$("$ctl" windows) || return 1
  while IFS=$'\t' read -r epoch id app _; do
    if [[ ${app,,} == '"org.mosaic.files"' ]]; then
      "$ctl" window close "$epoch" "$id" || true
    fi
  done <<< "$windows"
  for _ in {1..30}; do
    [[ -e "/proc/$pid/exe" ]] || return 0
    sleep 0.1
  done
  printf 'Предыдущий Mosaic Files ещё открыт. Закрой его окна, чтобы значок запустил новую версию.\n' >&2
}

if systemctl --user is-active --quiet mosaic-shell.service; then
  :
else
  status=$?
  # systemctl uses 3 for inactive and 4 for unknown.
  if [[ "$status" == 3 || "$status" == 4 ]]; then
    printf 'Обновление текущей сессии пропущено: служба mosaic-shell не запущена.\n'
    exit 0
  fi
  exit "$status"
fi

for unit in "${units[@]}"; do
  [[ -x "$system/sw/bin/${unit%.service}" ]] || exit 1
done

launcher_bin=
if [[ -x "$system/sw/bin/mosaic-umu-run" ]]; then
  launcher=$(readlink -f -- "$system/sw/bin/mosaic-umu-run")
  launcher_bin=${launcher%/*}
  bash_executable=$(readlink -f -- "$BASH")
fi

unit_dir="${XDG_RUNTIME_DIR:?}/systemd/user"
filename=90-nixos-config-install.conf
stage=$(mktemp -d "$XDG_RUNTIME_DIR/mosaic-restart.XXXXXXXX")
changed=()
ready=0
cleanup() {
  local status=$? unit target
  trap - EXIT INT TERM HUP
  if [[ "$ready" == 0 ]] && (( ${#changed[@]} > 0 )); then
    for unit in "${changed[@]}"; do
      target="$unit_dir/$unit.d/$filename"
      if [[ -e "$stage/$unit.old" || -L "$stage/$unit.old" ]]; then
        mv -Tf -- "$stage/$unit.old" "$target" || :
      else
        rm -f -- "$target" || :
      fi
    done
    systemctl --user daemon-reload || :
  fi
  rm -rf -- "$stage"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

for unit in "${units[@]}"; do
  target="$unit_dir/$unit.d/$filename"
  mkdir -p -- "${target%/*}"
  if [[ -e "$target" || -L "$target" ]]; then cp -a -- "$target" "$stage/$unit.old"; fi
  executable="$system/sw/bin/${unit%.service}"
  {
    printf '[Service]\nKillMode=process\nExecStart=\n'
    if [[ "$unit" == mosaic-shell.service && -n "$launcher_bin" ]]; then
      # Use the launcher's own bin directory and inherit the UWSM session PATH.
      printf 'ExecStart=:"%s" -c "export PATH=\\"$1:$PATH\\"; exec \\"$2\\"" _ "%s" "%s"\n' \
        "$bash_executable" "$launcher_bin" "$executable"
    else
      printf 'ExecStart="%s"\n' "$executable"
    fi
  } > "$stage/$unit.new"
  changed+=("$unit")
  mv -Tf -- "$stage/$unit.new" "$target"
done

systemctl --user daemon-reload
for unit in "${units[@]}"; do
  [[ $(systemctl --user show --property=KillMode --value "$unit") == process ]] || exit 1
  command=$(systemctl --user show --property=ExecStart --value "$unit")
  executable="$system/sw/bin/${unit%.service}"
  if [[ "$unit" == mosaic-shell.service && -n "$launcher_bin" ]]; then
    [[ "$command" == *"path=$bash_executable ;"* &&
       "$command" == *" $launcher_bin $executable ;"* ]] || exit 1
  else
    [[ "$command" == *"path=$executable ;"* ]] || exit 1
  fi
done
refresh_files_launcher
if [[ -x "$system/sw/bin/mosaic-files" ]]; then
  close_previous_files
fi
# Keep the overrides even if startup fails so another restart cannot kill old children.
ready=1
systemctl --user restart "${units[@]}"
printf 'VibeShell и её фоновые службы обновлены в текущем сеансе.\n'
