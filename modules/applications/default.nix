{ pkgs, ... }: {
  imports = [ ./packages.nix ./craft.nix ./idea.nix ./firefox.nix ./printing.nix ./screenshots.nix ];
  programs.steam.enable = true;
  environment.systemPackages = [
    (pkgs.writeShellScriptBin "mosaic-umu-run" ''
      export PROTONPATH=${pkgs.proton-ge-bin.steamcompattool}
      export PROTON_VERB=run
      exec ${pkgs.umu-launcher}/bin/umu-run "$@"
    '')
  ];
}
