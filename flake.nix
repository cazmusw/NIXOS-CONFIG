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
      channels = { stable = "nixpkgs"; unstable = "nixpkgs-unstable"; };
    in {
      packages.${system} = let pkgs = import nixpkgs { inherit system; config.allowUnfree = true; }; in {
        mosaic-updater = updater pkgs;
        basalt = pkgs.callPackage ./modules/applications/basalt.nix {};
        bb-ide = pkgs.callPackage ./modules/applications/bb.nix {};
      };
      mosaicPackageSearch = packagesBySource.search;
      nixosConfigurations.nixos = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs.mosaicSelected = packagesBySource.selected;
        specialArgs.vibeshell = inputs.vibeshell.packages.${system}.desktop-fast;
        modules = [
          ./hosts/nixos
          ({ pkgs, ... }: {
            nixpkgs.overlays = [ (import ./overlays/applications.nix { inherit inputs system; }) ];
            environment.systemPackages = [
              (updater pkgs)
              inputs.self.packages.${system}.bb-ide
              inputs.self.packages.${system}.basalt
              pkgs.python313Packages.huggingface-hub
            ];
            xdg.mime.defaultApplications."x-scheme-handler/discord" = "com.discord.libdiscord.desktop";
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
            version = pkgs.${name}.version or "";
            title = name;
            source = channels.${config.source} or config.source;
          }) versions.packages;
          pins = builtins.listToAttrs (map (entry: {
            inherit (entry) name;
            value = { inherit (entry) title version; source = "upstream"; };
          }) (versions.craft ++ [ versions.idea ]));
          selections = builtins.mapAttrs (name: pkg: {
            title = name;
            version = pkg.version;
            source = channels.${packagesBySource.choices.${name}};
          }) packagesBySource.selected;
        in packageRows // configuredRows // pins // selections // {

          basalt = { title = "Basalt"; version = inputs.self.packages.${system}.basalt.version; source = "jesdga95/basalt"; };
          labwc = { title = "Labwc"; version = pkgs.labwc.version; source = "upstream"; };
          "proton-wineland" = {
            title = "Proton Wineland";
            version = (import ./versions/windows-runners.nix).wineland.version;
            source = "upstream";
          };
          "proton-ge-bin" = {
            title = "GE-Proton";
            version = pkgs.proton-ge-bin.version;
            source = "upstream";
          };
          xpipe = { title = "XPipe"; version = pkgs.xpipe.version; source = "upstream"; };
          "mosaic-shell-tools" = {
            title = "VibeShell";
            version = inputs.vibeshell.shortRev or inputs.vibeshell.rev or "local";
            source = "vibeshell";
          };
        };
    };
}
