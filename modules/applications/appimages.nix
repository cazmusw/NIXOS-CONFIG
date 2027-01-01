{ pkgs, lib, ... }:

let
  mkAppImage = app@{ name, title, version, sha256, category, ... }:
    let
      package = pkgs.appimageTools.wrapType2 {
        pname = name;
        inherit version;

        src = pkgs.fetchurl {
          url = (import ../../versions).download app;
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
      [ package desktop ];

  apps = (import ../../versions).appImages;

in
{
  environment.systemPackages = lib.concatMap mkAppImage apps;
}
