{ flake }:
let
  lib = flake.inputs.nixpkgs.lib;
  base = builtins.fromJSON (builtins.readFile ../settings/package-sources.json);
  read = import ../versions/read-manifest.nix;
  fails = x: !(builtins.tryEval (builtins.deepSeq x true)).success;
  clear = read (base // { applications = removeAttrs base.applications ["firefox"]; });
  grouped = read (base // { applications = base.applications // { reader = {type="package";source="stable";attribute="nano";group="terminal";}; }; });
  independent = import ../overlays/applications.nix { inputs=flake.inputs;system=flake.mosaicApplications.system;
    versions = grouped // { packages = { renamed = grouped.packages.gdlauncher-carbon; }; };
  };
  allTyped = lib.filterAttrs (_: c: c.type != "nixpkgs") grouped.packages;
  overlayFor = packages: (import ../overlays/applications.nix { inputs=flake.inputs;system=flake.mosaicApplications.system;
    versions=grouped // {inherit packages;};
  }) {} p;
  originals = overlayFor allTyped;
  aliases = overlayFor (lib.mapAttrs' (k: c: lib.nameValuePair ("test-" + k) c) allTyped);
  p = import flake.inputs.nixpkgs {system=flake.mosaicApplications.system;config.allowUnfree=true;};
  search = flake.mosaicPackageSearch;
  detail = (search {source="stable"; packages=["nano"]; details=true;}).nano;
  cases = {
    localBuilderAliases = let
      build = import ../modules/applications/builders.nix { pkgs = p; };
      renamed = read (base // { applications = lib.mapAttrs'
        (key: item: lib.nameValuePair (if item.type == "local" then "copy-" + key else key) item)
        base.applications; });
    in builtins.all (key: (build renamed.local.${"copy-" + key}).drvPath ==
      flake.packages.${flake.mosaicApplications.system}.${key}.drvPath) (builtins.attrNames grouped.local);
    noRecipePath = fails (read (base // { applications.bad = {
      type="local"; recipe="./untrusted.nix";
    }; })).local;
    oldFlat = fails (read {nano="unstable";});
    oldNested = fails (read {formatVersion=1;packages={};});
    missingType = fails (read {formatVersion=2; applications.demo.source="stable";});
    groupUnicode = let v=read (base // {applications=base.applications // { reader.type="package";reader.source="stable";reader.group="Мои утилиты";};});
      in builtins.elem "reader" v.groups."Мои утилиты";
    specialChoice = fails (read (base // {applications.nano={type="selection";source="nixpkgs-chatgpt";};})).choices;
    oldEmpty = fails (read {});
    remove = !(clear.packages ? firefox) && !(clear.programs ? firefox);
    addGroup = builtins.elem "reader" grouped.groups.terminal;
    renamed = (independent {} p).renamed.drvPath == flake.nixosConfigurations.nixos.pkgs.gdlauncher-carbon.drvPath;
    allSpecialAliases = builtins.all (k: aliases.${"test-" + k}.drvPath==originals.${k}.drvPath) (builtins.attrNames allTyped);
    requiredRole = fails (read (base // {applications=removeAttrs base.applications ["labwc"]; })).roles;
    collision = fails (read (base // {applications=base.applications // {second=base.applications.labwc;};})).roles;
    multiRole = builtins.length grouped.roles.fonts == 4;
    pinnedChoice = fails (read (base // {applications.gdlauncher-carbon=base.applications.gdlauncher-carbon // {channelOverride="unstable";};})).choices;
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
