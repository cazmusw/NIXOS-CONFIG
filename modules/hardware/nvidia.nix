{ config, lib, machine, ... }:
let versions = import ../../versions;
in lib.mkIf (machine.nvidia != "off") {
  services.xserver.videoDrivers = [ "nvidia" ];
  hardware.nvidia = {
    open = machine.nvidia != "proprietary";
    modesetting.enable = true;
    nvidiaSettings = true;
    powerManagement.enable = true;
    package = if machine.nvidia == "pinned-open"
      then config.boot.kernelPackages.nvidiaPackages.mkDriver versions.system.nvidiaDriver
      else config.boot.kernelPackages.nvidiaPackages.stable;
  };
}
