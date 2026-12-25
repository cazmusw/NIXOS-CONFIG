{ ... }:

{
  # Automatic cleanup of temporary files
  boot.tmp = {
    cleanOnBoot = true;
    useTmpfs = false;
  };

  systemd.tmpfiles.rules = [
    "d /tmp 1777 root root 4d"
    "d /var/tmp 1777 root root 6"
  ];

  # Limit system journal size
  services.journald.extraConfig = ''
    SystemMaxUse=500M
    SystemKeepFree=2G
    RuntimeMaxUse=128M
    MaxRetentionSec=7day
  '';
}