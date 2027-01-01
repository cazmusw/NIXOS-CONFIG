{ lib, pkgs, ... }:
let apps = import ../../versions; in {
  programs.dconf.enable = true;
  programs.dconf.profiles.user.databases = [
  {
    lockAll = true;

    settings."org/gnome/desktop/wm/preferences" = {
      button-layout = ":minimize,maximize,close";
    };
    settings."org/gnome/desktop/interface" = {
      color-scheme = "prefer-dark";
      gtk-theme = "Adwaita-dark";
    };
  }
  ];
  fonts.packages = map (name: pkgs.${name}) (apps.byRole "font")
    ++ lib.optional (apps.roles ? fontSubset) (pkgs.runCommand "${apps.roles.fontSubset.family}" {} ''
      mkdir -p "$out/share/fonts/truetype"
      cp ${pkgs.${apps.roles.fontSubset.name}}/share/fonts/truetype/${apps.roles.fontSubset.family}*.ttf "$out/share/fonts/truetype/"
    '');
}
