{ pkgs, ... }: {
  services.printing = {
    enable = true;
    drivers = map (name: pkgs.${name}) ((import ../../versions).byRole "printer");
  };
}
