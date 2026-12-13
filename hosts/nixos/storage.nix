{ config, pkgs, lib, ... }: {
  fileSystems."/mnt/main" = {
    device = "/dev/disk/by-uuid/7ab7ec77-b4cb-449b-99af-ca892420f65e";
    fsType = "ext4";
    options = [ "nofail" ];
  };

  # Keep the parent protected against mount point substitution. Do not recurse.
  systemd.tmpfiles.rules = [ "d /mnt 0755 root root -" ];
  services.udev.extraRules = ''
    SUBSYSTEM=="block", ACTION=="add|change", KERNEL=="sd*|vd*|nvme*|mmcblk*|sr*", ENV{ID_FS_USAGE}=="filesystem", TAG+="systemd", ENV{SYSTEMD_WANTS}+="mount-data@%k.service"
  '';

  systemd.services."mount-data@" = {
    description = "Mount data volume %I under /mnt";
    bindsTo = [ "dev-%i.device" ];
    after = [ "dev-%i.device" "local-fs.target" "systemd-tmpfiles-setup.service" ];
    path = [ pkgs.coreutils pkgs.util-linux config.systemd.package ];
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${pkgs.writeShellScript "mount-data" (builtins.readFile ./mount-data.sh)} %i";
    };
  };
}
