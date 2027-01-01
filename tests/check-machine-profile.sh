#!/usr/bin/env bash
# Requires Nix and access to locked flake inputs. No build, switch or mounting.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp -a -- "$root/." "$tmp/"
rm -rf -- "$tmp/.git" "$tmp/local"
cd "$tmp"
eval_config() { nix --extra-experimental-features 'nix-command flakes' eval --no-update-lock-file "path:.#nixosConfigurations.nixos.config.$1" "${@:2}"; }
# The public checkout must not be bootable until it is personalized.
if eval_config system.build.toplevel.drvPath --raw >/dev/null 2>&1; then
    echo "Missing local profile was accepted" >&2
    exit 1
fi
mkdir local
cat > local/hardware-configuration.nix <<'NIX'
{ ... }: {
  fileSystems."/" = { device = "/dev/disk/by-uuid/fixture-root"; fsType = "ext4"; };
  fileSystems."/boot" = { device = "/dev/disk/by-uuid/fixture-esp"; fsType = "vfat"; };
  fileSystems."/mnt/usb" = { device = "/dev/disk/by-uuid/fixture-usb"; fsType = "ext4"; };
  swapDevices = [{ device = "/dev/disk/by-uuid/fixture-swap"; }];
}
NIX
cat > local/machine.json <<'JSON'
{"username":"fixture","hostname":"fixture-host","stateVersion":"26.05","efiMountPoint":"/boot","nvidia":"off","dataUUID":"11111111-2222-3333-4444-555555555555","autoMount":false}
JSON
[[ $(eval_config networking.hostName --raw) == fixture-host ]]
[[ $(eval_config 'fileSystems."/".device' --raw) == /dev/disk/by-uuid/fixture-root ]]
[[ $(eval_config 'fileSystems."/boot".device' --raw) == /dev/disk/by-uuid/fixture-esp ]]
eval_config fileSystems --json | python3 -c 'import json,sys; f=json.load(sys.stdin); assert "/mnt/usb" not in f; assert {"nofail","x-systemd.automount","x-systemd.device-timeout=5s"} <= set(f["/mnt/main"]["options"])'
eval_config users.users --apply builtins.attrNames --json | python3 -c 'import json,sys; u=json.load(sys.stdin); assert "fixture" in u and "catalyst" not in u'
eval_config services.xserver.videoDrivers --json | python3 -c 'import json,sys; assert "nvidia" not in json.load(sys.stdin)'
eval_config swapDevices --apply 'map (s: { inherit (s) device; })' --json | python3 -c 'import json,sys; assert any(x["device"] == "/dev/disk/by-uuid/fixture-swap" for x in json.load(sys.stdin))'
eval_config system.build.toplevel.drvPath --raw >/dev/null
echo "Machine profile evaluated successfully"
