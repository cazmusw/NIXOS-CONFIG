{ lib, pkgs, ... }:
let
  inherit ((import ../../versions).roles) runtime runner interpreter compatibility;
  package = pkgs.${runtime.name};
  inherit (runtime) binary;
  sources = pkgs.callPackage (pkgs.path + "/${runtime.sources}") {};
  inherit (sources.stable) mono;
  render = file: builtins.replaceStrings
    [ "@root@" "@binary@" "@panel@" "@utils@" "@component@" "@mono@" ]
    [ "${package}" binary (import ../../versions).shell.panel "${pkgs.coreutils}" mono.name "${mono}" ]
    (builtins.readFile (./. + "/${file}"));
  desktopLauncher = pkgs.writeShellScriptBin binary (render runtime.desktopScript);
  installerScript = pkgs.writeShellScript runtime.setup (render runtime.installerScript);
in
{
  environment.systemPackages = [
    package
    (lib.hiPrio desktopLauncher)
    (pkgs.writeShellScriptBin runtime.wrapper ''
      exec ${pkgs.${interpreter.name}}/bin/${interpreter.name} ${./. + "/${runtime.launcher}"} \
        ${runtime.runtimeFlag} ${package}/bin/${binary} ${runtime.installerFlag} ${installerScript} \
        ${pkgs.util-linux}/bin/setpriv ${pkgs.${runner.name}}/bin/${runner.binary} \
        ${pkgs.${compatibility.name}.${compatibility.output}} \
        ${pkgs.systemd}/bin/systemd-run ${pkgs.systemd}/bin/systemctl "$@"
    '')
  ];
}
