# Only typed v2 records are accepted. Views below are derived, never loaded separately.
doc:
let
  b = builtins;
  fail = msg: throw "Mosaic package-sources.json: ${msg}";
  ensure = cond: msg: value: if cond then value else fail msg;
  apps = doc.applications;
  keysOf = test: b.filter (k: test apps.${k}) (b.attrNames apps);
  select = test: fn: b.listToAttrs (map (k: {name=k; value=fn k apps.${k};}) (keysOf test));
  byType = t: select (x: x.type == t) (_: x: b.removeAttrs x ["type"]);
  singleton = t: key: let items=byType t; in
    ensure (b.attrNames items == [] || b.attrNames items == [key]) "invalid ${t} identifier" (items.${key} or null);
  special = ["local" "appimage" "editor" "shell" "updater" "runtime" "selection"];
  kind = t: if t == "package" then "nixpkgs" else if t == "appimageOverride" then "appimage" else t;
  named = t: b.attrValues (b.mapAttrs (name: x: x // {inherit name;}) (byType t));
  editors = named "editor";
  raw = doc // {
    packages = select (x: !(b.elem x.type special)) (_: x:
      (b.removeAttrs x ["channelOverride"]) // {type=kind x.type;});
    choices = select (x: x ? channelOverride || x.type == "selection")
      (_: x: if x.type == "selection" then x.source else x.channelOverride);
    local = byType "local";
    appImages = named "appimage";
    editor = ensure (b.length editors <= 1) "multiple editors" (if editors == [] then null else b.head editors);
  };
  attr = value: b.isString value && b.match "[a-zA-Z0-9_+-]+([.][a-zA-Z0-9_+-]+)*" value != null;
  group = v: b.isString v && b.stringLength v <= 512 && b.match "[^[:cntrl:]]+" v != null && b.match "[ ]*" v == null;
  safeName = name: b.isString name && b.match "[a-zA-Z0-9_+-]+" name != null;
  types = b.fromJSON (b.readFile ./package-types.json);
  packages = b.mapAttrs (name: cfg:
    ensure (attr name && b.isAttrs cfg && attr (cfg.attribute or name)
      && safeName (cfg.source or "stable") && b.elem (cfg.type or "nixpkgs") types
      && (!(cfg ? group) || group cfg.group) && (!(cfg ? role) || safeName cfg.role)
      && (!(cfg ? program) || b.elem cfg.program ["firefox" "java" "steam"])
      && (!(cfg ? mimeTypes) || (b.isList cfg.mimeTypes && b.isString (cfg.desktopId or null)
        && b.match "[A-Za-z0-9._+-]+[.]desktop" cfg.desktopId != null &&
        b.all (s: b.isString s && b.match "[A-Za-z0-9.+-]+/[A-Za-z0-9.+_-]+" s != null) cfg.mimeTypes))
      && (!(cfg ? order) || b.isInt cfg.order) && (!(cfg ? priority) || b.isInt cfg.priority))
      "invalid packages.${name}" (cfg // { source = cfg.source or "stable"; })
  ) (raw.packages or {});
  keys = b.attrNames packages;
  orderKeys = xs: b.sort (a: z: let x=packages.${a}.order or 100000; y=packages.${z}.order or 100000;
    in x < y || (x == y && a < z)) xs;
  byField = f: b.mapAttrs (_: orderKeys) (b.groupBy (key: packages.${key}.${f})
    (b.filter (key: b.hasAttr f packages.${key}) keys));
  programs = b.mapAttrs (program: xs: ensure (b.length xs == 1) "conflicting program ${program}: ${b.concatStringsSep ", " xs}" (b.head xs)) (byField "program");
  roleMap = byField "role";
  roles = ensure (b.length (roleMap.compositor or []) == 1) "expected one compositor provider: ${b.concatStringsSep ", " (roleMap.compositor or [])}"
    (b.mapAttrs (r: providers: ensure (b.elem r ["fonts" "printers"] || b.length providers == 1)
      "duplicate role ${r}: ${b.concatStringsSep ", " providers}" providers) roleMap);
  protected = name: let cfg = packages.${name} or {}; in
    (cfg.type or "nixpkgs") != "nixpkgs" || cfg ? expectedVersion || cfg ? attribute || cfg ? role
    || (b.hasAttr name packages && !(cfg ? group));
  choices = b.mapAttrs (name: src: ensure (attr name && b.elem src ["stable" "unstable"] && !(protected name))
    "unsupported or protected choice: ${name}" src) (raw.choices or {});
  ordered = name: values: ensure (b.isList values && b.length values == b.length (b.attrNames
    (b.listToAttrs (map (s: {name=s;value=true;}) values)))) "duplicate ${name}" values;
  mods = section: items: let
    trusted = if section == "modules" then [
      "modules/applications/packages.nix" "modules/applications/printing.nix" "modules/compatibility/proton.nix"
    ] else map (name: "modules/desktop/" + name)
      ["session.nix" "authentication.nix" "portals.nix" "theme.nix" "labwc.nix" "notifications.nix" "vibeshell.nix"];
  in
    ensure (b.isList items && b.length items == b.length (ordered section (map (m: m.path) items)))
      "bad module list: ${section}" (map (m: let path=m.path; req=m.requires or [];
      in ensure (b.elem path trusted && b.isList req && b.all attr req) "invalid module: ${path}" (m // {
        requires = req; enabled = b.all (r: b.hasAttr r apps) req;
      })) items);
  validHash = x: b.isString x && (b.match "sha256-[A-Za-z0-9+/]{43}=" x != null || b.match "[a-fA-F0-9]{64}" x != null);
  releaseToken = s: b.isString s && b.match "[A-Za-z0-9._+-]+" s != null && !b.elem s ["." ".."];
  validApp = a: b.isAttrs a && safeName a.name && group a.title && safeName a.category &&
    releaseToken a.version && validHash a.sha256 && b.isString a.urlTemplate &&
    b.match "https://[A-Za-z0-9._~%/:?&=+#,@{}-]+" a.urlTemplate != null;
  images = raw.appImages or [];
  editor = if (raw.editor or null) == null then null else ensure (validApp raw.editor && attr raw.editor.attribute &&
    releaseToken raw.editor.buildNumber && b.isList raw.editor.mimeTypes &&
    b.all (s: b.isString s && b.match "[A-Za-z0-9.+-]+/[A-Za-z0-9.+_-]+" s != null) raw.editor.mimeTypes)
    "invalid editor release, URL, or MIME configuration" raw.editor;
  validFrontend = g: let
    source = x: b.match "https://[A-Za-z0-9._~%/:?&=+#,@-]+" x.url != null && validHash x.hash;
  in b.isAttrs g && source g.source && source g.tool && validHash g.dependenciesHash &&
    b.match "@?[A-Za-z0-9._+-]+(/[A-Za-z0-9._+-]+)?" g.workspace != null &&
    b.isList g.directory && g.directory != [] && b.all releaseToken g.directory &&
    b.all releaseToken g.prepare && safeName g.channel && safeName g.appDirectory &&
    safeName g.sidecar && attr g.node && attr g.runtime &&
    b.all (key: b.match "[A-Z_][A-Z_0-9]*" key != null && b.isString g.environment.${key})
      (b.attrNames g.environment);
  local = b.mapAttrs (k: item: ensure (attr k && !(item ? recipe) &&
    b.elem item.builder ["binaryBundle" "embeddedAppImage" "linuxBinary"] && safeName item.pname &&
    (!(item ? frontend) || (item.builder == "linuxBinary" && item ? desktop && validFrontend item.frontend)) &&
    releaseToken item.release.version && validHash item.release.hash &&
    b.match "https://[A-Za-z0-9._~%/:?&=+#,@{}-]+" item.urlTemplate != null)
    "invalid local builder: ${k}" item) raw.local;
  result = {
    inherit packages choices roles programs protected local editor; groups = byField "group";
    libraries = ensure (b.all attr (raw.libraries or [])) "invalid library attribute" (ordered "libraries" (raw.libraries or []));
    modules = mods "modules" (raw.modules or []);
    desktopModules = mods "desktopModules" (raw.desktopModules or []);
    applications = apps;
    shell = singleton "shell" "mosaic-shell-tools";
    updater = singleton "updater" "mosaic-updater";
    runtime = singleton "runtime" "proton-wineland";
    appImages = ensure (b.isList images && b.all validApp images &&
      b.length images == b.length (ordered "appImages.name" (map (a: a.name) images))) "invalid AppImage list" images;
    labwc = let c=packages.${b.head roles.compositor}; in c.release or {version=null;};
    system = import ./system.nix;
  };
  valid = k: let x=apps.${k}; in attr k && b.isAttrs x && x ? type &&
    b.elem x.type (special ++ ["package" "appimageOverride"] ++ b.filter (t: !(b.elem t ["nixpkgs" "appimage"])) types)
    && (x.type != "selection" || b.attrNames x == ["source" "type"])
    && (!(b.elem x.type ["appimage" "editor"]) || !(x ? name))
    && (x.type != "runtime" || (k == "proton-wineland" && releaseToken x.version && validHash x.sha256))
    && (x.type != "updater" || (k == "mosaic-updater" && releaseToken x.version))
    && (x.type != "shell" || k == "mosaic-shell-tools")
    && (!(x ? settings) || b.isAttrs x.settings)
    && (!(x ? channelOverride) || x.type == "package");
in ensure (b.isAttrs doc && (doc.formatVersion or null) == 2 && b.isAttrs (doc.applications or null)
  && b.all (k: !(b.hasAttr k doc)) ["packages" "choices" "local" "appImages" "editor" "shell" "updater" "runtime"]
  && b.all valid (b.attrNames apps)) "expected formatVersion 2 and typed applications" result
