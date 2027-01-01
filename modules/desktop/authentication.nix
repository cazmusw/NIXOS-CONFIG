{ pkgs, lib, mosaicDeclared, mosaicSelected, ... }:
let apps = (import ../../versions).packages;
in {
  programs.git = lib.mkIf (apps ? git) {
    package = mosaicSelected.git or mosaicDeclared.git;
    enable = true;
    config.credential.${apps.git.settings.credentialHost}.helper =
      "${pkgs.callPackage ./git-credential-libsecret.nix {}}/bin/git-credential-libsecret";
  };
  security.polkit.enable = true;
  security.pam.services.swaylock = {};
  security.pam.services.greetd.enableGnomeKeyring = true;
  services.gnome.gnome-keyring.enable = true;
  systemd.user.services.quick-polkit-agent = {
    description = "Polkit authentication agent";
    wantedBy = [ "graphical-session.target" ];
    after = [ "graphical-session.target" ];
    partOf = [ "graphical-session.target" ];
    serviceConfig = {
      ExecStart = "${pkgs.polkit_gnome}/libexec/polkit-gnome-authentication-agent-1";
      Restart = "on-failure";
    };
  };
}
