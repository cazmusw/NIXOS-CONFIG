{ lib, pkgs, ... }:
let
  inherit ((import ../../versions)) roles;
  inherit (roles) vcs;
in {
  programs = lib.optionalAttrs (roles ? vcs) {
    ${vcs.name} = {
      enable = true;
      config.credential."https://github.com".helper =
        "${pkgs.callPackage (./. + "/${vcs.recipe}") { inherit vcs; }}/bin/${vcs.helper}";
    };
  };
  security.polkit.enable = true;
  security.pam.services = { greetd.enableGnomeKeyring = true; }
    // lib.optionalAttrs (roles ? lock) { ${roles.lock.name} = {}; };
  services.gnome.gnome-keyring.enable = true;
  systemd.user.services.quick-polkit-agent = {
    description = "Polkit authentication agent";
    wantedBy = [ "graphical-session.target" ];
    after = [ "graphical-session.target" ];
    partOf = [ "graphical-session.target" ];
    serviceConfig = {
      ExecStart = "${pkgs.${roles.agent.name}}/${roles.agent.executable}";
      Restart = "on-failure";
    };
  };
}
