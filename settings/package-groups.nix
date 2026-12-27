# Applications installed into the system profile, grouped by purpose.
# Every name has a corresponding entry in versions/packages.nix.
{
  terminal = [ "git" "nano" "curl" "pciutils" "htop" "jq" "zip" "unzip" ];
  desktop = [ "alacritty" "fuzzel" "swaylock" "swayidle" "swaybg"
    "xwayland" "wl-clipboard" "brightnessctl" "pavucontrol" "libnotify" "xdg-utils" ];
  internet = [ "firefox" "ayugram-desktop" "discord" ];
  audio = [ "easyeffects" ];
  remote = [ "xpipe" ];
  games = [ "gdlauncher-carbon" ];
  development = [
    "rust-rover"
    "python3" "flutter" "rustup" "clang" "cmake" "ninja" "pkg-config"
    "gnumake" "meson" "autoconf" "automake" "libtool" "m4" "bison" "flex" "nasm"
    "gcc" "gfortran" "gdb" "lldb" "patchelf" "protobuf" "wayland-scanner"
    "shaderc" "glslang" "vulkan-tools"
    "uv" "nodejs" "pnpm" "typescript" "go" "dotnet-sdk_10" "maven" "gradle" "kotlin"
    "ruby" "perl" "php" "composer" "lua" "luarocks" "zig" "shellcheck"
    "glib" "gtk4" "gtk4-layer-shell" "wayland" "alsa-lib"
  ];
  video = [ "celluloid" "gpu-screen-recorder-ui" ];
  graphics = [ "grim" "flameshot" ];
  compatibility = [ "appimage-run" "umu-launcher" ];
  assistants = [ "chatgpt" "lmstudio" ];
}
