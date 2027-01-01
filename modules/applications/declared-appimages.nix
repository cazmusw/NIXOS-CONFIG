{pkgs, lib}:
let
  makeImage = app@{ name, title, version, sha256, category, ... }:
    let
      package = pkgs.appimageTools.wrapType2 {
        pname = name;
        inherit version;

        src = pkgs.fetchurl {
          url = lib.replaceStrings ["{name}" "{version}"] [name version] app.urlTemplate;
          inherit sha256;
        };
      };

      desktop = pkgs.makeDesktopItem {
        inherit name;
        desktopName = title;
        exec = name;
        terminal = false;
        categories = [ category ];
      };
    in
      { inherit package desktop; };

in makeImage
