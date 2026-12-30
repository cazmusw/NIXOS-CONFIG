{ config, pkgs, lib, machine, ... }: {
  fileSystems = lib.optionalAttrs (machine.dataUUID != "") {
    "/mnt/main" = {
      device = "/dev/disk/by-uuid/${machine.dataUUID}";
      fsType = "ext4";
      options = [ "nofail" "x-systemd.automount" "x-systemd.device-timeout=5s"
                  "x-systemd.mount-timeout=15s" "nosuid" "nodev" ];
      neededForBoot = false;
    };
  };

  systemd.tmpfiles.rules = [ "d /mnt 0755 root root -" ];
  services.udev.extraRules = lib.mkIf machine.autoMount ''
    SUBSYSTEM=="block", ACTION=="add|change", KERNEL=="sd*|vd*|nvme*|mmcblk*|sr*", ENV{ID_FS_USAGE}=="filesystem", TAG+="systemd", ENV{SYSTEMD_WANTS}+="mount-data@%k.service"
  '';

  systemd.services."mount-data@" = lib.mkIf machine.autoMount {
    description = "Mount data volume %I under /mnt";
    bindsTo = [ "dev-%i.device" ];
    after = [ "dev-%i.device" "local-fs.target" "systemd-tmpfiles-setup.service" ];
    path = [ pkgs.coreutils pkgs.util-linux config.systemd.package ];
    serviceConfig = {
      Type = "oneshot";
      TimeoutStartSec = "20s";
      ExecStart = "${pkgs.writeShellScript "mount-data" (builtins.readFile ./mount-data.sh)} %i ${lib.escapeShellArg machine.username} ${lib.escapeShellArg machine.dataUUID}";
    };
  };
}
