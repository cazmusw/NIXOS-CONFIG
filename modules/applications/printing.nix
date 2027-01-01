{ pkgs, mosaicDeclared, ... }: {
  services.printing = {
    enable = true;
    drivers = map (key: mosaicDeclared.${key}) ((import ../../versions).roles.printers or []);
  };
}
