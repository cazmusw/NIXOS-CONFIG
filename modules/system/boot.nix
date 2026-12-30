{ lib, machine, ... }: {
  boot.loader = {
    systemd-boot = { enable = true; configurationLimit = 10; };
    efi = {
      canTouchEfiVariables = true;
      efiSysMountPoint = machine.efiMountPoint;
    };
    timeout = lib.mkDefault 5;
  };
}
