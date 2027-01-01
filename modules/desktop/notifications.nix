{ pkgs, ... }:
let
  session = "wayland-session@${(import ../../versions).roles.compositor.name}.desktop.target";
  unit = "mosaic-memory-warning";
  warning = pkgs.writeShellApplication {
    name = unit;
    runtimeInputs = [ pkgs.gawk pkgs.coreutils pkgs.${(import ../../versions).roles.notifications.name} ];
    text = builtins.readFile ../../settings/notifications/memory-warning.sh;
  };
in {
  systemd.user.services.${unit} = {
    description = "Warn when the system is low on available RAM";
    after = [ session ];
    requisite = [ session ];
    partOf = [ session ];
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${warning}/bin/${unit}";
    };
  };

  systemd.user.timers.${unit} = {
    description = "Check available RAM in the desktop session";
    partOf = [ session ];
    wantedBy = [ session ];
    timerConfig = {
      OnActiveSec = "5s";
      OnUnitInactiveSec = "15s";
      AccuracySec = "1s";
    };
  };
}
