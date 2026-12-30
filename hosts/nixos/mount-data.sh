set -eu
name=$1
user=$2
expected_uuid=$3
[[ $name =~ ^(sd[a-z]+[0-9]*|vd[a-z]+[0-9]*|nvme[0-9]+n[0-9]+(p[0-9]+)?|mmcblk[0-9]+(p[0-9]+)?|sr[0-9]+)$ ]] || exit 0
device=/dev/$name
target=/mnt/$name

# A disk label is untrusted. Only use the kernel name below a protected root.
[[ $(stat -c '%u:%a' /mnt) == 0:755 && ! -L $target ]] || exit 1
if findmnt -rn -S "$device" || findmnt -rsne -S "$device" || findmnt -rn -M "$target"; then
    exit 0
fi
if [[ -e $target ]]; then
    [[ -d $target && $(stat -c '%u:%a' "$target") == 0:755 ]] || exit 1
    [[ -z $(ls -A "$target") ]] || exit 1
fi

prop() { udevadm info --query=property --property="$1" --value "$device"; }
[[ -z $expected_uuid || $(prop ID_FS_UUID) != "$expected_uuid" ]] || exit 0
[[ $(prop ID_FS_USAGE) == filesystem && $(prop UDISKS_IGNORE) != 1 ]] || exit 0
case $(prop ID_PART_ENTRY_TYPE) in
    # EFI, Microsoft reserved, Windows recovery, BIOS boot and MBR equivalents.
    c12a7328-f81f-11d2-ba4b-00a0c93ec93b|e3c9e316-0b5c-4db8-817d-f92df00215ae|de94bba4-06d1-4d40-a16a-bfd50179d6ac|21686148-6449-6e6f-744e-656564454649|0xef|0x27) exit 0 ;;
esac
fs=$(prop ID_FS_TYPE)
opts=nosuid,nodev,nofail
case "$fs" in
    vfat|exfat|ntfs)
        if [[ $fs == ntfs ]]; then fs=ntfs3; fi
        opts+=",uid=$(id -u "$user"),gid=$(id -g "$user"),umask=0022" ;;
    ext2|ext3|ext4|btrfs|xfs|f2fs) ;;
    iso9660|udf) opts+=,ro ;;
    *) exit 0 ;;
esac
exec systemd-mount --no-ask-password --collect --bind-device --automount=no \
    --no-block --property=JobTimeoutSec=15s --fsck=no --type="$fs" --options="$opts" "$device" "$target"
