{ loader, esp, disk }:
{ lib, ... }: {
  boot.loader = {
    timeout = lib.mkDefault 5;
    systemd-boot = {
      enable = loader == "systemd-boot";
      configurationLimit = 10;
    };
    grub = lib.mkIf (loader != "systemd-boot") {
      enable = true;
      efiSupport = loader == "grub-efi";
      device = if loader == "grub-efi" then "nodev" else disk;
      configurationLimit = 10;
    };
    efi = lib.mkIf (esp != "") {
      efiSysMountPoint = esp;
      canTouchEfiVariables = true;
    };
  };
}
