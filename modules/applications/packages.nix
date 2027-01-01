{ lib, pkgs, mosaicDeclared, mosaicSelected, ... }:
let
  data = import ../../versions;
  groups = data.groups;
  java = data.programs.java or null;
  include = name: !(mosaicSelected ? ${name});
  roots = map (name: lib.attrByPath (lib.splitString "." name)
    (throw "Unknown development library: ${name}") pkgs) data.libraries;
  tool = name: let cfg=data.packages.${name}; in
    if cfg ? priority then lib.setPrio cfg.priority mosaicDeclared.${name} else mosaicDeclared.${name};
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
  programs.java = lib.mkIf (java != null) {
    enable = true;
    package = mosaicDeclared.${java};
  };
  environment.sessionVariables = lib.optionalAttrs (java != null) {
    JAVA_HOME = "${mosaicDeclared.${java}}/lib/openjdk";
  } // {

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
    ++ map tool (builtins.filter include
      (builtins.concatLists (builtins.attrValues groups)));
}
