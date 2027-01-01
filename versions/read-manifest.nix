# The frozen graph is consulted only for a pre-v1 channel-selection document.
# A structured manifest is authoritative: removing a package does not resurrect it.
doc:
let
  b = builtins;
  fail = msg: throw "Mosaic package-sources.json: ${msg}";
  ensure = cond: msg: value: if cond then value else fail msg;
  baseline = b.fromJSON (b.readFile ./legacy-package-baseline.json);
  sections = ["packages" "choices" "local" "appImages" "editor" "shell" "libraries" "modules" "desktopModules" "updater"];
  structured = b.isAttrs doc && (doc ? formatVersion || b.any (k: b.hasAttr k doc && !b.isString doc.${k}) sections);
  fingerprints = b.fromJSON (b.readFile ./legacy-package-inputs.json);
  oldMatches = b.all (key: let file=../. + ("/" + key); in b.pathExists file
    && b.hashFile "sha256" file == fingerprints.${key}) (b.attrNames fingerprints);
  raw = if structured && doc ? packages then doc else
    ensure oldMatches "custom legacy sources require explicit migration" (baseline // (if structured then doc else {choices=doc;}));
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
  mods = section: items: let trusted = map (x: x.path) baseline.${section}; in
    ensure (b.isList items && b.length items == b.length (ordered section (map (m: m.path) items)))
      "bad module list: ${section}" (map (m: let path=m.path; req=m.requires or [];
      in ensure (b.elem path trusted && b.isList req && b.all attr req) "invalid module: ${path}" (m // {
        requires = req; enabled = b.all (r: b.hasAttr r packages || b.hasAttr r choices) req;
      })) items);
  validHash = x: b.isString x && (b.match "sha256-[A-Za-z0-9+/]{43}=" x != null || b.match "[a-fA-F0-9]{64}" x != null);
  releaseToken = s: b.isString s && b.match "[A-Za-z0-9._+-]+" s != null && !b.elem s ["." ".."];
  validApp = a: b.isAttrs a && safeName a.name && group a.title && safeName a.category &&
    releaseToken a.version && validHash a.sha256 && b.isString a.urlTemplate &&
    b.match "https://[A-Za-z0-9._~%/:?&=+#,@{}-]+" a.urlTemplate != null;
  images = raw.appImages or [];
  editor = if (raw.editor or null) == null then null else ensure (validApp raw.editor &&
    releaseToken raw.editor.buildNumber && b.isList raw.editor.mimeTypes &&
    b.all (s: b.isString s && b.match "[A-Za-z0-9.+-]+/[A-Za-z0-9.+_-]+" s != null) raw.editor.mimeTypes)
    "invalid editor release, URL, or MIME configuration" raw.editor;
  local = b.mapAttrs (k: item: ensure (attr k && b.elem item.recipe (map (v: v.recipe) (b.attrValues baseline.local)))
    "unapproved local recipe: ${k}" item) (raw.local or {});
  result = {
    inherit packages choices roles programs protected local editor; groups = byField "group";
    libraries = ensure (b.all attr (raw.libraries or [])) "invalid library attribute" (ordered "libraries" (raw.libraries or []));
    modules = mods "modules" (raw.modules or []);
    desktopModules = mods "desktopModules" (raw.desktopModules or []);
    shell = raw.shell or baseline.shell; updater = raw.updater or baseline.updater;
    craft = ensure (b.isList images && b.all validApp images &&
      b.length images == b.length (ordered "appImages.name" (map (a: a.name) images))) "invalid AppImage list" images;
    idea = editor;
    labwc = let c=packages.${b.head roles.compositor}; in c.release or {version=null;};
    system = import ./system.nix;
  };
in ensure (b.isAttrs doc && (raw.formatVersion or 1) == 1 && b.isAttrs (raw.packages or {}) &&
  b.isAttrs (raw.choices or {})) "unsupported document or formatVersion" result
