{ pkgs, ... }:
let
  inherit ((import ../../versions).roles) compositor greeter session;
in {
  programs.${compositor.name}.enable = true;
  programs.${session.name} = {
    enable = true;
    waylandCompositors.${compositor.name} = {
      prettyName = compositor.label;
      binPath = "/run/current-system/sw/bin/${compositor.name}";
    };
  };
  services.greetd = {
    enable = true;
    settings.default_session = {
      command = "${pkgs.${greeter.name}}/bin/${greeter.name} --time --cmd '${pkgs.${session.name}}/bin/${session.name} start -- ${compositor.name}.desktop'";
      user = "greeter";
    };
  };
}
