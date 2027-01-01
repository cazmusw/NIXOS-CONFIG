{ inputs, system, versions ? import ../../versions }:
let
  b=builtins; lib=inputs.nixpkgs.lib;
  channels=import ../../versions/channels.nix {inherit inputs system;};
  lookup = set: name: if b.isString name && b.match "[a-zA-Z0-9_+-]+([.][a-zA-Z0-9_+-]+)*" name != null
    then lib.attrByPath (lib.splitString "." name) null set else throw "Invalid package attribute";
  getSet = src: channels.sets.${src} or (throw "Unknown or non-nixpkgs source: ${src}");
  inherit (versions) choices;
  selected=b.mapAttrs (name: src: let set=getSet src; pkg=lookup set ((versions.packages.${name} or {}).attribute or name);
    in if lib.isDerivation pkg && lib.meta.availableOn set.stdenv.hostPlatform pkg && !(pkg.meta.broken or false)
      then pkg else throw "Unavailable selection ${src}.${name}") choices;
  grouped = name: (versions.packages.${name} or {}) ? group;
  summary = set: name: details: let pkg=lookup set name;
      v= if !lib.isDerivation pkg then {available=false;reason="not-a-package";}
         else if !(lib.meta.availableOn set.stdenv.hostPlatform pkg) then {available=false;reason="unsupported-platform";}
         else if pkg.meta.broken or false then {available=false;reason="broken";}
         else {available=true;reason=null;version=pkg.version or null;};
      safe = x: fallback: let e=b.tryEval (b.deepSeq x x); in if e.success then e.value else fallback;
      row=safe v {available=false;reason="evaluation-failed";};
      license = l: if b.isString l then l else l.spdxId or l.shortName or null;
      extra=lib.optionalAttrs (details && row.available) {
        description=safe (pkg.meta.description or null) null;
        license=safe (let ls=pkg.meta.license or []; in if b.isList ls then map license ls else license ls) null;
        homepage=safe (pkg.meta.homepage or null) null;storePath=safe (b.unsafeDiscardStringContext pkg.outPath) null;
        mainProgram=safe (pkg.meta.mainProgram or null) null;pname=safe (pkg.pname or null) null;
      };
    in {version=null;protected=versions.protected name;grouped=grouped name;} // row // extra;
  names = prefix: set: let scope=if prefix == "" then set else lookup set prefix;
    e=b.tryEval (if b.isAttrs scope then b.attrNames scope else []);in if e.success then e.value else [];
in {
  inherit choices selected channels;
  search = {prefix ? "",packages ? null,source ? null,details ? false}:
    if source != null && !b.hasAttr source channels.aliases then throw "Unknown or non-nixpkgs channel: ${source}" else
    if packages == null then if source == null then names prefix channels.sets.stable ++ names prefix channels.sets.unstable else names prefix (getSet source)
    else if !b.isList packages || b.length packages > 24 then throw "At most 24 package attributes per page" else
    b.listToAttrs (map (name: {inherit name;value= if source != null then summary (getSet source) name details else
      let stable=(summary channels.sets.stable name false).version or null; unstable=(summary channels.sets.unstable name false).version or null;
      in {stable=if stable==null then "" else stable;unstable=if unstable==null then "" else unstable;
        preferred=if unstable != null && (stable == null || b.compareVersions unstable stable > 0) then "unstable" else "stable";
        protected=versions.protected name;grouped=grouped name;};}) packages);
}
