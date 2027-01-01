{ ... }: {
  imports = map (m: ../.. + ("/" + m.path)) (builtins.filter (m: m.enabled) (import ../../versions).desktopModules);
  services.gvfs.enable = true;
  services.tumbler.enable = true;
  environment.sessionVariables.NIXOS_OZONE_WL = "1";
}
