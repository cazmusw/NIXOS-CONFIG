{ pkgs, vibeshell, ... }:
let
  session = "wayland-session@labwc.desktop.target";
  data = import ../../versions;
  settings = data.shell.settings;
  fileManager = if builtins.match "[A-Za-z0-9._+-]+[.]desktop" settings.fileManager != null
    then settings.fileManager else throw "Invalid file manager desktop ID";
  # Explicitly migrate old user defaults that override the system MIME configuration.
  migrateDefaults = pkgs.writeShellScript "vibeshell-mime-defaults" ''
    mimeapps="''${XDG_CONFIG_HOME:-$HOME/.config}/mimeapps.list"
    [ -r "$mimeapps" ] || exit 0
    ${pkgs.gawk}/bin/awk '
      /^\[/ { section = $0 }
      section == "[Default Applications]" && /^inode\/directory=(thunar\.desktop|org\.xfce\.Thunar\.desktop)(;|$)/ {
        print "inode/directory ${fileManager}"
      }
      /^text\/plain=/ {
        old_code = /^text\/plain=(code\.desktop|com\.visualstudio\.code\.desktop)(;|$)/
        if (section == "[Default Applications]") {
          text_default = 1
          code_default = old_code
        } else if (section == "[Added Associations]") {
          code_added = old_code
        }
      }
      END {
        ${pkgs.lib.optionalString (data.editor != null && builtins.elem "text/plain" data.editor.mimeTypes) ''if (code_default || (!text_default && code_added)) print "text/plain ${data.editor.name}.desktop"''}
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
  environment.systemPackages = [ vibeshell ];
  services.dbus.packages = [ vibeshell ];

  xdg.mime = {
    enable = true;
    defaultApplications."inode/directory" = fileManager;
  };

  systemd.user.services.mosaic-services = sessionService // {
    description = "Mosaic Shell backend";
    environment.MOSAIC_BLUETOOTH_PAIRING = if settings.bluetoothPairing then "1" else "0";
    serviceConfig = {
      ExecStart = "${vibeshell}/bin/mosaic-services";
      KillMode = "process";
      Restart = "on-failure";
      RestartSec = 1;
    };
  };

  systemd.user.services.mosaic-shell = sessionService // {
    description = "Mosaic Shell panel and Dock";
    # GIO resolves desktop entries' Exec and TryExec against the UWSM session PATH.
    enableDefaultPath = false;
    wants = [ "mosaic-services.service" ];
    after = sessionService.after ++ [ "mosaic-services.service" ];
    serviceConfig = {
      ExecStartPre = "-${migrateDefaults}";
      ExecStart = "${vibeshell}/bin/mosaic-shell";
      # Applications launched through GIO can share this cgroup.
      OOMPolicy = "continue";
      KillMode = "process";
      Restart = "on-failure";
      RestartSec = 1;
    };
  };
}
