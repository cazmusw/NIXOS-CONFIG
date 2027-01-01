{ lib, pkgs, mosaicSelected, ... }:
let
  inherit ((import ../../versions).roles.effects) name settings;
  effects = mosaicSelected.${name} or pkgs.${name};
  localSettings = ../../settings + "/${name}-local.nix";
  configFiles = lib.recursiveUpdate (import (../../settings + "/${settings}"))
    (if builtins.pathExists localSettings then import localSettings else {});
  commands = lib.concatStringsSep "\n" (lib.flatten (
    lib.mapAttrsToList (file: groups:
      lib.mapAttrsToList (group: values:
        lib.mapAttrsToList (key: value:
          let
            groupFlags = lib.concatMapStringsSep " "
              (name: "--group ${lib.escapeShellArg name}")
              (lib.splitString "][" group);
            valueFlags = if builtins.isBool value
              then "--type bool -- ${lib.boolToString value}"
              else "-- ${lib.escapeShellArg (toString value)}";
          in ''
            ${pkgs.kdePackages.kconfig}/bin/kwriteconfig6 \
              --file "$config_dir"/${lib.escapeShellArg file} \
              ${groupFlags} --key ${lib.escapeShellArg key} ${valueFlags}
          ''
        ) values
      ) groups
    ) configFiles
  ));
  applySettings = pkgs.writeShellScript "${name}-nixos-settings" ''
    set -euo pipefail
    umask 077
    config_dir="''${XDG_CONFIG_HOME:-$HOME/.config}/${name}/db"
    ${pkgs.coreutils}/bin/mkdir -p "$config_dir"
    ${commands}
  '';
in {
  systemd.user.services.${name} = {
    description = "Audio processing";
    wantedBy = [ "graphical-session.target" ];
    partOf = [ "graphical-session.target" "pipewire.service" ];
    wants = [ "pipewire.service" "wireplumber.service" ];
    after = [ "graphical-session.target" "pipewire.service" "wireplumber.service" ];
    serviceConfig = {
      ExecStartPre = "${applySettings}";
      ExecStart = "${effects}/bin/${name} --service-mode --hide-window";
      ExecStop = "${effects}/bin/${name} --quit";
      KillMode = "mixed";
      TimeoutStopSec = 10;
      Restart = "on-failure";
      RestartSec = 3;
    };
  };
}
