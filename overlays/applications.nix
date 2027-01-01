{ inputs, system, versions ? import ../versions }:
final: prev:
let
  lib=inputs.nixpkgs.lib;
  channels=import ../versions/channels.nix {inherit inputs system;};
  sets=channels.sets // {stable=prev;};
  handlers=import ./package-handlers.nix {inherit lib prev inputs sets system;};
  # Older callers may inject just a Labwc release plus a plain package entry.
  # Resolve the original compositor's binding from data, not its package key.
  baseline=builtins.fromJSON (builtins.readFile ../versions/legacy-package-baseline.json);
  comp=lib.findFirst (k: (baseline.packages.${k}.role or null) == "compositor") null (builtins.attrNames baseline.packages);
  resolve = key: cfg: let
    c = (if key == comp && !(cfg ? type) && (versions.labwc.version or null) != null then
      baseline.packages.${key} // cfg // {release=versions.labwc;} else cfg) // { inherit key; input=channels.aliases.${cfg.source} or (throw "Unknown source: ${cfg.source}");};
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
