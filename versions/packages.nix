# source: stable, unstable, or the name of a separate nixpkgs flake input.
# attribute: optional package attribute path (e.g. "firefox-esr").
# expectedVersion: optional assertion; checks a version, does not change it.
{
  glib = { source = "stable"; };
  discord = { source = "stable"; };


  alsa-lib = { source = "stable"; };
  gtk4 = { source = "stable"; };
  gtk4-layer-shell = { source = "stable"; };
  wayland = { source = "stable"; };
  gdlauncher-carbon = {
    source = "stable";
    expectedVersion = "2.0.40";
  };
  lmstudio = {
    source = "unstable";
    expectedVersion = "0.4.32-3";
  };
  rust-rover = {
    source = "stable";
    attribute = "jetbrains.rust-rover";
    expectedVersion = "2026.3.3";
  };
  python3 = { source = "stable"; };
  flutter = { source = "stable"; };
  jdk = { source = "stable"; };
  rustup = { source = "stable"; };
  clang = { source = "stable"; };
  cmake = { source = "stable"; };
  gnumake = { source = "stable"; };
  meson = { source = "stable"; };
  autoconf = { source = "stable"; };
  automake = { source = "stable"; };
  libtool = { source = "stable"; };
  m4 = { source = "stable"; };
  bison = { source = "stable"; };
  flex = { source = "stable"; };
  nasm = { source = "stable"; };
  gcc = { source = "stable"; };
  gfortran = { source = "stable"; };
  gdb = { source = "stable"; };
  lldb = { source = "stable"; };
  patchelf = { source = "stable"; };
  protobuf = { source = "stable"; };
  wayland-scanner = { source = "stable"; };
  shaderc = { source = "stable"; };
  glslang = { source = "stable"; };
  vulkan-tools = { source = "stable"; };
  uv = { source = "stable"; };
  nodejs = { source = "stable"; };
  pnpm = { source = "stable"; };
  typescript = { source = "stable"; };
  go = { source = "stable"; };
  dotnet-sdk_10 = { source = "stable"; };
  maven = { source = "stable"; };
  gradle = { source = "stable"; };
  kotlin = { source = "stable"; };
  ruby = { source = "stable"; };
  perl = { source = "stable"; };
  php = { source = "stable"; };
  composer = { source = "stable"; attribute = "phpPackages.composer"; };
  lua = { source = "stable"; };
  luarocks = { source = "stable"; };
  zig = { source = "stable"; };
  shellcheck = { source = "stable"; };
  ninja = { source = "stable"; };
  pkg-config = { source = "stable"; };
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
  ayugram-desktop = { source = "unstable"; };
  easyeffects = { source = "stable"; };
  celluloid = { source = "stable"; };
  grim = { source = "stable"; };
  flameshot = { source = "stable"; };
  gpu-screen-recorder-ui = { source = "unstable"; expectedVersion = "2.0.1"; };
  appimage-run = { source = "stable"; };
  umu-launcher = { source = "stable"; };
  proton-ge-bin = {
    source = "stable";
    expectedVersion = "GE-Proton11-20";
    archiveHash = "7a5212a5ef8329daebd726afa45db6281f8e9d7d7b1f9da17db3020f8c22bff1";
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
  chatgpt = { source = "nixpkgs-chatgpt"; };
  # XPipe passes its library path to local editors. Keep it on the host ABI.
  xpipe = {
    source = "stable";
    expectedVersion = "24.15";
    archiveHash = "sha256-L1dGNayHfzbdJ2IaHbd/wUdDo10MyYqYdTBT4gupqUk=";
  };
  labwc = { source = "unstable"; };
}
