{ pkgs, lib, ... }:
let versions = import ../../versions;
in {
  boot.kernelPackages = lib.mkDefault pkgs.${versions.system.kernelPackage};
}
