{ pkgs }:
let
  spec = builtins.fromJSON (builtins.readFile ./dev-packages.json);
  resolve = key: pkgs.lib.attrByPath (pkgs.lib.splitString "." key) (throw "Unknown dependency ${key}") pkgs;
in pkgs.writeText "agent-desktop-dev" (builtins.toJSON {
  path = pkgs.lib.makeBinPath (map resolve spec.commands);
  pythonpath = "${resolve spec.python}/${pkgs.python3.sitePackages}";
  gi = pkgs.lib.makeSearchPath "lib/girepository-1.0" (map (k: pkgs.lib.getLib (resolve k)) spec.typelibs);
  python = pkgs.python3.interpreter;
})
