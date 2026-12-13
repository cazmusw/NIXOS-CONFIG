{ ... }: {
  networking = { networkmanager.enable = true; enableIPv6 = false; };
  # Supply the NetworkManager secret agent used by Mosaic when joining secured Wi-Fi.
  programs.nm-applet.enable = true;
  boot.kernelParams = [ "ipv6.disable=1" ];
}
