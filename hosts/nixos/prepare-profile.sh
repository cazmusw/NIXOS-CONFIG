#!/usr/bin/env bash
# Emit one self-contained host module. Only the installer's private snapshot receives it.
set -euo pipefail
export LC_ALL=C
die() { printf 'Ошибка профиля: %s\n' "$*" >&2; exit 1; }

# Never guess partition numbers or fall back to an enumeration-dependent kernel name.
stable_device() {
  local device=$1 link
  [[ -b $device ]] || die "Недоступно блочное устройство $device"
  for link in /dev/disk/by-id/* /dev/disk/by-path/* /dev/disk/by-label/*; do
    [[ -L $link && $link -ef $device ]] || continue
    [[ $link =~ ^/dev/disk/by-[a-z]+/[A-Za-z0-9._:+-]+$ ]] || continue
    printf '%s' "$link"
    return
  done
  die "Нет стабильного имени для $device"
}

rewrite_devices() {
  local line device stable pattern='"/dev/disk/by-[a-z]+/[^"]+"' rest
  while IFS= read -r line; do
    rest=$line
    while [[ $rest =~ $pattern ]]; do
      device=${BASH_REMATCH[0]}
      printf '%s' "${rest%%"$device"*}"
      stable=$(stable_device "${device:1:-1}") || return 1
      printf '"%s"' "$stable"
      rest=${rest#*"$device"}
    done
    printf '%s\n' "$rest"
  done
}

# A scan of a live image, overlay or missing ESP must never be published.
check_mount() {
  local mount=$1 source device stable block marker
  source=$(findmnt -rn -M "$mount" -o SOURCE) || die "Не смонтирован $mount"
  device=${source%%\[*}
  if [[ $device == /dev/mapper/* ]]; then
    stable=$device
  else
    stable=$(stable_device "$device")
  fi
  marker="fileSystems.\"$mount\""
  block=${scan#*"$marker"}
  block=${block%%\}*}
  [[ $scan == *"$marker"* && $block == *"\"$stable\""* ]] ||
    die "$mount не совпадает с аппаратным профилем"
}

prepare_profile() {
  local user=$1 grub=$2 account uid home wheel=false host scan esp='' loader nvidia=none point
  [[ $(uname -m) == x86_64 && -e /run/current-system ]] || die 'Нужна установленная NixOS x86_64'
  if [[ -z $user ]]; then
    user=${SUDO_USER:-$(id -un)}
    if [[ $user == root ]]; then
      user=$(getent passwd | awk -F: '$3>=1000 && $3<60000 && $6 ~ /^\/home\// {print $1}')
    fi
  fi
  [[ $user =~ ^[a-zA-Z_][a-zA-Z0-9_.-]*$ ]] || die 'Укажи существующую учётную запись через --user ИМЯ'
  account=$(getent passwd "$user") || die "Пользователь $user не найден"
  IFS=: read -r _ _ uid _ _ home _ <<< "$account"
  [[ $uid =~ ^[1-9][0-9]*$ && $home =~ ^/[a-zA-Z0-9_./-]+$ ]] || die 'Нужен обычный пользователь с домашним каталогом'
  if [[ " $(id -nG -- "$user") " == *" wheel "* ]]; then wheel=true; fi
  host=$(hostname -s)
  [[ $host =~ ^[A-Za-z0-9][A-Za-z0-9-]*$ ]] || die 'Недопустимое имя компьютера'
  if [[ -d /sys/firmware/efi ]]; then
    [[ -z $grub ]] || die '--grub-device предназначен для BIOS'
    for point in /boot/efi /efi /boot; do
      if [[ $(findmnt -rn -M "$point" -o FSTYPE || :) == vfat ]]; then esp=$point; break; fi
    done
    [[ -n $esp ]] || die 'Не найден смонтированный EFI-раздел в /boot, /boot/efi или /efi'
    if grep -q 'install-grub' /run/current-system/bin/switch-to-configuration; then
      loader=grub-efi
    elif grep -q 'install-systemd-boot' /run/current-system/bin/switch-to-configuration; then
      loader=systemd-boot
    else
      die 'Неизвестный загрузчик UEFI. Автоматическая замена отключена.'
    fi
  else
    [[ -n $grub && $(lsblk -dnro TYPE -- "$grub") == disk ]] ||
      die 'Для BIOS явно укажи целый загрузочный диск через --grub-device /dev/…'
    grub=$(stable_device "$grub")
    loader=grub-bios
  fi
  if [[ -r /proc/driver/nvidia/version ]]; then
    if grep -q 'Open Kernel Module' /proc/driver/nvidia/version; then nvidia=open; else nvidia=closed; fi
  fi
  scan=$(nixos-generate-config --show-hardware-config | rewrite_devices) || die 'Не удалось создать аппаратный профиль'
  check_mount /
  if [[ -n $esp ]]; then check_mount "$esp"; fi
  if [[ $esp != /boot ]] && findmnt -rn -M /boot >/dev/null; then check_mount /boot; fi
  printf 'Профиль: %s, %s, %s %s, NVIDIA=%s\n' "$host" "$user" "$loader" "$esp" "$nvidia" >&2
  cat <<EOF
# Generated locally by install.sh. Do not copy this profile between machines.
{ ... }: {
  networking.hostName = "$host";
  imports = [
    (import ./users.nix { name = "$user"; uid = $uid; home = "$home"; wheel = $wheel; })
    (import ./storage.nix { user = "$user"; })
    (import ../../modules/system/boot.nix { loader = "$loader"; esp = "$esp"; disk = "$grub"; })
    (import ../../modules/hardware/nvidia.nix { driver = "$nvidia"; })
    (
$scan
    )
  ];
}
EOF
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then prepare_profile "${1:-}" "${2:-}"; fi
