{ lib, pkgs, ... }:

let
  inherit ((import ../../versions).idea) name title version sha256 category buildNumber;
  mimeTypes = [
    "text/plain" "text/markdown" "text/x-log" "application/x-shellscript"
    "text/x-python" "text/x-python3" "text/rust" "text/x-java" "text/x-kotlin"
    "text/x-csrc" "text/x-c++src" "text/x-chdr" "text/x-c++hdr"
    "application/json" "application/schema+json" "application/toml" "application/xml" "application/yaml"
  ];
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
  xdg.mime.defaultApplications = lib.genAttrs mimeTypes (_: "${name}.desktop");
  environment.systemPackages = [
    # Keep MIME integration separate so changing it does not rebuild the IDEA package.
    (lib.hiPrio fileDesktop)
    (pkgs.jetbrains.idea.overrideAttrs (old: {
      pname = name;
      inherit version;
      passthru = (old.passthru or { }) // {
        inherit buildNumber;
        product = title;
      };
      src = pkgs.fetchurl {
        url = "https://download.jetbrains.com/idea/ideaIU-${version}.tar.gz";
        inherit sha256;
      };
      postInstall = (old.postInstall or "") + ''
        ln -sfnT "${desktop}/share/applications" "$out/share/applications"
      '';
    }))
  ];
}
