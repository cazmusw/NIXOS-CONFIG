{ lib, ... }:
let
  apps = import ../../versions;
  entries = builtins.attrValues apps.packages;
  modules = lib.concatMap (cfg:
    lib.optional (cfg ? module && builtins.all apps.has (cfg.requires or [])) cfg.module
  ) entries;
  programs = builtins.filter (cfg: cfg ? program) entries;
in {
  imports = map (path: ./. + "/${path}")
    (apps.modules ++ modules ++ lib.optional (apps ? editor) apps.editor.module);

  programs = builtins.listToAttrs (map (cfg: {
    name = cfg.program;
    value.enable = true;
  }) programs);

  xdg.mime.defaultApplications = lib.mkMerge (map (cfg:
    lib.genAttrs (cfg.mimeTypes or []) (_: cfg.desktop)
  ) (entries ++ apps.appImages));
}
