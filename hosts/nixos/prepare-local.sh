#!/usr/bin/env bash
# Called only on a disposable snapshot; never writes block devices.
set -euo pipefail
destination=$1
installed=$2
fail() { printf '%s\n' "$*" >&2; exit 1; }

# Install only into a running NixOS. Do not guess boot disks or use live media.
[[ $(uname -m) == x86_64 ]] || fail "Эта сборка поддерживает x86_64-linux."
[[ -d /sys/firmware/efi ]] || fail "Автоустановка поддерживает только UEFI. Legacy BIOS требует ручной конфигурации GRUB."
root=$(findmnt -rn -M / -o SOURCE)
rootdev=${root%%\[*}
[[ $rootdev == /dev/* && -b $rootdev ]] || fail "Запусти установщик из установленной NixOS, не Live USB."
efi=""
for mount in /boot/efi /boot; do
    if [[ $(findmnt -rn -M "$mount" -o FSTYPE || :) == vfat ]]; then
        efi=$mount
        break
    fi
done
[[ -n $efi ]] || fail "EFI-раздел должен быть смонтирован в /boot или /boot/efi."


# Only the installed machine profile is authoritative on an update.
# Never reuse a profile accidentally included in a downloaded checkout.
if [[ -e "$destination/local" || -L "$destination/local" ]]; then
    rm -rf -- "$destination/local"
fi
if [[ -e "$installed/local" || -L "$installed/local" ]]; then
    [[ -d "$installed/local" && ! -L "$installed/local" &&
       -f "$installed/local/machine.json" &&
       -f "$installed/local/hardware-configuration.nix" ]] ||
        fail "Неполный локальный профиль: $installed/local. Восстанови его из резервной копии."
    [[ -z $(find "$installed/local" ! -type f ! -type d -print -quit) ]] ||
        fail "Локальный профиль должен содержать только обычные файлы и каталоги."
    cp -a -- "$installed/local" "$destination/local"
    exit 0
fi

types=$(lsblk -sn -o TYPE "$rootdev")
if grep -Eq 'crypt|lvm|raid|mpath' <<< "$types"; then
    fail "Сложное хранилище (LUKS/LVM/RAID): сначала настрой локальный профиль вручную."
fi
# A username and stateVersion cannot safely be inferred from disks.
# Read from stdin so the installer also works in a serial console.
ask() {
    local prompt=$1 default=$2 answer
    printf '%s [%s]: ' "$prompt" "$default" >&2
    read -r answer || fail "Первоначальная настройка требует ответов пользователя."
    printf '%s' "${answer:-$default}"
}
username=$(ask "Существующий пользователь NixOS" "${SUDO_USER:-$(id -un)}")
[[ $username =~ ^[a-z_][a-z0-9_-]*$ && $username != root ]] || fail "Недопустимое имя пользователя."
uid=$(id -u "$username") || fail "Пользователь не существует."
[[ $uid =~ ^[0-9]+$ && $uid -ge 1000 && $uid -lt 65534 ]] || fail "Выбери обычного пользователя."
home=$(getent passwd "$username" | cut -d: -f6)
[[ $home =~ ^/[a-zA-Z0-9_./-]+$ && $home != / ]] ||
    fail "Нестандартный домашний каталог: требуется ручная настройка."

hostname=$(ask "Имя компьютера" "$(hostname)")
[[ $hostname =~ ^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$ ]] ||
    fail "Недопустимое имя компьютера."
timezone=$(timedatectl show -p Timezone --value 2>/dev/null || :)
[[ $timezone =~ ^[a-zA-Z0-9_+/-]+$ ]] || timezone=UTC
state=$(ask "system.stateVersion прежней установки (не версия обновления; обязательно проверь)" "")
[[ $state =~ ^[0-9]{2}\.(05|11)$ ]] || fail "Укажи существующую system.stateVersion, например 26.05."

nvidia=off
for dev in /sys/bus/pci/devices/*; do
    [[ -r "$dev/vendor" && -r "$dev/class" ]] || continue
    if [[ $(<"$dev/vendor") == 0x10de && $(<"$dev/class") == 0x03* ]]; then
        nvidia=$(ask "NVIDIA обнаружена: open (Turing+), proprietary (старее, если поддерживается), pinned-open (прежний pin), off" "")
        [[ $nvidia =~ ^(open|proprietary|pinned-open|off)$ ]] || fail "Выбери совместимый драйвер NVIDIA."
        break
    fi
done

# Preserve /mnt/main only when it is actually mounted on this machine, and
# only with the user's confirmation. No pre-filled UUID from the repository.
data=""
if [[ $(findmnt -rn -M /mnt/main -o FSTYPE || :) == ext4 ]]; then
    data=$(findmnt -rn -M /mnt/main -o UUID || :)
fi
data=$(ask "UUID дополнительного ext4-раздела /mnt/main (none = не назначать)" "${data:-none}")
if [[ $data == none ]]; then
    data=""
else
    [[ $data =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]] ||
        fail "Недопустимый UUID."
    dev="/dev/disk/by-uuid/$data"
    [[ -b $dev && $(lsblk -dnro FSTYPE "$dev") == ext4 ]] || fail "UUID должен принадлежать доступному ext4-разделу."
    # Do not remount an existing system volume as data.
    if findmnt -rn -o UUID,TARGET | awk -v uuid="$data" '$1 == uuid && $2 != "/mnt/main" { found=1 } END { exit !found }'; then
        fail "Раздел уже смонтирован в другом месте."
    fi
fi
auto=$(ask "Автоматически монтировать другие обнаруженные разделы? (yes/no)" no)
case "$auto" in yes) auto=true ;; no) auto=false ;; *) fail "Введи yes или no." ;; esac

mkdir -- "$destination/local"
nixos-generate-config --show-hardware-config > "$destination/local/hardware-configuration.nix"
[[ -s "$destination/local/hardware-configuration.nix" ]] || fail "Не удалось получить аппаратную конфигурацию."
printf '{"username":"%s","uid":%s,"home":"%s","hostname":"%s","stateVersion":"%s","timezone":"%s","efiMountPoint":"%s","nvidia":"%s","dataUUID":"%s","autoMount":%s}\n' \
    "$username" "$uid" "$home" "$hostname" "$state" "$timezone" "$efi" "$nvidia" "$data" "$auto" > "$destination/local/machine.json"
printf '%s\n' '{ ... }: {}' > "$destination/local/overrides.nix"
