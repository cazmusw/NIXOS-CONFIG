{ flake }:
let
  system = "x86_64-linux";
  inputs = flake.inputs;
  apps = import ../versions;
  host = flake.nixosConfigurations.nixos;
  load = src: import src { inherit system; config.allowUnfree = true; };
  stable = load inputs.nixpkgs;
  unstable = load inputs.nixpkgs-unstable;
  sample = builtins.head (builtins.filter (name:
    let cfg = apps.packages.${name};
    in cfg.source == "stable" && !(cfg ? attribute || cfg ? type || cfg ? expectedVersion)
  ) apps.grouped);
  select = cfg: ((import ../overlays/applications.nix {
    inherit system;
    inputs = inputs // { pinned = inputs.nixpkgs; };
    versions = apps // { packages.test = { source = "stable"; attribute = sample; } // cfg; };
  }) {} stable).test;
  fails = cfg: !(builtins.tryEval (select cfg).drvPath).success;
  installed = pkg: builtins.any (item: item.outPath == pkg.outPath)
    host.config.environment.systemPackages;
  cases = {
    stable = (select {}).drvPath == stable.${sample}.drvPath;
    unstable = (select { source = "unstable"; }).drvPath == unstable.${sample}.drvPath;
    independentPin = (select { source = "pinned"; }).drvPath == stable.${sample}.drvPath;
    matchingVersion = (select { expectedVersion = stable.${sample}.version; }).drvPath == stable.${sample}.drvPath;
    wrongVersion = fails { expectedVersion = "nonexistent"; };
    unknownSource = fails { source = "missing-source"; };
    unknownType = fails { type = "missing-type"; };
    missingPackage = fails { attribute = "missing-package-for-test"; };
    pinnedVersions = builtins.all (name:
      let cfg = apps.packages.${name};
          expected = cfg.expectedVersion or (cfg.release.version or (cfg.version or null));
      in expected == null || host.pkgs.${name}.version == expected
    ) (builtins.attrNames apps.packages);
    localVersions = builtins.all (name:
      flake.packages.${system}.${name}.version == apps.local.${name}.version
    ) (builtins.attrNames apps.local);
    localInstalled = builtins.all installed (builtins.attrValues flake.packages.${system});
    groupCoverage = builtins.all (name: apps.choices ? ${name} || installed host.pkgs.${name}) apps.grouped;
  };
in assert builtins.all (x: x) (builtins.attrValues cases); cases
