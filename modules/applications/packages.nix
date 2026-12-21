{ pkgs, mosaicSelected, ... }:
let
  groups = import ../../settings/package-groups.nix;
in {
  programs.java = {
    enable = true;
    package = pkgs.jdk;
  };
  environment.sessionVariables.JAVA_HOME = "${pkgs.jdk}/lib/openjdk";

  # Replace only the explicitly selected application, not its system-wide dependencies.
  environment.systemPackages = builtins.attrValues mosaicSelected
    ++ map (name: pkgs.${name}) (builtins.filter (name: !(mosaicSelected ? ${name}))
      (builtins.concatLists (builtins.attrValues groups)));
}
