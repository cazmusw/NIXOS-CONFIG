{ lib, pkgs, mosaicSelected, ... }:
let
  effects = mosaicSelected.easyeffects or pkgs.easyeffects;
  localSettings = ../../settings/easyeffects-local.nix;
  settings = lib.recursiveUpdate (import ../../settings/easyeffects.nix)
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
    ) settings
  ));
  applySettings = pkgs.writeShellScript "easyeffects-nixos-settings" ''
    set -euo pipefail
    umask 077
    config_dir="''${XDG_CONFIG_HOME:-$HOME/.config}/easyeffects/db"
    ${pkgs.coreutils}/bin/mkdir -p "$config_dir"
    ${commands}
  '';
in {
  systemd.user.services.easyeffects = {
    description = "EasyEffects audio processing";
    wantedBy = [ "graphical-session.target" ];
    partOf = [ "graphical-session.target" "pipewire.service" ];
    wants = [ "pipewire.service" "wireplumber.service" ];
    after = [ "graphical-session.target" "pipewire.service" "wireplumber.service" ];
    serviceConfig = {
      ExecStartPre = "${applySettings}";
      ExecStart = "${effects}/bin/easyeffects --service-mode --hide-window";
      ExecStop = "${effects}/bin/easyeffects --quit";
      KillMode = "mixed";
      TimeoutStopSec = 10;
      Restart = "on-failure";
      RestartSec = 3;
    };
  };
}
