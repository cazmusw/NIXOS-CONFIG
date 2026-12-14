{ pkgs, ... }:
let
  groups = import ../../settings/package-groups.nix;
in {
  programs.java = {
    enable = true;
    package = pkgs.jdk;
  };
  environment.sessionVariables.JAVA_HOME = "${pkgs.jdk}/lib/openjdk";

  environment.systemPackages = map (name: pkgs.${name})
    (builtins.concatLists (builtins.attrValues groups));
}
