{ pkgs, vibeshell, mosaicDeclared, ... }:
let settings = (import ../../versions).packages.xdg-desktop-portal-wlr.settings;
in {
  xdg.portal = {
    enable = true;
    extraPortals = [ mosaicDeclared.xdg-desktop-portal-gtk ];
    config.labwc = settings.portals;
  };

  xdg.portal.wlr = {
    enable = true;
    settings.screencast = settings.screencast // {
      chooser_cmd = "exec ${vibeshell}/bin/mosaic-share-picker --portal";
    };
  };

  # A portal started before Labwc can retain an empty source mask even
  # after wlr is ready. Recheck once on backend startup, never on a timer.
  systemd.user.services.mosaic-screencast-check = {
    description = "Refresh stale Wayland screencast capabilities";
    wantedBy = [ "xdg-desktop-portal-wlr.service" ];
    after = [ "xdg-desktop-portal-wlr.service" "xdg-desktop-portal.service" ];
    partOf = [ "graphical-session.target" ];
    serviceConfig.Type = "oneshot";
    path = [ pkgs.systemd ];
    script = ''
      systemctl --user is-active --quiet xdg-desktop-portal.service || exit 0
      sources() {
        busctl --user --auto-start=no --timeout=3s get-property "$1" \
          /org/freedesktop/portal/desktop "$2" AvailableSourceTypes
      }
      backend=$(sources org.freedesktop.impl.portal.desktop.wlr org.freedesktop.impl.portal.ScreenCast)
      case "$backend" in
        "u 0") exit 0 ;;
        "u "[1-9]*) ;;
        *) exit 1 ;;
      esac
      frontend=$(sources org.freedesktop.portal.Desktop org.freedesktop.portal.ScreenCast)
      if [ "$frontend" = "u 0" ]; then
        systemctl --user --no-block try-restart xdg-desktop-portal.service
      fi
    '';
  };
}
