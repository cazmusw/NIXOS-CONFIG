let
  apps = builtins.fromJSON (builtins.readFile ../settings/package-sources.json);
  grouped = builtins.filter (name: apps.packages.${name} ? group)
    (builtins.attrNames apps.packages);
in apps // {
  inherit grouped;
  download = entry: builtins.replaceStrings
    [ "{repo}" "{name}" "{version}" ]
    [ (entry.repo or "") (entry.name or "") (entry.version or entry.expectedVersion) ]
    entry.url;
  byRole = role: builtins.filter (name: (apps.packages.${name}.role or null) == role)
    (builtins.attrNames apps.packages);
  has = name: apps.packages ? ${name} || apps.choices ? ${name};
  roles = builtins.listToAttrs (builtins.concatMap (name:
    let cfg = apps.packages.${name};
    in if cfg ? role then [{ name = cfg.role; value = cfg // { inherit name; }; }] else []
  ) (builtins.attrNames apps.packages));
  system = import ./system.nix;
}
