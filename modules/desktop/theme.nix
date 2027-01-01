{ pkgs, mosaicDeclared, ... }: {
  programs.dconf.enable = true;
  programs.dconf.profiles.user.databases = [
  {
    lockAll = true;

    settings = (import ../../versions).shell.settings.dconf;
  }
  ];
  fonts.packages = (map (k: mosaicDeclared.${k}) ((import ../../versions).roles.fonts or [])) ++ (with pkgs; [
    (runCommand "calibri" {} ''
      mkdir -p "$out/share/fonts/truetype"
      cp ${vista-fonts}/share/fonts/truetype/calibri*.ttf "$out/share/fonts/truetype/"
    '')
  ]);
}
