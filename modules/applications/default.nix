{ ... }: {
  imports = [ ./packages.nix ./craft.nix ./idea.nix ./firefox.nix ./printing.nix ./screenshots.nix ./proton-sandbox.nix ];
  programs.steam.enable = true;
}
