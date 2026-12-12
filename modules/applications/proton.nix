{ pkgs, ... }:
let
  wine = pkgs.wineWow64Packages.stable;
  wineSources = pkgs.callPackage (pkgs.path + "/pkgs/applications/emulators/wine/sources.nix") { };
  mono = wineSources.stable.mono;
  claudeInstaller = pkgs.writeShellScript "mosaic-claude-setup" ''
    set -eu
    monoReady="$WINEPREFIX/.mosaic-${mono.name}-installed"
    export WINEDLLOVERRIDES='winemenubuilder.exe=d;mshtml='
    if [ ! -f "$monoReady" ]; then
      WINEDLLOVERRIDES='winemenubuilder.exe=d;mscoree,mshtml=' ${wine}/bin/wineboot --init
      installer=$(${wine}/bin/winepath -w '${mono}')
      ${wine}/bin/wine msiexec /i "$installer" /qn /norestart
      : > "$monoReady"
    fi
    # Select Anthropic's signed Squirrel package with WinVerifyTrust still enabled.
    exec ${wine}/bin/wine "$1" --exe
  '';
in
{
  environment.systemPackages = [
    (pkgs.writeShellScriptBin "mosaic-umu-run" ''
      exec ${pkgs.python3}/bin/python3 ${./proton-launch.py} \
        --wine ${wine}/bin/wine --claude-installer ${claudeInstaller} \
        ${pkgs.util-linux}/bin/setpriv ${pkgs.umu-launcher}/bin/umu-run \
        ${pkgs.proton-ge-bin.steamcompattool} \
        ${pkgs.systemd}/bin/systemd-run ${pkgs.systemd}/bin/systemctl "$@"
    '')
  ];
}
