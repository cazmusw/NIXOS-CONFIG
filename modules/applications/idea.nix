{lib, pkgs, ...}: let
  editor=(import ../../versions).idea;
  outputs=import ./declared-editor.nix {inherit lib pkgs editor;};
in lib.mkIf (editor != null) {
  xdg.mime.defaultApplications = lib.genAttrs editor.mimeTypes (_: "${editor.name}.desktop");
  environment.systemPackages = [outputs.desktopPackage outputs.package];
}
