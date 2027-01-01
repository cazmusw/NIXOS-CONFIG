{ lib, pkgs, ... }:
let
  inherit ((import ../../versions)) roles;
  inherit (roles) recorder;
  capture = roles.capture.name;
  compositor = roles.compositor.name;
  firstRun = builtins.toJSON {
    main.hotkeys_enable_option = "disable_hotkeys";
    record.record_options.record_area_option = "portal";
    replay.record_options.record_area_option = "portal";
    streaming.record_options.record_area_option = "portal";
    screenshot.record_area_option = "portal";
  };
  overlay = pkgs.writeShellApplication {
    name = recorder.wrapper;
    runtimeInputs = [ pkgs.coreutils pkgs.${recorder.name} ];
    text = ''
      if ${recorder.control} status >/dev/null 2>&1; then
        exec ${recorder.control} toggle-show
      fi

      dir="''${XDG_CONFIG_HOME:-$HOME/.config}/${recorder.directory}"
      if [[ ! -e "$dir/config_ui" ]]; then
        ( umask 077; mkdir -p "$dir" )
        ( set -C; umask 077; printf '%s\n' '${firstRun}' > "$dir/config_ui" )
      fi
      # Advertise a supported layer-shell session on this compositor.
      desktop="''${XDG_CURRENT_DESKTOP:-${compositor}}"
      if [[ -n "''${WAYLAND_DISPLAY:-}" && "''${desktop,,}" == *${compositor}* ]]; then
        export XDG_CURRENT_DESKTOP="$desktop:${recorder.fallback}"
      fi
      exec ${recorder.command} launch-show
    '';
  };
in {
  environment.etc = lib.optionalAttrs (roles ? capture) {
    "xdg/${capture}/${capture}.ini".source = ../../settings + "/${capture}/${capture}.ini";
  };
  environment.systemPackages = lib.optional (roles ? recorder) overlay;
}
