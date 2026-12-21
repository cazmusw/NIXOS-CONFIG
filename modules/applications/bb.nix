{ appimageTools, fetchurl }:
let
  pname = "bb";
  version = "0.52.0";
  src = fetchurl {
    url = "https://github.com/get-bb/bb/releases/download/desktop-v${version}/bb-${version}-x86_64.AppImage";
    hash = "sha256-CvXYAGek/2Z6WFiT3efPBKArYg7dcy4YbsSX15oGzIc=";
  };
  contents = appimageTools.extractType2 { inherit pname version src; };
in
appimageTools.wrapType2 {
  inherit pname version src;
  extraInstallCommands = ''
    install -Dm644 ${contents}/bb.desktop "$out/share/applications/bb.desktop"
    substituteInPlace "$out/share/applications/bb.desktop" \
      --replace-fail 'Exec=AppRun' "Exec=$out/bin/bb"
    install -Dm644 ${contents}/bb.png "$out/share/icons/hicolor/1024x1024/apps/bb.png"
  '';
}
