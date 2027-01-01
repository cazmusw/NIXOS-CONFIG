{ inputs, system }:
let
  lib = inputs.nixpkgs.lib;
  # Only package-set inputs are channels. In particular a desktop flake is not
  # something the manifest may import as nixpkgs.
  extras = lib.filterAttrs (_: v: v ? legacyPackages && v ? lib && v.lib ? nixosSystem)
    (removeAttrs inputs ["self" "nixpkgs" "nixpkgs-unstable" "vibeshell"]);
  aliases = {stable="nixpkgs"; unstable="nixpkgs-unstable";} // builtins.mapAttrs (name: _: name) extras;
  get = source: inputs.${aliases.${source} or (throw "Unknown or non-nixpkgs source: ${source}")};
in {
  inherit aliases get;
  info = builtins.mapAttrs (source: input: { inherit input; revision=(get source).rev or null; }) aliases;
  sets = builtins.mapAttrs (source: _: import (get source) { inherit system; config.allowUnfree=true;}) aliases;
}
