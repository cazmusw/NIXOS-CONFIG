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
    libxrender
    libxpresent
    libxtst
    libxscrnsaver
    libxxf86vm
    libxdamage
    libxcomposite
    libxkbfile
    xorgproto
    libdecor

    # Graphics / Game development
    vulkan-loader
    vulkan-headers
    libGL
    libglvnd
    libdrm
    mesa
    glfw
    SDL2
    sdl3
    libGLU
    libepoxy
    libva
    shaderc
    glm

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
    libogg
    speex
    openal
    ffmpeg-headless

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
    libssh
    libgit2
    libuv
    libevent

    # Compression
    zlib
    zstd
    bzip2
    xz
    lz4
    brotli
    libarchive
    libzip

    # Image processing
    libpng
    libjpeg
    libwebp
    libtiff
    libavif
    giflib

    # Databases
    sqlite
    libpq
    libmysqlclient

    # General purpose
    libffi
    libxml2
    libxslt
    pcre2
    icu
    expat
    libyaml
    json_c
    jsoncpp
    protobuf
    grpc
    libunwind
    liburing
    libuuid
    libcap
    libbsd
    readline
    ncurses
    gmp
    mpfr
    boost
    eigen
    fmt
    spdlog
    tbb
    # Native extensions and language bindings
    python3
    lua
    ruby
    nodejs-slim
  ];
  # Clang remains the provider of cc/c++. Keep gcc, g++ and gfortran available.
  tool = name:
    if name == "gcc" then lib.setPrio 11 pkgs.gcc
    else if name == "gfortran" then lib.setPrio 12 pkgs.gfortran
    else pkgs.${name};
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

    LIBCLANG_PATH = "${pkgs.llvmPackages.libclang.lib}/lib";
    CMAKE_PREFIX_PATH = lib.concatStringsSep ":" (lib.unique (map (p: (lib.getDev p).outPath) libs));
    LIBRARY_PATH = lib.makeLibraryPath libs;
    CPATH = lib.makeSearchPathOutput "dev" "include" libs;
  };

  # Replace only the explicitly selected application, not its system-wide dependencies.
  environment.systemPackages = builtins.attrValues mosaicSelected
    ++ map tool (builtins.filter include
      (builtins.concatLists (builtins.attrValues groups)));
}
