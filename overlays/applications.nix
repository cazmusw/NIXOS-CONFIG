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
    in
      # Use the updated recipe with the existing desktop dependencies.
      if name == "chatgpt" && source == "nixpkgs-chatgpt" then
        (sources.nixpkgs-unstable.callPackage
          "${inputs.${source}}/pkgs/by-name/ch/chatgpt/package.nix" {
            # Keep the Codex backend that ships with this Desktop release.
            codex = null;
          }).overrideAttrs (old: lib.optionalAttrs (
            system == "x86_64-linux" && lib.versionOlder package.version desktopApps.chatgpt.version
          ) {
            passthru = old.passthru // {
              source = old.passthru.source // desktopApps.chatgpt;
            };
          })
      else package;
  checkVersion = name: package:
    let expected = versions.packages.${name}.expectedVersion or null;
    in if expected != null && (package.version or null) != expected
       then throw "Version mismatch for ${name}: expected ${expected}, got ${package.version or "unknown"}"
       else package;
  xpipe = versions.packages.xpipe or {};
  protonGe = versions.packages.proton-ge-bin or {};
  desktopApps = import ../versions/desktop-apps.nix;
  desktopPackages = {
    gdlauncher-carbon = prev.gdlauncher-carbon.overrideAttrs (_: {
      inherit (desktopApps.gdlauncher-carbon) version;
      src = prev.appimageTools.extract {
        pname = "gdlauncher-carbon";
        inherit (desktopApps.gdlauncher-carbon) version;
        src = prev.fetchurl { inherit (desktopApps.gdlauncher-carbon) url hash; };
      };
    });
    lmstudio = sources.nixpkgs-unstable.callPackage
      "${inputs.nixpkgs-unstable}/pkgs/by-name/lm/lmstudio/linux.nix" {
        pname = "lmstudio";
        inherit (desktopApps.lmstudio) version url hash;
        inherit (sources.nixpkgs-unstable.lmstudio) meta;
        passthru = {};
      };
    rust-rover = prev.jetbrains.rust-rover.overrideAttrs (old: {
      inherit (desktopApps.rust-rover) version;
      passthru = (old.passthru or {}) // {
        inherit (desktopApps.rust-rover) buildNumber;
      };
      src = prev.fetchurl { inherit (desktopApps.rust-rover) url hash; };
    });
  };
  selected =
  (builtins.mapAttrs resolve versions.packages) // desktopPackages // lib.optionalAttrs (versions.labwc.version != null) {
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
