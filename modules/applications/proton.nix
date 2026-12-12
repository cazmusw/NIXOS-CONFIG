{ pkgs, ... }:
{
  environment.systemPackages = [
    (pkgs.writeShellScriptBin "mosaic-umu-run" ''
      exec ${pkgs.python3}/bin/python3 ${./proton-launch.py} \
        --wine ${pkgs.wineWow64Packages.stable}/bin/wine \
        ${pkgs.util-linux}/bin/setpriv ${pkgs.umu-launcher}/bin/umu-run \
        ${pkgs.proton-ge-bin.steamcompattool} \
        ${pkgs.systemd}/bin/systemd-run ${pkgs.systemd}/bin/systemctl "$@"
    '')
  ];
}
