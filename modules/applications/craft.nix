{pkgs, lib, ...}: let
  make = import ./declared-appimages.nix {inherit pkgs lib;};
in {
  environment.systemPackages = lib.concatMap (a: let v=make a; in [v.package v.desktop]) (import ../../versions).craft;
}
