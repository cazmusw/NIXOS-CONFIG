{ ... }: {
  virtualisation.docker.enable = true;

  # Compressed RAM swap
  zramSwap = {
    enable = true;
    algorithm = "zstd";
    memoryPercent = 50;
    priority = 100;
  };

  # NVMe swap
  swapDevices = [{
    device = "/var/lib/swapfile";
    size = 32 * 1024;
    priority = 10;
    randomEncryption.enable = false;
  }];

  # Memory management
  boot.kernel.sysctl = {
    "vm.swappiness" = 100;
    "vm.page-cluster" = 0;
  };

  # Protection against system freezes
  services.earlyoom = {
    enable = true;
    freeMemThreshold = 5;
    freeSwapThreshold = 10;
  };

  services.fstrim.enable = true;
}