{ lib, pkgs, editor }:

let
  inherit (editor) name title version sha256 category buildNumber mimeTypes;
  desktopSettings = {
    inherit name;
    desktopName = title;
    exec = name;
    icon = name;
    startupWMClass = editor.settings.startupWMClass;
    categories = [ category ];
  };
  desktop = pkgs.makeDesktopItem desktopSettings;
  fileDesktop = pkgs.makeDesktopItem (desktopSettings // {
    inherit mimeTypes;
    exec = "${name} %f";
  });
in
{
  desktopPackage=lib.hiPrio fileDesktop;
  package=(lib.attrByPath (lib.splitString "." editor.attribute) (throw "Unknown archive base package") pkgs).overrideAttrs (old: {
      pname = name;
      inherit version;
      passthru = (old.passthru or { }) // {
        inherit buildNumber;
        product = title;
      };
      src = pkgs.fetchurl {
        url = lib.replaceStrings ["{version}"] [version] editor.urlTemplate;
        inherit sha256;
      };
      postInstall = (old.postInstall or "") + ''
        ln -sfnT "${desktop}/share/applications" "$out/share/applications"
      '';
    });
}
