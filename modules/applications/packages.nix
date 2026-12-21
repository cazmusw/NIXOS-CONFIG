{ pkgs, mosaicSelected, ... }:
let
  configured = (import ../../versions).packages;
  include = name:
    if mosaicSelected ? ${name} then false
    else if configured ? ${name} then true
    else builtins.trace "Mosaic: skipping ${name} without a source in versions/packages.nix" false;
  groups = import ../../settings/package-groups.nix;
in {
  programs.java = {
    enable = true;
    package = pkgs.jdk;
  };
  environment.sessionVariables.JAVA_HOME = "${pkgs.jdk}/lib/openjdk";

  # Replace only the explicitly selected application, not its system-wide dependencies.
  environment.systemPackages = builtins.attrValues mosaicSelected
    ++ map (name: pkgs.${name}) (builtins.filter include
      (builtins.concatLists (builtins.attrValues groups)));
}
