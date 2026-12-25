{ lib, pkgs, mosaicSelected, ... }:
let
  configured = (import ../../versions).packages;
  include = name:
    if mosaicSelected ? ${name} then false
    else if configured ? ${name} then true
    else builtins.trace "Mosaic: skipping ${name} without a source in versions/packages.nix" false;
  groups = import ../../settings/package-groups.nix;
  roots = with pkgs; [
    # GTK / Desktop
    glib
    gtk3
    gtk4
    gtk4-layer-shell
    cairo
    pango
    gdk-pixbuf
    graphene
    fontconfig
    freetype
    harfbuzz
    dbus
    libnotify

    # Wayland / X11
    wayland
    wayland-protocols
    libxkbcommon
    libx11
    libxcb
    libxcursor
    libxrandr
    libxi
    libxinerama
    libxext
    libxfixes

    # Graphics / Game development
    vulkan-loader
    vulkan-headers
    libGL
    libglvnd
    libdrm
    mesa
    glfw
    SDL2

    # Audio
    alsa-lib
    pipewire
    libpulseaudio
    jack2
    libsndfile
    libsamplerate
    opus
    libvorbis
    flac

    # Hardware / USB / Input
    systemd
    hidapi
    libusb1
    libinput
    libevdev

    # Networking / Cryptography
    openssl
    curl
    libssh2
    libsodium
    libnghttp2

    # Compression
    zlib
    zstd
    bzip2
    xz
    lz4
    brotli

    # Image processing
    libpng
    libjpeg
    libwebp
    libtiff

    # Databases
    sqlite

    # General purpose
    libffi
    libxml2
    libxslt
    pcre2
    icu
    expat
  ];
  node = pkg: { key = pkg.outPath; inherit pkg; };
  libs = map (entry: entry.pkg) (builtins.genericClosure {
    startSet = map node roots;
    operator = entry:
      let deps = entry.pkg.propagatedBuildInputs or [];
      in map node (builtins.filter
        (pkg: builtins.isAttrs pkg && pkg ? outPath)
        (if builtins.isList deps then deps else []));
  });
in {
  programs.java = {
    enable = true;
    package = pkgs.jdk;
  };
  environment.sessionVariables = {
    JAVA_HOME = "${pkgs.jdk}/lib/openjdk";

    PKG_CONFIG_PATH = lib.concatStringsSep ":" [
      (lib.makeSearchPathOutput "dev" "lib/pkgconfig" libs)
      (lib.makeSearchPathOutput "dev" "share/pkgconfig" libs)
    ];

    CPATH = lib.makeSearchPathOutput "dev" "include" libs;
  };

  # Replace only the explicitly selected application, not its system-wide dependencies.
  environment.systemPackages = builtins.attrValues mosaicSelected
    ++ map (name: pkgs.${name}) (builtins.filter include
      (builtins.concatLists (builtins.attrValues groups)));
}
