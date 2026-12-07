{ inputs, system, versions ? import ../versions }:
let
  lib = inputs.nixpkgs.lib;
  sourceNames = { stable = "nixpkgs"; unstable = "nixpkgs-unstable"; };
  sources = builtins.mapAttrs (_: input: import input {
    inherit system;
    config.allowUnfree = true;
  }) (builtins.removeAttrs inputs [ "self" ]);
in final: prev:
let
  resolve = name: selection:
    let
      source = sourceNames.${selection.source} or selection.source;
      # Keep the host package graph for its own source (Steam/NVIDIA integration).
      packages = if source == "nixpkgs" then prev else
        sources.${source} or (throw "Unknown package source: ${selection.source} (${name})");
      path = lib.splitString "." (selection.attribute or name);
      package = lib.attrByPath path (throw "Package ${name} is absent from ${source}") packages;
    in package;
  checkVersion = name: package:
    let expected = versions.packages.${name}.expectedVersion or null;
    in if expected != null && (package.version or null) != expected
       then throw "Version mismatch for ${name}: expected ${expected}, got ${package.version or "unknown"}"
       else package;
  xpipe = versions.packages.xpipe or {};
  protonGe = versions.packages.proton-ge-bin or {};
  selected =
  (builtins.mapAttrs resolve versions.packages) // lib.optionalAttrs (versions.labwc.version != null) {
    labwc = (resolve "labwc" versions.packages.labwc).overrideAttrs (old: {
      inherit (versions.labwc) version;
      src = sources.nixpkgs-unstable.fetchFromGitHub {
        owner = "labwc";
        repo = "labwc";
        tag = versions.labwc.version;
        inherit (versions.labwc) hash;
      };
      patches = (old.patches or [ ]) ++ lib.optionals (versions.labwc.version == "0.20.3") [
        "${inputs.vibeshell.outPath}/patches/labwc-force-close.patch"
        "${inputs.vibeshell.outPath}/patches/labwc-auto-fullscreen.patch"
      ];
    });
  } // lib.optionalAttrs (protonGe ? archiveHash) {
    proton-ge-bin = (resolve "proton-ge-bin" protonGe).overrideAttrs (_:
      let
        version = protonGe.expectedVersion;
        toolName = "${version}-x86_64";
        archive = prev.fetchurl {
          url = "https://github.com/GloriousEggroll/proton-ge-custom/releases/download/${version}/${toolName}.tar.gz";
          sha256 = protonGe.archiveHash;
        };
      in {
        inherit version;
        src = prev.runCommand "${toolName}-source" { } ''
          mkdir "$out"
          tar -xzf ${archive} -C "$out" --strip-components=1
        '';
        preFixup = ''
          substituteInPlace "$steamcompattool/compatibilitytool.vdf" \
            --replace-fail "${toolName}" "GE-Proton"
        '';
      });
  } // lib.optionalAttrs (xpipe ? archiveHash) {
    xpipe = (resolve "xpipe" xpipe).overrideAttrs (old: {
      version = xpipe.expectedVersion;
      src = prev.fetchzip {
        url = "https://github.com/xpipe-io/xpipe/releases/download/${xpipe.expectedVersion}/xpipe-portable-linux-x86_64.tar.gz";
        hash = xpipe.archiveHash;
      };
      meta = old.meta // {
        changelog = "https://github.com/xpipe-io/xpipe/releases/tag/${xpipe.expectedVersion}";
      };
    });
  };
in builtins.mapAttrs checkVersion selected
