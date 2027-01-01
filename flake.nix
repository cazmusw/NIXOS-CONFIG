{
  description = "Modular NixOS configuration for x86_64 hosts";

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
      updater = pkgs: pkgs.callPackage ./tools/mosaic-updater/package.nix {inherit (versions.updater) version;};

      versions = import ./versions;
      packagesBySource = import ./tools/mosaic-updater/packages.nix { inherit inputs system; };
      channels = packagesBySource.channels.aliases;
      mkLocal = pkgs: builtins.mapAttrs (_: item: (import ./modules/applications/builders.nix { inherit pkgs; }) item) versions.local;
      sys = inputs.self.nixosConfigurations.nixos;
      # Plain aliases must not shadow dependencies inside nixpkgs.
      hostBindings = nixpkgs.lib.filterAttrs (_: c: c.type != "nixpkgs") versions.packages;
      hostOverlay = import ./overlays/applications.nix {inherit inputs system; versions=versions // {packages=hostBindings;};};
      mkDeclared = pkgs: let
        external = nixpkgs.lib.filterAttrs (k: c: !(hostBindings ? ${k})) versions.packages;
        extra = (import ./overlays/applications.nix {inherit inputs system; versions=versions // {packages=external;};}) {} pkgs;
      in builtins.mapAttrs (k: _: extra.${k} or pkgs.${k}) versions.packages;

      vShell = let
        s = versions.shell;
        lock = builtins.fromJSON (builtins.readFile ./flake.lock);
        node = lock.nodes.${lock.nodes.${lock.root}.inputs.vibeshell};
        same = s.repo == "${node.locked.owner}/${node.locked.repo}" && s.ref == node.original.ref;
      in if same && builtins.elem s.package ["desktop-fast" "desktop"] then inputs.vibeshell.packages.${system}.${s.package}
         else throw "Manifest shell differs from the locked VibeShell input or names an unsupported package";
    in {
      packages.${system} = let pkgs = import nixpkgs { inherit system; config.allowUnfree = true; }; in nixpkgs.lib.optionalAttrs (versions.updater != null) {
        mosaic-updater = updater pkgs;
        mosaic-updater-rust = (updater pkgs).standaloneCandidate;
      } // {
        # Optional migration candidates; the installed Windows/Proton wrappers stay unchanged.
        mosaic-proton-launch = pkgs.callPackage ./modules/compatibility/proton-launch-rs {};
        mosaic-windows-catalog = pkgs.callPackage ./modules/compatibility/windows-native {};
      } // (mkLocal pkgs);
      checks.${system} = nixpkgs.lib.optionalAttrs (versions.updater != null) {
        mosaic-updater-vm = let pkgs = import nixpkgs { inherit system; }; in
          pkgs.callPackage ./tests/mosaic-updater-vm.nix { mosaicUpdater = updater pkgs; };
      };
      mosaicApplications = import ./versions/provenance.nix {
        inherit system versions; bySource=packagesBySource; systemConfig=sys; localPackages=builtins.mapAttrs (k: _: inputs.self.packages.${system}.${k}) versions.local; declared=mkDeclared sys.pkgs; shellPackage=vShell; shellRevision=inputs.vibeshell.rev;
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
            environment.systemPackages = nixpkgs.lib.optional (versions.updater != null) (updater pkgs) ++ map (k: inputs.self.packages.${system}.${k}) (builtins.sort
              (a: z: (versions.local.${a}.order or 0) < (versions.local.${z}.order or 0)) (builtins.attrNames versions.local));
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
          }) (versions.appImages ++ nixpkgs.lib.optional (versions.editor != null) versions.editor));
          selections = builtins.mapAttrs (name: pkg: {
            title = name;
            version = pkg.version;
            source = channels.${packagesBySource.choices.${name}};
          }) packagesBySource.selected;
          localRows = builtins.mapAttrs (k: c: {title=c.title or k;version=inputs.self.packages.${system}.${k}.version or "";source=c.repo or "local";}) versions.local;
          specialRows = builtins.mapAttrs (k: c: {title=c.title or k;version=(mkDeclared pkgs).${k}.version or "";source="upstream";})
            (nixpkgs.lib.filterAttrs (_: c: c ? title && (c.type or "nixpkgs") != "nixpkgs") versions.packages);
        in packageRows // configuredRows // pins // selections // localRows // specialRows // nixpkgs.lib.optionalAttrs (versions.runtime != null) {
          "proton-wineland" = {
            title = "Proton Wineland";
            version = versions.runtime.version;
            source = "upstream";
          };
        } // {
          "mosaic-shell-tools" = {
            title = "VibeShell";
            version = inputs.vibeshell.shortRev or inputs.vibeshell.rev or "local";
            source = "vibeshell";
          };
        };
    };
}
