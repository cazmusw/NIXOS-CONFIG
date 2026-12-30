{ config, lib, ... }:
let
  local = ../../local;
  ready = builtins.pathExists (local + "/machine.json") &&
          builtins.pathExists (local + "/hardware-configuration.nix");
  machine = if ready then builtins.fromJSON (builtins.readFile (local + "/machine.json")) else {
    username = "mosaic-preview";
    hostname = "nixos";
    stateVersion = "26.05";
    efiMountPoint = "/boot";
    nvidia = "off";
    dataUUID = "";
    autoMount = false;
  };
  # nixos-generate-config also sees temporary data mounts on a running host.
  # Keep system filesystems, not removable volumes mounted below /mnt or /media.
  hardware = if ready then { config, pkgs, modulesPath, ... }:
    let generated = import (local + "/hardware-configuration.nix") { inherit config lib pkgs modulesPath; };
    in generated // {
      fileSystems = lib.filterAttrs (mount: _: !(
        mount == "/mnt" || lib.hasPrefix "/mnt/" mount ||
        mount == "/media" || lib.hasPrefix "/media/" mount ||
        lib.hasPrefix "/run/" mount
      )) (generated.fileSystems or {});
    }
  else {};
in {
  imports = [
    hardware
    ./storage.nix
    ./users.nix
    ../../modules/system
    ../../modules/hardware
    ../../modules/desktop
    ../../modules/applications
  ] ++ lib.optional (ready && builtins.pathExists (local + "/overrides.nix"))
    (local + "/overrides.nix");
  _module.args.machine = machine;
  assertions = [
    { assertion = ready; message = "Run install.sh to prepare local machine settings before building Mosaic."; }
    { assertion = !ready || (builtins.hasAttr "/" config.fileSystems && builtins.hasAttr machine.efiMountPoint config.fileSystems);
      message = "Local hardware configuration must define the root filesystem and mounted EFI partition."; }
    { assertion = builtins.elem machine.efiMountPoint [ "/boot" "/boot/efi" ];
      message = "Mosaic automatic installation supports UEFI only."; }
    { assertion = builtins.elem machine.nvidia [ "off" "open" "proprietary" "pinned-open" ];
      message = "Invalid local NVIDIA driver selection."; }
  ];
  networking.hostName = machine.hostname;
  system.stateVersion = machine.stateVersion;
}
