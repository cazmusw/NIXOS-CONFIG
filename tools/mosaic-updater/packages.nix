{ inputs, system }:
let
  lib = inputs.nixpkgs.lib;
  load = src: import src { inherit system; config.allowUnfree = true; };
  sets = {
    stable = load inputs.nixpkgs;
    unstable = load inputs.nixpkgs-unstable;
  };
  choices = builtins.fromJSON (builtins.readFile ../../settings/package-sources.json);
  lookup = set: name: lib.attrByPath (lib.splitString "." name) null set;
  version = set: name:
    let
      pkg = lookup set name;
      result = builtins.tryEval (
        if lib.isDerivation pkg && lib.meta.availableOn set.stdenv.hostPlatform pkg
          && !(pkg.meta.broken or false) && builtins.isString (pkg.version or null)
        then pkg.version else ""
      );
    in if result.success then result.value else "";
  # Only force metadata for the matching page, never the entire package set.
  names = prefix: set:
    let
      scope = if prefix == "" then set else lookup set prefix;
      keys = builtins.tryEval (if builtins.isAttrs scope then builtins.attrNames scope else []);
    in if keys.success then keys.value else [];
  groups = builtins.concatLists (builtins.attrValues (import ../../settings/package-groups.nix));
  configured = (import ../../versions).packages;
  managed = name:
    let cfg = configured.${name} or {};
    in (builtins.hasAttr name configured && !(builtins.elem name groups))
      || cfg ? expectedVersion || cfg ? attribute || cfg ? archiveHash || name == "chatgpt";
  selected = builtins.mapAttrs (name: source:
    let pkg = lookup sets.${source} name;
    in if !(managed name) && lib.isDerivation pkg then pkg else throw "Unknown package: ${name}"
  ) choices;
in {
  inherit choices selected;
  search = { prefix ? "", packages ? null }:
    if packages == null then names prefix sets.stable ++ names prefix sets.unstable
    else builtins.listToAttrs (map (name:
      let
        stable = version sets.stable name;
        unstable = version sets.unstable name;
      in {
        inherit name;
        value = {
          inherit stable unstable;
          protected = managed name;
          grouped = builtins.elem name groups;
          preferred = if stable == "" || builtins.compareVersions unstable stable > 0
            then "unstable" else "stable";
        };
      }) packages);
}
