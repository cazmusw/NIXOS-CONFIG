{ inputs, system, versions ? import ../versions }:
final: prev:
let
  lib=inputs.nixpkgs.lib;
  channels=import ../versions/channels.nix {inherit inputs system;};
  sets=channels.sets // {stable=prev;};
  handlers=import ./package-handlers.nix {inherit lib prev inputs sets system;};
  resolve = key: cfg: let
    c = cfg // { inherit key; input=channels.aliases.${cfg.source} or (throw "Unknown source: ${cfg.source}");};
    set=sets.${c.source} or (throw "Unknown source: ${c.source}");
    path=lib.splitString "." (c.attribute or key);
    pkg=lib.attrByPath path (throw "Package ${key} absent from ${c.source}") set;
    action=handlers.${c.type or "nixpkgs"} or (throw "Unknown recipe type: ${c.type}");
    chosen=action c pkg; expected=c.expectedVersion or null;
  # nixpkgs evaluates this overlay in bootstrap scopes with Python package
  # proxies as well. Validate the final host derivation in provenance.nix.
  in if expected != null && (chosen.version or null) != expected
     then throw "Version mismatch for ${key}: expected ${expected}, got ${chosen.version or "unknown"}" else chosen;
in builtins.mapAttrs resolve versions.packages
