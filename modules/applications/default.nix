{ ... }: {
  imports = [ ./packages.nix ./craft.nix ./idea.nix ./firefox.nix ./printing.nix ./screenshots.nix ];
  programs.steam.enable = true;
}
