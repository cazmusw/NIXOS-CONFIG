{ pkgs, vibeshell, ... }: {
  xdg.portal = {
    enable = true;

    extraPortals = [ pkgs.xdg-desktop-portal-gtk ];
    config.labwc = {
      default = [ "gtk" ];
      "org.freedesktop.impl.portal.ScreenCast" = [ "wlr" ];
      "org.freedesktop.impl.portal.Screenshot" = [ "wlr" ];
      "org.freedesktop.impl.portal.FileChooser" = [ "gtk" ];
    };
  };

  xdg.portal.wlr = {
    enable = true;

    settings.screencast = {
      max_fps = 60;
      chooser_type = "dmenu";
      chooser_cmd = "exec ${vibeshell}/bin/mosaic-share-picker --portal";
    };
  };
}
