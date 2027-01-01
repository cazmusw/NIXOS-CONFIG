{ flake }:
let
  lib = flake.inputs.nixpkgs.lib;
  base = builtins.fromJSON (builtins.readFile ../versions/legacy-package-baseline.json);
  read = import ../versions/read-manifest.nix;
  fails = x: !(builtins.tryEval (builtins.deepSeq x true)).success;
  clear = read (base // { packages = removeAttrs base.packages ["firefox"]; });
  grouped = read (base // { packages = base.packages // { reader = {source="stable";attribute="nano";group="terminal";}; }; });
  independent = import ../overlays/applications.nix { inputs=flake.inputs;system=flake.mosaicApplications.system;
    versions = grouped // { packages = { renamed = base.packages.gdlauncher-carbon; }; };
  };
  allTyped = lib.filterAttrs (_: c: c ? type) base.packages;
  overlayFor = packages: (import ../overlays/applications.nix { inputs=flake.inputs;system=flake.mosaicApplications.system;
    versions=grouped // {inherit packages;};
  }) {} p;
  originals = overlayFor allTyped;
  aliases = overlayFor (lib.mapAttrs' (k: c: lib.nameValuePair ("test-" + k) c) allTyped);
  p = import flake.inputs.nixpkgs {system=flake.mosaicApplications.system;config.allowUnfree=true;};
  search = flake.mosaicPackageSearch;
  detail = (search {source="stable"; packages=["nano"]; details=true;}).nano;
  cases = {
    oldFlat = (read {nano="unstable";}).choices.nano == "unstable";
    oldNested = let v=read {choices.nano="unstable";}; in v.choices.nano=="unstable" && v.packages == (read base).packages;
    groupUnicode = let v=read (base // {packages=base.packages // { reader.source="stable";reader.group="Мои утилиты";};});
      in builtins.elem "reader" v.groups."Мои утилиты";
    specialChoice = fails (read (base // {choices.nano="nixpkgs-chatgpt";})).choices;
    oldEmpty = (read {}).packages == (read base).packages;
    remove = !(clear.packages ? firefox) && lib.any (m: m.path == "modules/applications/firefox.nix" && !m.enabled) clear.modules;
    addGroup = builtins.elem "reader" grouped.groups.terminal;
    renamed = (independent {} p).renamed.drvPath == flake.nixosConfigurations.nixos.pkgs.gdlauncher-carbon.drvPath;
    allSpecialAliases = builtins.all (k: aliases.${"test-" + k}.drvPath==originals.${k}.drvPath) (builtins.attrNames allTyped);
    requiredRole = fails (read (base // {packages=removeAttrs base.packages ["labwc"]; })).roles;
    collision = fails (read (base // {packages=base.packages // {second=base.packages.labwc;};})).roles;
    multiRole = builtins.length grouped.roles.fonts == 4;
    pinnedChoice = fails (read (base // {choices.gdlauncher-carbon="unstable";})).choices;
    types = builtins.sort builtins.lessThan (builtins.fromJSON (builtins.readFile ../versions/package-types.json)) ==
      builtins.attrNames (import ../overlays/package-handlers.nix {lib=lib;prev=p;inputs=flake.inputs;sets={};system="x86_64-linux";});
    modulePath = fails (read (base // { modules = [{path="../example.nix";}]; })).modules;
    searchAvailable = detail.available && detail.version == p.nano.version && detail.storePath == p.nano.outPath;
    pageBound = fails (search {packages=builtins.genList (_:"nano") 25;});
    serializableDetails = let raw=builtins.fromJSON (builtins.toJSON detail); in builtins.isAttrs raw && raw.storePath==p.nano.outPath;
    invalidSource = fails (search {source="vibeshell";packages=["nano"];});
    unknown = !(search {source="stable"; packages=["nonexistent-mosaic-example"];}).nonexistent-mosaic-example.available;
  };
in assert builtins.all (x: x) (builtins.attrValues cases); cases
