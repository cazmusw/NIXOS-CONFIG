# source: stable, unstable, or the name of a separate nixpkgs flake input.
# attribute: optional package attribute path (e.g. "firefox-esr").
# expectedVersion: optional assertion; checks a version, does not change it.
{
  claude-desktop = {
    source = "stable";
    expectedVersion = (import ./desktop-apps.nix).claude-desktop.version;
  };
  gdlauncher-carbon = {
    source = "stable";
    expectedVersion = "2.0.40";
  };
  lmstudio = {
    source = "unstable";
    expectedVersion = "0.4.30-2";
  };
  rust-rover = {
    source = "stable";
    attribute = "jetbrains.rust-rover";
    expectedVersion = "2026.3.2";
  };
  git = { source = "stable"; };
  nano = { source = "stable"; };
  curl = { source = "stable"; };
  pciutils = { source = "stable"; };
  htop = { source = "stable"; };
  jq = { source = "stable"; };
  zip = { source = "stable"; };
  unzip = { source = "stable"; };
  alacritty = { source = "stable"; };
  fuzzel = { source = "stable"; };
  swaylock = { source = "stable"; };
  swayidle = { source = "stable"; };
  swaybg = { source = "stable"; };
  xwayland = { source = "stable"; };
  wl-clipboard = { source = "stable"; };
  brightnessctl = { source = "stable"; };
  pavucontrol = { source = "stable"; };
  libnotify = { source = "stable"; };
  xdg-utils = { source = "stable"; };
  firefox = { source = "stable"; };
  ayugram-desktop = { source = "stable"; };
  easyeffects = { source = "stable"; };
  prismlauncher = { source = "stable"; };
  grim = { source = "stable"; };
  flameshot = { source = "stable"; };
  appimage-run = { source = "stable"; };
  umu-launcher = { source = "stable"; };
  proton-ge-bin = {
    source = "stable";
    expectedVersion = "GE-Proton11-17";
    archiveHash = "2ea856b78585da26858095001c2f41daae4b418c024d26aa752e7b260fe94c78";
  };
  tuigreet = { source = "stable"; };
  uwsm = { source = "stable"; };
  polkit_gnome = { source = "stable"; };
  xdg-desktop-portal-gtk = { source = "stable"; };
  xdg-desktop-portal-wlr = { source = "stable"; };
  slurp = { source = "stable"; };
  splix = { source = "stable"; };
  samsung-unified-linux-driver = { source = "stable"; };
  dejavu_fonts = { source = "stable"; };
  noto-fonts = { source = "stable"; };
  noto-fonts-color-emoji = { source = "stable"; };
  corefonts = { source = "stable"; };
  steam = { source = "stable"; };
  chatgpt = { source = "unstable"; };
  # Transitional release for migrating vaults to XPipe 24.
  # XPipe passes its library path to local editors. Keep it on the host ABI.
  xpipe = {
    source = "stable";
    expectedVersion = "23.99.2";
    archiveHash = "sha256-QDbkQtcL8rdfKzgG91t32sBK+4TJX4PdIvwtxwtu0cs=";
  };
  labwc = { source = "unstable"; };
}
