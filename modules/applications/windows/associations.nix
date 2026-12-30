{ pkgs, ... }: {
  # Advertise support only. Never replace the user's mimeapps.list or default applications.
  environment.systemPackages = [ (pkgs.makeDesktopItem {
    name = "org.mosaic.Windows";
    desktopName = "Mosaic Windows";
    comment = "Review and open a Windows file";
    exec = "mosaic-windows %f";
    icon = "application-x-executable";
    categories = [ "Utility" ];
    mimeTypes = [ "application/vnd.microsoft.portable-executable" "application/x-ms-dos-executable"
      "application/x-msdownload" "application/x-msi" "application/x-ms-shortcut"
      "application/x-wine-extension-msp" "application/x-wine-extension-reg"
      "application/x-bat" "application/x-msdos-program" ];
  }) ];
}
