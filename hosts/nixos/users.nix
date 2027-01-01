{ name, uid, home, wheel }:
{ lib, ... }: {
  users.users.${name} = {
    inherit uid home;
    isNormalUser = true;
    extraGroups = [ "networkmanager" ] ++ lib.optional wheel "wheel";
  };
}
