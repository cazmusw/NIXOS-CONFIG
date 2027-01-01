{ pkgs, lib, mosaicDeclared, ... }:
let data = import ../../versions; in {
  programs.labwc.enable = true;
  # This is the Labwc session, not a generic Sway/Hyprland session.
  programs.labwc.package = let
    key = builtins.head data.roles.compositor;
  in if (data.packages.${key}.attribute or key) == "labwc" then mosaicDeclared.${key}
     else throw "Selected compositor is incompatible with the installed Labwc session: ${key}";
  programs.uwsm = {
    enable = true;
    waylandCompositors.labwc = {
      prettyName = "Labwc";
      binPath = "/run/current-system/sw/bin/labwc";
    };
  };
  services.greetd = {
    enable = true;
    settings.default_session = {
      command = "${mosaicDeclared.tuigreet}/bin/tuigreet ${lib.optionalString data.packages.tuigreet.settings.showTime "--time"} --cmd '${pkgs.uwsm}/bin/uwsm start -- labwc.desktop'";
      user = "greeter";
    };
  };
}
