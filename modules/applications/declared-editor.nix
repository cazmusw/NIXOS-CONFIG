{ lib, pkgs, editor }:

let
  inherit (editor) name title version sha256 category buildNumber mimeTypes;
  desktopSettings = {
    inherit name;
    desktopName = title;
    exec = name;
    icon = name;
    startupWMClass = "jetbrains-idea";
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
  package=pkgs.jetbrains.idea.overrideAttrs (old: {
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
