{ lib, pkgs, mosaicDeclared, mosaicSelected, ... }:
let
  data = import ../../versions;
  makeImage = import ./declared-appimages.nix { inherit pkgs lib; };
  archive = import ./declared-editor.nix { inherit pkgs lib; inherit (data) editor; };
  mime = desktop: types: map (name: { inherit name; value = desktop; }) types;
  types = lib.concatMap (c: mime c.desktopId (c.mimeTypes or [])) (builtins.attrValues data.packages)
    ++ lib.concatMap (a: mime "${a.name}.desktop" (a.settings.defaultMimeTypes or [])) data.appImages
    ++ lib.optionals (data.editor != null) (mime "${data.editor.name}.desktop" data.editor.mimeTypes);
  mappings = builtins.listToAttrs types;
in {
  imports = [ ./integrations.nix ] ++ map (m: ../.. + ("/" + m.path))
    (builtins.filter (m: m.enabled) data.modules);

  programs = lib.mapAttrs (_: key: let settings = data.packages.${key}.settings or {}; in {
    enable = true;
    package = mosaicSelected.${key} or mosaicDeclared.${key};
  } // lib.optionalAttrs (settings ? policies) { inherit (settings) policies; }) data.programs;

  environment.systemPackages = lib.concatMap (a: let v = makeImage a; in [ v.package v.desktop ]) data.appImages
    ++ lib.optionals (data.editor != null) [ archive.desktopPackage archive.package ];
  xdg.mime.enable = true;
  xdg.mime.defaultApplications = if builtins.length types == builtins.length (builtins.attrNames mappings)
    then mappings else throw "Multiple package records set a default for the same MIME type";
}
