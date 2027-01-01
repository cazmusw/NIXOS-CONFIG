{ lib, pkgs, mosaicDeclared, mosaicSelected, ... }:
let
  data = import ../../versions;
  apps = data.packages;
  package = key: mosaicSelected.${key} or mosaicDeclared.${key};
  token = name: if builtins.isString name && builtins.match "[A-Za-z0-9_][A-Za-z0-9_+.-]*" name != null
    then name else throw "Invalid integration identifier";
  withFeature = field: lib.filterAttrs (_: app: app ? ${field}) apps;
  configure = name: settings: let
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
                --file "$config_dir"/${if builtins.match "[A-Za-z0-9_+-]+" file != null then lib.escapeShellArg file else throw "Invalid KConfig filename"} \
                ${groupFlags} --key ${lib.escapeShellArg key} ${valueFlags}
            ''
          ) values
        ) groups
      ) settings
    ));
  in pkgs.writeShellScript "${name}-nixos-settings" ''
    set -euo pipefail
    umask 077
    config_dir="''${XDG_CONFIG_HOME:-$HOME/.config}/${name}/db"
    ${pkgs.coreutils}/bin/mkdir -p "$config_dir"
    ${commands}
  '';
  launcher = key: app: let
    spec = lib.mapAttrs (_: token) app.toggleLauncher;
    firstRun = builtins.toJSON app.settings.firstRun;
  in pkgs.writeShellApplication {
    name = spec.name;
    runtimeInputs = [ pkgs.coreutils (package key) ];
    text = ''
      if ${spec.controller} ${spec.status} >/dev/null 2>&1; then
        exec ${spec.controller} ${spec.toggle}
      fi

      dir="''${XDG_CONFIG_HOME:-$HOME/.config}/${spec.configDir}"
      if [[ ! -e "$dir/${spec.configFile}" ]]; then
        ( umask 077; mkdir -p "$dir" )
        ( set -C; umask 077; printf '%s\n' ${lib.escapeShellArg firstRun} > "$dir/${spec.configFile}" )
      fi
      desktop="''${XDG_CURRENT_DESKTOP:-${spec.desktop}}"
      if [[ -n "''${WAYLAND_DISPLAY:-}" && "''${desktop,,}" == *${spec.desktop}* ]]; then
        export XDG_CURRENT_DESKTOP="$desktop:${spec.alias}"
      fi
      exec ${spec.executable} ${spec.launch}
    '';
  };
  service = key: app: let
    name = token key;
    spec = app.userService;
    executable = "${package key}/bin/${name}";
    target = "graphical-session.target";
  in {
    inherit (spec) description;
    wantedBy = [ target ];
    partOf = [ target ] ++ (spec.partOf or []);
    wants = spec.requires or [];
    after = [ target ] ++ (spec.requires or []);
    serviceConfig = {
      ExecStart = "${executable} ${lib.escapeShellArgs app.settings.arguments}";
      KillMode = "mixed";
      TimeoutStopSec = 10;
      Restart = "on-failure";
      RestartSec = 3;
    } // lib.optionalAttrs (app.settings ? database) {
      ExecStartPre = toString (configure name app.settings.database);
    } // lib.optionalAttrs (spec ? stopArguments) {
      ExecStop = "${executable} ${lib.escapeShellArgs spec.stopArguments}";
    };
  };
in {
  environment.etc = lib.mapAttrs' (key: app:
    lib.nameValuePair "xdg/${token key}/${token key}.ini" { text = app.settings.ini; }
  ) (lib.filterAttrs (_: app: app.settings ? ini) (withFeature "settings"));
  environment.systemPackages = lib.mapAttrsToList launcher (withFeature "toggleLauncher");
  systemd.user.services = lib.mapAttrs service (withFeature "userService");
}
