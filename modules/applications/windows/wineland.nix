{ pkgs }:
let pin = (import ../../../versions/windows-runners.nix).wineland; in
pkgs.stdenvNoCC.mkDerivation {
  pname = "proton-wineland";
  inherit (pin) version;
  src = pkgs.fetchurl {
    url = "https://github.com/nanomatters/proton-salkim/releases/download/wineland-${pin.version}/proton-wineland-${pin.version}-x86_64.tar.xz";
    inherit (pin) sha256;
  };
  # Preserve Proton's Steam Runtime ELF interpreter, loader paths, and executable files.
  dontConfigure = true;
  dontBuild = true;
  dontFixup = true;
  installPhase = ''
    runHook preInstall
    test -x proton && test -x files/bin/wine && test -x files/bin/wineserver
    test -s compatibilitytool.vdf && test -s toolmanifest.vdf
    mkdir -p "$out"
    cp -a . "$out/"
    runHook postInstall
  '';
  meta.platforms = [ "x86_64-linux" ];
}
