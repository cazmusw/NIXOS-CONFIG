{ system, versions, bySource, systemConfig, localPackages, declared, shellPackage, shellRevision }:
let
  b=builtins; inherit (systemConfig) pkgs;
  # Count only actual direct system profile outputs. pname, titles and desktop
  # IDs cannot establish membership; transient dependencies may still exist.
  # This is attribution data, not a reference keeping uninstalled libraries alive.
  id = p: b.unsafeDiscardStringContext p.outPath;
  paths=b.listToAttrs (map (p: {name=id p;value=true;}) systemConfig.config.environment.systemPackages);
  membership = p: b.hasAttr (id p) paths;
  # These NixOS roles generally do not put their providers in systemPackages.
  # Bind only actual evaluated outputs; a requires edge is not proof of installation.
  cfg = systemConfig.config;
  moduleOutputs = {
    "fonts.packages" = map id cfg.fonts.packages;
    "services.printing.drivers" = if cfg.services.printing.enable then map id cfg.services.printing.drivers else [];
    "programs.java.package" = if cfg.programs.java.enable then [ (id cfg.programs.java.package) ] else [];
    "programs.firefox.package" = if cfg.programs.firefox.enable then [ (id cfg.programs.firefox.package) ] else [];
    "programs.steam.package" = if cfg.programs.steam.enable then [ (id cfg.programs.steam.package) ] else [];
    "programs.labwc.package" = if cfg.programs.labwc.enable then [ (id cfg.programs.labwc.package) ] else [];
  };
  bindings = p: b.filter (k: b.elem (id p) moduleOutputs.${k}) (b.attrNames moduleOutputs);
  keys=b.attrNames (versions.packages // versions.choices);
  row = key: let
    c=versions.packages.${key} or {}; choice = versions.choices ? ${key};
    p=bySource.selected.${key} or declared.${key};
  in if !(pkgs.lib.isDerivation p && pkgs.lib.meta.availableOn pkgs.stdenv.hostPlatform p && !(p.meta.broken or false))
    then throw "Unavailable or incompatible package: ${key}" else {name=key;value={
    section=if versions.packages ? ${key} then "packages" else "choices";inherit key;
    source=if choice then versions.choices.${key} else c.source or "stable";
    type=c.type or "nixpkgs";attribute=c.attribute or key;group=c.group or null;role=c.role or null;
    desiredVersion=p.version or null;storePath=id p;direct=choice || c ? group;inSystemProfile=membership p;
    moduleBindings=bindings p; inActiveComposition=membership p || bindings p != [];
    selectedByChoice=choice; program=c.program or null; mimeTypes=c.mimeTypes or []; desktopId=c.desktopId or null;
    modules=map (m: m.path) (b.filter (m: b.elem key m.requires) (versions.modules ++ versions.desktopModules));
  };};
  other = section: key: source: type: attribute: p: {
    inherit section key source type attribute;
    desiredVersion = p.version or null; storePath = id p; inSystemProfile = membership p;
    direct = true; group = null; role = null; selectedByChoice = false;
  };
  mkImage=import ../modules/applications/declared-appimages.nix {inherit pkgs;inherit (pkgs) lib;};
  editorPackage=import ../modules/applications/declared-editor.nix {inherit pkgs;inherit (pkgs) lib; editor=versions.editor;};
in {
  formatVersion=1;inherit system;
  channels=bySource.channels.info;
  inherit (versions) modules desktopModules roles programs;
  packages=b.listToAttrs (map row keys);
  local=b.mapAttrs (key: p: other "local" key "local" "local" key p) localPackages;
  appImages=b.listToAttrs (map (a: {name=a.name;value=other "appImages" a.name "upstream" "appimage" a.name (mkImage a).package;}) versions.appImages);
  editor=if versions.editor==null then null else other "editor" versions.editor.name "upstream" "archive" versions.editor.name editorPackage.package;
  shell=(other "shell" "mosaic-shell-tools" "vibeshell" "shell" versions.shell.package shellPackage) // {revision=shellRevision;};
}
