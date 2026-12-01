{ pkgs, ... }:

let
  inherit ((import ../../versions).idea) name title version sha256 category buildNumber;
  desktop = pkgs.makeDesktopItem {
    inherit name;
    desktopName = title;
    exec = name;
    icon = name;
    startupWMClass = "jetbrains-idea";
    categories = [ category ];
  };
in
{
  environment.systemPackages = [
    (pkgs.jetbrains.idea.overrideAttrs (old: {
      pname = name;
      inherit version;
      passthru = (old.passthru or { }) // {
        inherit buildNumber;
        product = title;
      };
      src = pkgs.fetchurl {
        url = "https://download.jetbrains.com/idea/idea-${version}.tar.gz";
        inherit sha256;
      };
      postInstall = (old.postInstall or "") + ''
        ln -sfnT "${desktop}/share/applications" "$out/share/applications"
      '';
    }))
  ];
}
