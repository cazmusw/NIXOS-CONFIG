{ lib, pkgs, mosaicSelected, ... }:
let
  apps = import ../../versions;
  roots = map (name: pkgs.${name}) apps.libraries;
  inherit (apps) roles;
  tool = name:
    let cfg = apps.packages.${name};
    in if cfg ? priority then lib.setPrio cfg.priority pkgs.${name} else pkgs.${name};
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
  programs = lib.optionalAttrs (roles ? vm) {
    ${roles.vm.option} = {
      enable = true;
      package = pkgs.${roles.vm.name};
    };
  };
  environment.sessionVariables = {
    JAVA_HOME = lib.mkIf (roles ? vm) "${pkgs.${roles.vm.name}}/${roles.vm.home}";

    PKG_CONFIG_PATH = lib.concatStringsSep ":" [
      (lib.makeSearchPathOutput "dev" "lib/pkgconfig" libs)
      (lib.makeSearchPathOutput "dev" "share/pkgconfig" libs)
    ];

    LIBCLANG_PATH = "${pkgs.llvmPackages.libclang.lib}/lib";
    CMAKE_PREFIX_PATH = lib.concatStringsSep ":" (lib.unique (map (p: (lib.getDev p).outPath) libs));
    LIBRARY_PATH = lib.makeLibraryPath libs;
    CPATH = lib.makeSearchPathOutput "dev" "include" libs;
  };

  # Replace only the explicitly selected application, not its system-wide dependencies.
  environment.systemPackages = builtins.attrValues mosaicSelected
    ++ map tool (builtins.filter (name: !(mosaicSelected ? ${name})) apps.grouped);
}
