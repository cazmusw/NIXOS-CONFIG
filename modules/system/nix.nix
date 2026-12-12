{ config, pkgs, lib, ... }: {
  nixpkgs.config.allowUnfree = true;
  programs.nix-ld.enable = true;
  nix = {
    gc = { automatic = true; dates = "weekly"; options = "--delete-older-than 14d"; };
    optimise.automatic = true;
    settings = {
      experimental-features = [ "nix-command" "flakes" ];
      max-jobs = 1;
      cores = 1;
      substituters = lib.mkForce [ "https://cache.nixos.org" ];
      extra-substituters = lib.mkForce [];
      min-free = 20 * 1024 * 1024 * 1024;
      max-free = 40 * 1024 * 1024 * 1024;
    };
  };

  # Limit all builds using the local daemon, including concurrent clients.
  systemd.services.nix-daemon.serviceConfig = {
    CPUQuota = "100%";
    CPUWeight = 10;
  };
}
