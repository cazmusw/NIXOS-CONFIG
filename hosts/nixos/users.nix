{ lib, machine, ... }: {
  users.users.${machine.username} = {
    isNormalUser = true;
    description = machine.username;
    extraGroups = [ "networkmanager" "wheel" ];
  } // lib.optionalAttrs (machine ? uid) { inherit (machine) uid; }
    // lib.optionalAttrs (machine ? home) { inherit (machine) home; };
}
