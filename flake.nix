{
  description = "Modular Mosaic NixOS configuration";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    nixpkgs-extra.url = "github:NixOS/nixpkgs/nixos-26.11";
    # Add an independent nixpkgs input pinned to a commit here to pin one app.
  };

  outputs = inputs@{ nixpkgs, ... }:
    let
      system = "x86_64-linux";
      inherit (versions) shell updater;
      desktop = builtins.getFlake "github:${shell.repo}/${shell.rev}?narHash=${shell.narHash}";
      versions = import ./versions;
      packagesBySource = import (./. + "/${updater.search}") { inherit inputs system; };
      channels = { stable = "nixpkgs"; unstable = "nixpkgs-unstable"; };
    in {
      packages.${system} =
        let pkgs = import nixpkgs { inherit system; config.allowUnfree = true; };
        in builtins.mapAttrs (name: release:
          pkgs.callPackage (./. + "/${release.recipe}") { inherit release; }) versions.local;
      mosaicPackageSearch = packagesBySource.search;
      nixosConfigurations.nixos = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs.mosaicSelected = packagesBySource.selected;
        specialArgs.desktopShell = desktop.packages.${system}.${shell.attribute};
        modules = [
          ./hosts/nixos
          {
            nixpkgs.overlays = [ (import ./overlays/applications.nix {
              inherit system;
              inputs = inputs // { ${shell.input} = desktop; };
            }) ];
            environment.systemPackages = builtins.attrValues inputs.self.packages.${system};
            environment.etc.${updater.catalog}.text =
              builtins.toJSON inputs.self.mosaicUpdaterCatalog;
          }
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
            version = pkgs.${name}.version or "";
            title = config.title or name;
            source = if config ? repo then "upstream" else channels.${config.source} or config.source;
          }) versions.packages;
          pins = builtins.listToAttrs (map (entry: {
            inherit (entry) name;
            value = { inherit (entry) title version; source = "upstream"; };
          }) (versions.appImages ++ nixpkgs.lib.optional (versions ? editor) versions.editor));
          selections = builtins.mapAttrs (name: pkg: {
            title = name;
            version = pkg.version;
            source = channels.${packagesBySource.choices.${name}};
          }) packagesBySource.selected;
        in packageRows // configuredRows // pins // selections // {
          ${shell.name} = {
            inherit (shell) title;
            version = builtins.substring 0 7 shell.rev;
            source = "upstream";
          };
        };
    };
}
