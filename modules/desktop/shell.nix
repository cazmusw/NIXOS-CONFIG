{ lib, pkgs, desktopShell, ... }:
let
  session = "wayland-session@${apps.roles.compositor.name}.desktop.target";
  apps = import ../../versions;
  inherit (apps.shell) fileManager backend panel;
  alternatives = names: lib.concatMapStringsSep "|" lib.escapeRegex names;
  # Explicitly migrate old user defaults that override the system MIME configuration.
  migrateDefaults = pkgs.writeShellScript "desktopShell-mime-defaults" ''
    mimeapps="''${XDG_CONFIG_HOME:-$HOME/.config}/mimeapps.list"
    [ -r "$mimeapps" ] || exit 0
    ${pkgs.gawk}/bin/awk '
      /^\[/ { section = $0 }
      section == "[Default Applications]" && /^inode\/directory=(${alternatives apps.shell.previousManagers})(;|$)/ {
        print "inode/directory ${fileManager}"
      }
      /^text\/plain=/ {
        old_code = /^text\/plain=(${alternatives apps.shell.previousEditors})(;|$)/
        if (section == "[Default Applications]") {
          text_default = 1
          code_default = old_code
        } else if (section == "[Added Associations]") {
          code_added = old_code
        }
      }
      END {
        ${if apps ? editor then ''if (code_default || (!text_default && code_added)) print "text/plain ${apps.editor.name}.desktop"'' else ""}
      }
    ' "$mimeapps" | while read -r type desktop; do
      ${pkgs.glib.bin}/bin/gio mime "$type" "$desktop"
    done
  '';
  sessionService = {
    after = [ session "graphical-session.target" "wayland-session-waitenv.service" ];
    partOf = [ session "graphical-session.target" ];
    requisite = [ session ];
    wantedBy = [ session ];
    unitConfig = {
      StartLimitIntervalSec = 30;
      StartLimitBurst = 3;
    };
  };
in
{
  environment.systemPackages = [ desktopShell ];
  services.dbus.packages = [ desktopShell ];

  xdg.mime = {
    enable = true;
    defaultApplications."inode/directory" = fileManager;
  };

  systemd.user.services.${backend} = sessionService // {
    description = "Mosaic Shell backend";
    environment.MOSAIC_BLUETOOTH_PAIRING = "1";
    serviceConfig = {
      ExecStart = "${desktopShell}/bin/${backend}";
      KillMode = "process";
      Restart = "on-failure";
      RestartSec = 1;
    };
  };

  systemd.user.services.${panel} = sessionService // {
    description = "Mosaic Shell panel and Dock";
    # GIO resolves desktop entries' Exec and TryExec against the desktop session PATH.
    enableDefaultPath = false;
    wants = [ "${backend}.service" ];
    after = sessionService.after ++ [ "${backend}.service" ];
    serviceConfig = {
      ExecStartPre = "-${migrateDefaults}";
      ExecStart = "${desktopShell}/bin/${panel}";
      # Applications launched through GIO can share this cgroup.
      OOMPolicy = "continue";
      KillMode = "process";
      Restart = "on-failure";
      RestartSec = 1;
    };
  };
}
