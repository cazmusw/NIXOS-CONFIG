{ ... }: {
  imports = map (file: ./. + "/${file}") (import ../../versions).desktopModules;
  services.gvfs.enable = true;
  services.tumbler.enable = true;
  environment.sessionVariables.NIXOS_OZONE_WL = "1";
}
