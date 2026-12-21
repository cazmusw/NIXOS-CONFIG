# Applications installed into the system profile, grouped by purpose.
# Every name has a corresponding entry in versions/packages.nix.
{
  terminal = [ "git" "nano" "curl" "pciutils" "htop" "jq" "zip" "unzip" ];
  desktop = [ "alacritty" "fuzzel" "swaylock" "swayidle" "swaybg"
    "xwayland" "wl-clipboard" "brightnessctl" "pavucontrol" "libnotify" "xdg-utils" ];
  internet = [ "firefox" "ayugram-desktop" ];
  audio = [ "easyeffects" ];
  remote = [ "xpipe" ];
  games = [ "prismlauncher" "gdlauncher-carbon" ];
  development = [
    "rust-rover" "opencode" "opencode-desktop" "antigravity-ide"
    "python3" "flutter" "rustup" "clang" "cmake" "ninja" "pkg-config"
  ];
  video = [ "celluloid" ];
  graphics = [ "grim" "flameshot" ];
  compatibility = [ "appimage-run" "umu-launcher" ];
  assistants = [ "chatgpt" "lmstudio" ];
}
