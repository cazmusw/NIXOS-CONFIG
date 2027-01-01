# Fixed operations only. The manifest contains no Nix/shell expressions or
# arbitrary executable paths. Release templates are data, never shell commands.
{lib, prev, inputs, sets, system}:
let
  b = builtins;
  bad = msg: throw "Mosaic recipe: ${msg}";
  ok = test: msg: v: if test then v else bad msg;
  token = v: b.isString v && b.match "[A-Za-z0-9._+-]+" v != null && !b.elem v ["." ".."];
  version = v: ok (token v) "invalid version" v;
  url = v: ok (b.isString v && b.match "https://[A-Za-z0-9._~%/:?&=+#,@-]+" v != null) "expected HTTPS release URL" v;
  hash = v: ok (b.isString v && (b.match "sha256-[A-Za-z0-9+/]{43}=" v != null || b.match "[a-fA-F0-9]{64}" v != null)) "invalid SHA-256" v;
  release = cfg: let r=cfg.release; in { version=version r.version; url=url r.url; hash=hash r.hash; };
  attr = c: c.attribute or c.key;
  srcInput = c: inputs.${c.input};
  builder = c: sets.${c.builderSource or c.source} or (bad "unknown builder source");
  template = form: ver: tool: url (lib.replaceStrings ["{version}" "{toolName}"] [ver tool] form);
  # These trusted installation-time descriptors are not read from the editable
  # project manifest. A new approved recipe of the same interface is just data.
  baseline = b.fromJSON (b.readFile ../versions/legacy-package-baseline.json);
  trusted = b.attrValues baseline.packages;
  descriptor = kind: c: lib.findFirst (r: (r.type or null)==kind && (r.recipe or null)==c.recipe)
    (bad "recipe not in the approved installation-time allowlist") trusted;
  allowRecipe = kind: c: let r=descriptor kind c; in ok (b.pathExists ("${srcInput c}/${r.recipe}"))
    "approved recipe missing from selected source" ("${srcInput c}/${r.recipe}");
in {
  nixpkgs = _: pkg: pkg;
  appimage = c: pkg: let r=release c; in pkg.overrideAttrs (_: {
    inherit (r) version;
    src=prev.appimageTools.extract { pname=attr c; inherit (r) version; src=prev.fetchurl {inherit (r) url hash;};};
  });
  archive = c: pkg: let r=release c; buildNumber=version c.release.buildNumber; in pkg.overrideAttrs (old: {
    inherit (r) version; passthru=(old.passthru or {}) // {inherit buildNumber;}; src=prev.fetchurl {inherit (r) url hash;};
  });
  github = c: pkg:
    let bits=lib.splitString "/" c.repo; ver=version c.release.version;
        allowed = lib.concatMap (r: b.concatLists (b.attrValues (r.patches or {}))) trusted;
        patches=map (p: ok (b.elem p allowed && b.pathExists ("${inputs.vibeshell.outPath}/${p}")) "unapproved compositor patch" "${inputs.vibeshell.outPath}/${p}")
          ((c.patches or {}).${ver} or []);
    in ok (b.length bits == 2 && b.all token bits) "invalid repository" (pkg.overrideAttrs (old: {
      version=ver; src=sets.${c.source}.fetchFromGitHub { owner=b.elemAt bits 0; repo=b.elemAt bits 1; tag=ver; hash=hash c.release.hash;};
      patches=(old.patches or []) ++ patches;
    }));
  fetchzip = c: pkg: let ver=version c.expectedVersion; in pkg.overrideAttrs (old: {
    version=ver; src=prev.fetchzip {url=template c.urlTemplate ver "";hash=hash c.archiveHash;};
    meta=old.meta // lib.optionalAttrs (c ? changelogTemplate) {changelog=template c.changelogTemplate ver "";};
  });
  tarball = c: pkg:
    let ver=version c.expectedVersion; toolName=version (lib.replaceStrings ["{version}"] [ver] (c.toolNameTemplate or "{version}"));
        archive=prev.fetchurl {url=template c.urlTemplate ver toolName;sha256=hash c.archiveHash;};
        replace = c.replace or null;
    in ok (replace == null || ((replace.from or null) == "{toolName}" && token (replace.to or null))) "invalid fixed rename"
      (pkg.overrideAttrs (_: {
        version=ver; src=prev.runCommand "${toolName}-source" {} ''
          mkdir "$out"
          tar -xzf ${archive} -C "$out" --strip-components=1
        '';
      } // lib.optionalAttrs (replace != null) {preFixup= ''
          substituteInPlace "$steamcompattool/compatibilitytool.vdf" \
            --replace-fail "${toolName}" "${replace.to}"
        ''; }));
  sourceOverride = c: pkg:
    let recipe=allowRecipe "sourceOverride" c; args=c.arguments or {}; r=c.release;
        data={version=version r.version;src={url=url r.src.url;hash=hash r.src.hash;};};
    in ok (args == ((descriptor "sourceOverride" c).arguments or {})) "unsupported recipe arguments" (((builder c).callPackage recipe args).overrideAttrs (old:
      lib.optionalAttrs (system == "x86_64-linux" && lib.versionOlder pkg.version data.version) {
        passthru=old.passthru // {source=old.passthru.source // data;};
      }));
  binaryRecipe = c: pkg:
    let recipe=allowRecipe "binaryRecipe" c;
    in (builder c).callPackage recipe ((release c) // {pname=attr c; inherit (pkg) meta; passthru={};});
}
