{ pkgs, lib, ... }:
let
  data = import ../../versions;
  settings = data.packages.${builtins.head data.roles.compositor}.settings;
in {
  environment.etc."xdg/labwc/environment".text = settings.environment;
  environment.etc."xdg/labwc/rc.xml".text = settings.rcXml;
  environment.etc."xdg/labwc/autostart".text = ''
    ${pkgs.uwsm}/bin/uwsm finalize
    ${pkgs.uwsm}/bin/uwsm app -s b -- ${pkgs.swaybg}/bin/swaybg -c ${lib.escapeShellArg settings.background} &
  '';


  # UWSM owns the compositor unit. Keep it running if a child is killed by OOM.
  systemd.user.services."wayland-wm@labwc.desktop" = {
    overrideStrategy = "asDropin";
    enableDefaultPath = false;
    serviceConfig.OOMPolicy = "continue";
  };
}
