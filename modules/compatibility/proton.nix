{ lib, pkgs, mosaicDeclared, ... }:
let
  wine = mosaicDeclared.wine-stable;
  staging = mosaicDeclared.wine-staging;
  wineland = pkgs.callPackage ./windows/wineland.nix { pin = (import ../../versions).runtime; };
  backend = pkgs.runCommand "mosaic-windows-runtime" {} ''
    mkdir -p "$out/windows"
    cp ${./proton-launch.py} "$out/proton-launch.py"
    cp ${./windows}/*.py "$out/windows/"
  '';
  wineDesktopLauncher = pkgs.writeShellScriptBin "wine" ''
    if [ -n "''${GIO_LAUNCHED_DESKTOP_FILE:-}" ]; then
      # Some Windows applications require valid stdout and stderr handles.
      state="''${XDG_STATE_HOME:-$HOME/.local/state}/mosaic-shell"
      (umask 077; ${pkgs.coreutils}/bin/mkdir -p "$state" && : >> "$state/wine-launch.log") || exit
      exec </dev/null >> "$state/wine-launch.log" 2>&1
      export WINEDEBUG="''${WINEDEBUG:--all}"
    fi
    exec ${wine}/bin/wine "$@"
  '';
  wineSources = pkgs.callPackage (pkgs.path + "/pkgs/applications/emulators/wine/sources.nix") { };
  mono = wineSources.stable.mono;
  claudeInstaller = pkgs.writeShellScript "mosaic-claude-setup" ''
    set -eu
    monoReady="$WINEPREFIX/.mosaic-${mono.name}-installed"
    export WINEDLLOVERRIDES='mshtml='
    if [ ! -f "$monoReady" ]; then
      WINEDLLOVERRIDES='winemenubuilder.exe=d;mscoree,mshtml=' ${wine}/bin/wineboot --init
      installer=$(${wine}/bin/winepath -w '${mono}')
      ${wine}/bin/wine msiexec /i "$installer" /qn /norestart
      : > "$monoReady"
    fi
    # Select Anthropic's signed Squirrel package with WinVerifyTrust still enabled.
    exec ${wine}/bin/wine "$1" --exe
  '';
  launcher = pkgs.writeShellScriptBin "mosaic-umu-run" ''
      exec ${pkgs.python3}/bin/python3 ${backend}/proton-launch.py --managed \
        --wineland ${wineland} --wine-staging ${staging}/bin/wine \
        --wine ${wine}/bin/wine --claude-installer ${claudeInstaller} \
        ${pkgs.util-linux}/bin/setpriv ${pkgs.umu-launcher}/bin/umu-run \
        ${pkgs.proton-ge-bin.steamcompattool} \
        ${pkgs.systemd}/bin/systemd-run ${pkgs.systemd}/bin/systemctl "$@"
    '';
in
{
  imports = [ ./windows/associations.nix ];
  environment.systemPackages = [
    wine
    (lib.hiPrio wineDesktopLauncher)
    launcher
    (pkgs.writeShellScriptBin "mosaic-windows-service-v1" ''
      exec ${launcher}/bin/mosaic-umu-run "$@"
    '')
  ];
}
