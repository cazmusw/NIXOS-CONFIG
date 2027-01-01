{
  description = "Modular NixOS configuration for catalyst";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    nixpkgs-chatgpt.url = "github:NixOS/nixpkgs/nixos-26.11";
    vibeshell.url = "github:cazmusw/VibeShell?ref=dot/vibeshell-architecture-20261221-115422-7911156828";
    # Add an independent nixpkgs input pinned to a commit here to pin one app.
  };

  outputs = inputs@{ nixpkgs, ... }:
    let
      system = "x86_64-linux";
      updater = pkgs: pkgs.callPackage ./tools/mosaic-updater/package.nix {};

      versions = import ./versions;
      packagesBySource = import ./tools/mosaic-updater/packages.nix { inherit inputs system; };
      channels = packagesBySource.channels.aliases;
      mkLocal = pkgs: builtins.mapAttrs (_: item: pkgs.callPackage (./. + ("/" + item.recipe)) {}) versions.local;
      sys = inputs.self.nixosConfigurations.nixos;
      old = (builtins.fromJSON (builtins.readFile ./versions/legacy-package-baseline.json)).packages;
      # Only previously integrated bindings have any reason to alter the system
      # overlay. New user-facing aliases are resolved outside the package set.
      hostPackages = nixpkgs.lib.filterAttrs (k: _: builtins.hasAttr k old) versions.packages;
      choiceOnly = k: c: old ? ${k} && (c.type or "nixpkgs") == "nixpkgs" &&
        (old.${k}.type or "nixpkgs") == "nixpkgs" && ((c.source or "stable") != old.${k}.source ||
          (c.attribute or k) != (old.${k}.attribute or k));
      hostBindings = builtins.mapAttrs (k: c: if choiceOnly k c then old.${k} else c) hostPackages;
      hostOverlay = import ./overlays/applications.nix {inherit inputs system; versions=versions // {packages=hostBindings;};};
      mkDeclared = pkgs: let
        external = nixpkgs.lib.filterAttrs (k: c: !(old ? ${k}) || choiceOnly k c) versions.packages;
        extra = (import ./overlays/applications.nix {inherit inputs system; versions=versions // {packages=external;};}) {} pkgs;
      in builtins.mapAttrs (k: _: extra.${k} or pkgs.${k}) versions.packages;

      vShell = let
        s = versions.shell;
        locked = (builtins.fromJSON (builtins.readFile ./flake.lock)).nodes.vibeshell;
        same = s.repo == "${locked.locked.owner}/${locked.locked.repo}" && s.ref == locked.original.ref &&
          s.rev == locked.locked.rev && s.narHash == locked.locked.narHash;
      in if same && builtins.elem s.package ["desktop-fast" "desktop"] then inputs.vibeshell.packages.${system}.${s.package}
         else throw "Manifest shell differs from the locked VibeShell input or names an unsupported package";
    in {
      packages.${system} = let pkgs = import nixpkgs { inherit system; config.allowUnfree = true; }; in {
        mosaic-updater = updater pkgs;
      } // (mkLocal pkgs);
      checks.${system}.mosaic-updater-vm = let pkgs = import nixpkgs { inherit system; }; in
        pkgs.callPackage ./tests/mosaic-updater-vm.nix { mosaicUpdater = updater pkgs; };
      mosaicApplications = import ./versions/provenance.nix {
        inherit system versions; bySource=packagesBySource; systemConfig=sys; localPackages=builtins.mapAttrs (k: _: inputs.self.packages.${system}.${k}) versions.local; declared=mkDeclared sys.pkgs; shellPackage=vShell;
      };
      mosaicPackageSearch = packagesBySource.search;
      nixosConfigurations.nixos = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs.mosaicSelected = packagesBySource.selected;
        specialArgs.vibeshell = vShell;
        modules = [
          ./hosts/nixos
          ({ pkgs, ... }: {
            nixpkgs.overlays = [ hostOverlay ];
            _module.args.mosaicDeclared = mkDeclared pkgs;
            environment.systemPackages = [
              (updater pkgs)
            ] ++ map (k: inputs.self.packages.${system}.${k}) (builtins.sort
              (a: z: (versions.local.${a}.order or 0) < (versions.local.${z}.order or 0)) (builtins.attrNames versions.local))
              ++ [ pkgs.python313Packages.huggingface-hub ];
            environment.etc."mosaic-updater/provenance.json".text =
              builtins.toJSON inputs.self.mosaicApplications;
            environment.etc."mosaic-updater/catalog.json".text =
              builtins.toJSON inputs.self.mosaicUpdaterCatalog;
          })
        ];
      };
      mosaicUpdaterCatalog =
        let
          systemConfig = inputs.self.nixosConfigurations.nixos;
          inherit (systemConfig) pkgs;
          installed = builtins.filter (item: item ? pname && item ? version)
            systemConfig.config.environment.systemPackages;
          packageRows = builtins.listToAttrs (map (item: {
            name = item.pname;
            value = { version = item.version; title = item.pname; source = "nixpkgs"; };
          }) installed);
          configuredRows = builtins.mapAttrs (name: config: {
            version = (mkDeclared pkgs).${name}.version or "";
            title = name;
            source = channels.${config.source} or config.source;
          }) versions.packages;
          pins = builtins.listToAttrs (map (entry: {
            inherit (entry) name;
            value = { inherit (entry) title version; source = "upstream"; };
          }) (versions.craft ++ nixpkgs.lib.optional (versions.idea != null) versions.idea));
          selections = builtins.mapAttrs (name: pkg: {
            title = name;
            version = pkg.version;
            source = channels.${packagesBySource.choices.${name}};
          }) packagesBySource.selected;
          localRows = builtins.mapAttrs (k: c: {title=c.title or k;version=inputs.self.packages.${system}.${k}.version or "";source=c.repo or "local";}) versions.local;
          specialRows = builtins.mapAttrs (k: c: {title=c.title or k;version=(mkDeclared pkgs).${k}.version or "";source="upstream";})
            (nixpkgs.lib.filterAttrs (_: c: c ? title && (c.type or "nixpkgs") != "nixpkgs") versions.packages);
        in packageRows // configuredRows // pins // selections // localRows // specialRows // {
          "proton-wineland" = {
            title = "Proton Wineland";
            version = (import ./versions/windows-runners.nix).wineland.version;
            source = "upstream";
          };
          "mosaic-shell-tools" = {
            title = "VibeShell";
            version = inputs.vibeshell.shortRev or inputs.vibeshell.rev or "local";
            source = "vibeshell";
          };
        };
    };
}
