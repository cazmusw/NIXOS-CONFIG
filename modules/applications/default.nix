{ lib, mosaicDeclared, ... }:
let
  data=import ../../versions;
  types=lib.concatMap (key: let c=data.packages.${key}; in map (mime: {name=mime;value=c.desktopId;}) (c.mimeTypes or []))
    (builtins.attrNames data.packages);
  mappings=builtins.listToAttrs types;
  steam=data.programs.steam or null;
in {
  imports = map (m: ../.. + ("/" + m.path)) (builtins.filter (m: m.enabled) data.modules);
  xdg.mime.defaultApplications = if builtins.length types == builtins.length (builtins.attrNames mappings)
    then mappings else throw "Multiple package records set a default for the same MIME type";
  programs.steam = lib.mkIf (steam != null) {enable=true; package=mosaicDeclared.${steam};};
}
