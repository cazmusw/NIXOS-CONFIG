{ inputs, system, versions ? import ../versions }:
final: prev:
let
  lib = inputs.nixpkgs.lib;
  channels = { stable = "nixpkgs"; unstable = "nixpkgs-unstable"; };
  sources = builtins.mapAttrs (_: input: import input {
    inherit system;
    config.allowUnfree = true;
  }) (builtins.removeAttrs inputs [ "self" ]);

  resolve = name: cfg:
    let
      source = channels.${cfg.source} or cfg.source;
      packages = if source == "nixpkgs" then prev else
        sources.${source} or (throw "Unknown package source: ${source} (${name})");
      base = lib.attrByPath (lib.splitString "." (cfg.attribute or name))
        (throw "Package ${name} is absent from ${source}") packages;
      release = cfg.release or cfg;
      version = release.version or cfg.expectedVersion;
      url = versions.download release;
      recipe = "${inputs.${source}}/${cfg.recipe}";
      handlers = {
        nixpkgs = base;

        sourceOverride = (sources.${cfg.builder}.callPackage recipe cfg.arguments).overrideAttrs (old: {
          passthru = old.passthru // { source = old.passthru.source // release; };
        });

        binaryRecipe = packages.callPackage recipe (release // {
          pname = name;
          inherit (base) meta;
          passthru = {};
        });

        appimage = base.overrideAttrs (_: {
          inherit version;
          src = prev.appimageTools.extract {
            pname = name;
            inherit version;
            src = prev.fetchurl { inherit url; inherit (release) hash; };
          };
        });

        archive = base.overrideAttrs (old: {
          inherit version;
          passthru = (old.passthru or {}) // { inherit (release) buildNumber; };
          src = prev.fetchurl { inherit url; inherit (release) hash; };
        });

        github = if version == null then base else base.overrideAttrs (old: {
          inherit version;
          src = packages.fetchFromGitHub {
            owner = builtins.head (lib.splitString "/" cfg.repo);
            repo = builtins.elemAt (lib.splitString "/" cfg.repo) 1;
            tag = version;
            inherit (cfg) hash;
          };
          patches = (old.patches or []) ++ map
            (p: "${inputs.${p.input}.outPath}/${p.path}") (cfg.patches.${version} or []);
        });

        fetchzip = base.overrideAttrs (old: {
          inherit version;
          src = prev.fetchzip { inherit url; hash = cfg.archiveHash; };
          meta = old.meta // { changelog = "https://github.com/${cfg.repo}/releases/tag/${version}"; };
        });

        tarball = base.overrideAttrs (_:
          let
            archive = prev.fetchurl { inherit url; sha256 = cfg.archiveHash; };
            label = lib.removeSuffix ".tar.gz" (builtins.baseNameOf url);
          in {
            inherit version;
            src = prev.runCommand "${label}-source" {} ''
              mkdir "$out"
              tar -xzf ${archive} -C "$out" --strip-components=1
            '';
          } // lib.optionalAttrs (cfg ? rename) {
            preFixup = ''
              substituteInPlace "${cfg.rename.file}" \
                --replace-fail ${lib.escapeShellArg label} ${lib.escapeShellArg cfg.rename.to}
            '';
          });
      };
      kind = cfg.type or "nixpkgs";
      package = handlers.${kind} or (throw "Unknown package type ${kind} for ${name}");
      expected = cfg.expectedVersion or null;
    in if expected != null && (package.version or null) != expected
       then throw "Version mismatch for ${name}: expected ${expected}, got ${package.version or "unknown"}"
       else package;
in builtins.mapAttrs resolve versions.packages
