{ driver }:
{ config, lib, ... }:
let versions = import ../../versions;
in lib.mkIf (driver != "none") {
  services.xserver.videoDrivers = [ "nvidia" ];
  hardware.nvidia = {
    open = driver == "open";
    modesetting.enable = true;
    nvidiaSettings = true;
    powerManagement.enable = true;
    # Driver modules match the selected stock kernel.
    package = config.boot.kernelPackages.nvidiaPackages.mkDriver versions.system.nvidiaDriver;
  };
}
