{ lib, pkgs, ... }:

let
  apps = import ../../versions;
  inherit (apps.editor) name title version sha256 category buildNumber mimeTypes windowClass attribute;
  base = lib.getAttrFromPath (lib.splitString "." attribute) pkgs;
  desktopSettings = {
    inherit name;
    desktopName = title;
    exec = name;
    icon = name;
    startupWMClass = windowClass;
    categories = [ category ];
  };
  desktop = pkgs.makeDesktopItem desktopSettings;
  fileDesktop = pkgs.makeDesktopItem (desktopSettings // {
    inherit mimeTypes;
    exec = "${name} %f";
  });
in
{
  xdg.mime.defaultApplications = lib.genAttrs mimeTypes (_: "${name}.desktop");
  environment.systemPackages = [
    # Keep MIME integration separate so changing it does not rebuild the editor.
    (lib.hiPrio fileDesktop)
    (base.overrideAttrs (old: {
      pname = name;
      inherit version;
      passthru = (old.passthru or { }) // {
        inherit buildNumber;
        product = title;
      };
      src = pkgs.fetchurl {
        url = apps.download apps.editor;
        inherit sha256;
      };
      postInstall = (old.postInstall or "") + ''
        ln -sfnT "${desktop}/share/applications" "$out/share/applications"
      '';
    }))
  ];
}
