{
  description = "Modular NixOS configuration for catalyst";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    nixpkgs-chatgpt.url = "github:NixOS/nixpkgs/nixos-26.11";
    vibeshell.url = "github:cazmusw/VibeShell";
    discord-phoenix.url = "git+https://tangled.org/neoney.tngl.sh/discord-phoenix-nix";
    claude-desktop = {
      url = "github:aaddrick/claude-desktop-debian";
      inputs.nixpkgs.follows = "nixpkgs-unstable";
    };
    # Add an independent nixpkgs input pinned to a commit here to pin one app.
  };

  outputs = inputs@{ nixpkgs, ... }:
    let
      system = "x86_64-linux";
      updater = pkgs: pkgs.callPackage ./tools/mosaic-updater/package.nix {};
      discordPhoenix = inputs.discord-phoenix.packages.${system}.discord-phoenix;
      claudeDesktop = inputs.claude-desktop.packages.${system}.claude-desktop.overrideAttrs (old: {
        postInstall = (old.postInstall or "") + ''
          sed -i '0,/^Name=.*/s//Name=Claude Desktop (Linux)/' \
            "$out/share/applications/com.anthropic.Claude.desktop"
        '';
      });
      versions = import ./versions;
      packagesBySource = import ./tools/mosaic-updater/packages.nix { inherit inputs system; };
      channels = { stable = "nixpkgs"; unstable = "nixpkgs-unstable"; };
    in {
      packages.${system} = let pkgs = import nixpkgs { inherit system; }; in {
        mosaic-updater = updater pkgs;
        bb-ide = pkgs.callPackage ./modules/applications/bb.nix {};
      };
      mosaicPackageSearch = packagesBySource.search;
      nixosConfigurations.nixos = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs.mosaicSelected = packagesBySource.selected;
        specialArgs.vibeshell = inputs.vibeshell.packages.${system}.default;
        modules = [
          ./hosts/nixos
          ({ pkgs, ... }: {
            nixpkgs.overlays = [ (import ./overlays/applications.nix { inherit inputs system; }) ];
            environment.systemPackages = [ (updater pkgs) discordPhoenix claudeDesktop inputs.self.packages.${system}.bb-ide ];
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
          discord-phoenix = {
            title = "Discord Phoenix";
            version = discordPhoenix.version;
            source = "discord-phoenix";
          };
          ${claudeDesktop.pname} = {
            title = "Claude Desktop (Linux)";
            version = claudeDesktop.version;
            source = "claude-desktop";
          };
          labwc = { title = "Labwc"; version = pkgs.labwc.version; source = "upstream"; };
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
