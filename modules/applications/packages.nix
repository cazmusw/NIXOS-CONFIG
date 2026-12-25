{ lib, pkgs, mosaicSelected, ... }:
let
  configured = (import ../../versions).packages;
  include = name:
    if mosaicSelected ? ${name} then false
    else if configured ? ${name} then true
    else builtins.trace "Mosaic: skipping ${name} without a source in versions/packages.nix" false;
  groups = import ../../settings/package-groups.nix;
  roots = with pkgs; [ glib gtk4 gtk4-layer-shell wayland ];
  node = pkg: { key = pkg.outPath; inherit pkg; };
  libs = map (entry: entry.pkg) (builtins.genericClosure {
    startSet = map node roots;
    operator = entry:
      let deps = entry.pkg.propagatedBuildInputs or [];
      in map node (builtins.filter
        (pkg: builtins.isAttrs pkg && pkg ? outPath)
        (if builtins.isList deps then deps else []));
  });
in {
  programs.java = {
    enable = true;
    package = pkgs.jdk;
  };
  environment.sessionVariables.JAVA_HOME = "${pkgs.jdk}/lib/openjdk";
  environment.sessionVariables.PKG_CONFIG_PATH = lib.concatStringsSep ":" [
    (lib.makeSearchPathOutput "dev" "lib/pkgconfig" libs)
    (lib.makeSearchPathOutput "dev" "share/pkgconfig" libs)
  ];

  # Replace only the explicitly selected application, not its system-wide dependencies.
  environment.systemPackages = builtins.attrValues mosaicSelected
    ++ map (name: pkgs.${name}) (builtins.filter include
      (builtins.concatLists (builtins.attrValues groups)));
}
