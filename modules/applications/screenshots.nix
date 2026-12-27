{ pkgs, ... }:
let
  # Labwc owns Alt+Z. Use the existing desktop portal for consent and source selection.
  firstRun = builtins.toJSON {
    main.hotkeys_enable_option = "disable_hotkeys";
    record.record_options.record_area_option = "portal";
    replay.record_options.record_area_option = "portal";
    streaming.record_options.record_area_option = "portal";
    screenshot.record_area_option = "portal";
  };
  overlay = pkgs.writeShellApplication {
    name = "mosaic-overlay";
    runtimeInputs = [ pkgs.coreutils pkgs.gpu-screen-recorder-ui ];
    text = ''
      if gsr-ui-cli status >/dev/null 2>&1; then
        exec gsr-ui-cli toggle-show
      fi

      dir="''${XDG_CONFIG_HOME:-$HOME/.config}/gpu-screen-recorder"
      if [[ ! -e "$dir/config_ui" ]]; then
        ( umask 077; mkdir -p "$dir" )
        ( set -C; umask 077; printf '%s\n' '${firstRun}' > "$dir/config_ui" )
      fi
      # GSR 2.0.1 only recognises a few layer-shell compositors. Labwc also
      # supports this protocol. Avoid the XWayland EGL crash on NVIDIA 620.
      desktop="''${XDG_CURRENT_DESKTOP:-labwc}"
      if [[ -n "''${WAYLAND_DISPLAY:-}" && "''${desktop,,}" == *labwc* ]]; then
        export XDG_CURRENT_DESKTOP="$desktop:river"
      fi
      exec gsr-ui launch-show
    '';
  };
in {
  environment.etc."xdg/flameshot/flameshot.ini".source = ../../settings/flameshot/flameshot.ini;
  environment.systemPackages = [ overlay ];
}
