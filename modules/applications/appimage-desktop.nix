{ release, appimageTools, fetchurl }:
let
  inherit (release) pname;
  inherit (release) version;
  src = fetchurl {
    inherit (release) hash;
    url = (import ../../versions).download release;
  };
  contents = appimageTools.extractType2 { inherit pname version src; };
in
appimageTools.wrapType2 {
  inherit pname version src;
  extraInstallCommands = ''
    install -Dm644 ${contents}/${pname}.desktop "$out/share/applications/${pname}.desktop"
    substituteInPlace "$out/share/applications/${pname}.desktop" \
      --replace-fail 'Exec=AppRun' "Exec=$out/bin/${pname}"
    install -Dm644 ${contents}/${pname}.png "$out/share/icons/hicolor/1024x1024/apps/${pname}.png"
  '';
}
