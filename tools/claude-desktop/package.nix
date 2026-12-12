{
  lib,
  stdenv,
  fetchurl,
  autoPatchelfHook,
  dpkg,
  wrapGAppsHook3,
  alsa-lib,
  at-spi2-core,
  cairo,
  cups,
  dbus,
  expat,
  glib,
  gtk3,
  libcap_ng,
  libdrm,
  libgbm,
  libglvnd,
  libnotify,
  libseccomp,
  libsecret,
  libx11,
  libxcb,
  libxcomposite,
  libxdamage,
  libxext,
  libxfixes,
  libxkbcommon,
  libxrandr,
  libxtst,
  nspr,
  nss,
  pango,
  pipewire,
  systemd,
  util-linux,
  vulkan-loader,
  xdg-utils,
  version,
  url,
  hash,
}:

stdenv.mkDerivation {
  pname = "claude-desktop";
  inherit version;

  src = fetchurl { inherit url hash; };
  nativeBuildInputs = [ autoPatchelfHook dpkg wrapGAppsHook3 ];
  buildInputs = [
    alsa-lib at-spi2-core cairo cups dbus expat glib gtk3 libcap_ng libdrm libgbm
    libglvnd libnotify libseccomp libsecret libx11 libxcb libxcomposite
    libxdamage libxext libxfixes libxkbcommon libxrandr libxtst
    nspr nss pango pipewire systemd util-linux vulkan-loader
    stdenv.cc.cc.lib
  ];

  # Loaded by the application at runtime with dlopen.
  runtimeDependencies = [ libglvnd libnotify libsecret pipewire vulkan-loader ];

  unpackPhase = ''
    runHook preUnpack
    # Chromium uses its unprivileged user-namespace sandbox on NixOS.
    dpkg-deb --fsys-tarfile "$src" | tar -xf - --exclude=./usr/lib/claude-desktop/chrome-sandbox
    runHook postUnpack
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/bin" "$out/lib" "$out/share"
    cp -r usr/lib/claude-desktop "$out/lib/"
    cp -r usr/share/icons "$out/share/"
    install -Dm644 usr/lib/claude-desktop/resources/linux-mime/com.anthropic.Claude.xml \
      "$out/share/mime/packages/com.anthropic.Claude.xml"
    install -Dm644 usr/share/applications/com.anthropic.Claude.desktop \
      "$out/share/applications/com.anthropic.Claude.desktop"
    substituteInPlace "$out/share/applications/com.anthropic.Claude.desktop" \
      --replace-fail 'Exec=claude-desktop' "Exec=$out/bin/claude-desktop"
    ln -s "$out/lib/claude-desktop/claude-desktop" "$out/bin/claude-desktop"
    runHook postInstall
  '';

  preFixup = ''
    addAutoPatchelfSearchPath "$out/lib/claude-desktop"
    gappsWrapperArgs+=(
      --prefix PATH : ${lib.makeBinPath [ xdg-utils (lib.getBin glib) ]}
      --prefix XDG_DATA_DIRS : "$out/share"
    )
  '';

  meta = {
    description = "Official Claude Desktop for Linux";
    homepage = "https://claude.com/download";
    license = lib.licenses.unfree;
    platforms = [ "x86_64-linux" ];
    mainProgram = "claude-desktop";
  };
}
