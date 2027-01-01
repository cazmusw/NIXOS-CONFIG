{ ... }: {
  imports = [
    ./hardware-configuration.nix
    ../../modules/system
    ../../modules/hardware
    ../../modules/desktop
    ../../modules/applications
  ];
  system.stateVersion = "26.05";
}
