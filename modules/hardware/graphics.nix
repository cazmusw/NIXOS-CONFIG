{ config, lib, ... }: {
  hardware.graphics = { enable = true; enable32Bit = true; };

  # Publish the matching driver links before the new system's Steam can start.
  system.activationScripts.graphics-driver-links = lib.stringAfter [ "etc" ] ''
    ${config.systemd.package}/bin/systemd-tmpfiles --create /etc/tmpfiles.d/graphics-driver.conf
  '';
}
