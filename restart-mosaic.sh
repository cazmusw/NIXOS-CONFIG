#!/usr/bin/env bash
# Run as the authenticated desktop user, with that user's systemd bus.
set -Eeuo pipefail

system=$1
units=(mosaic-services.service mosaic-shell.service)
if systemctl --user is-active --quiet mosaic-shell.service; then
  :
else
  status=$?
  # systemctl uses 3 for inactive and 4 for unknown.
  if [[ "$status" == 3 || "$status" == 4 ]]; then exit 0; fi
  exit "$status"
fi

for unit in "${units[@]}"; do
  [[ -x "$system/sw/bin/${unit%.service}" ]] || exit 1
done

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
  printf '[Service]\nKillMode=process\nExecStart=\nExecStart="%s/sw/bin/%s"\n' \
    "$system" "${unit%.service}" > "$stage/$unit.new"
  changed+=("$unit")
  mv -Tf -- "$stage/$unit.new" "$target"
done

systemctl --user daemon-reload
for unit in "${units[@]}"; do
  [[ $(systemctl --user show --property=KillMode --value "$unit") == process ]] || exit 1
  command=$(systemctl --user show --property=ExecStart --value "$unit")
  [[ "$command" == *"path=$system/sw/bin/${unit%.service} ;"* ]] || exit 1
done
# Keep the overrides even if startup fails so another restart cannot kill old children.
ready=1
systemctl --user restart "${units[@]}"
printf 'VibeShell и её фоновые службы обновлены в текущем сеансе.\n'
