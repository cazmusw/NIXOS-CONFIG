{ lib, pkgs, ... }:
let
  inherit ((import ../../versions)) roles;
  compositor = roles.compositor.name;
  manager = roles.session.name;
in {
  # User files in ~/.config/${compositor} override these system defaults.
  environment.etc."xdg/${compositor}/environment".text = ''
    XKB_DEFAULT_LAYOUT=us,ru
    XKB_DEFAULT_OPTIONS=grp:alt_shift_toggle
  '';

  environment.etc."xdg/${compositor}/autostart".text = ''
    ${pkgs.${manager}}/bin/${manager} finalize
    ${lib.optionalString (roles ? background) ''
      ${pkgs.${manager}}/bin/${manager} app -s b -- ${pkgs.${roles.background.name}}/bin/${roles.background.name} -c '#1e1e2e' &
    ''}
  '';

  environment.etc."xdg/${compositor}/rc.xml".source = ../../settings + "/${compositor}/rc.xml";

  # The session manager owns the compositor unit. Keep it running if a child is killed by OOM.
  systemd.user.services."wayland-wm@${compositor}.desktop" = {
    overrideStrategy = "asDropin";
    enableDefaultPath = false;
    serviceConfig.OOMPolicy = "continue";
  };
}
