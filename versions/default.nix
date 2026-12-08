let
  updates = builtins.fromJSON (builtins.readFile ./updates.json);
in {
  packages = builtins.mapAttrs (name: value: value // (updates.${name} or {}))
    (import ./packages.nix);
  craft = map (app: app // (updates.${app.name} or {})) (import ./craft.nix);
  idea = (import ./idea.nix) // (updates.idea or {});
  labwc = (import ./labwc.nix) // (updates.labwc or {});
  system = import ./system.nix;
}
