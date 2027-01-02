# Declarative local builds. The manifest selects a fixed builder, never a Nix path.
{ pkgs }:
item:
let
  inherit (pkgs) lib fetchurl appimageTools stdenv autoPatchelfHook makeWrapper;
  inherit (item) pname;
  inherit (item.release) version hash;
  url = lib.replaceStrings ["{version}" "{name}"] [version pname] item.urlTemplate;
  lookup = key: lib.attrByPath (lib.splitString "." key)
    (throw "Unknown dependency: ${key}") pkgs;
  token = value: if builtins.match "[A-Za-z0-9_+-][A-Za-z0-9_.+-]*" value != null
    then value else throw "Invalid bundle file or identifier";
  embeddedAppImage = let
    src = fetchurl { inherit url hash; };
    contents = appimageTools.extractType2 { inherit pname version src; };
    size = if builtins.isInt item.iconSize then toString item.iconSize else throw "Invalid icon size";
  in appimageTools.wrapType2 {
    inherit pname version src;
    extraInstallCommands = ''
      install -Dm644 ${contents}/${pname}.desktop "$out/share/applications/${pname}.desktop"
      substituteInPlace "$out/share/applications/${pname}.desktop" \
        --replace-fail 'Exec=AppRun' "Exec=$out/bin/${pname}"
      install -Dm644 ${contents}/${pname}.png "$out/share/icons/hicolor/${size}x${size}/apps/${pname}.png"
    '';
  };
  # Optional Electron workspace paired with the command-line package.
  gui = item.frontend;
  guiCommand = if item ? frontend then "${pname}-desktop" else pname;
  tool = stdenv.mkDerivation {
    name = "workspace-build-tool";
    src = fetchurl { name = "bun.tgz"; inherit (gui.tool) url hash; };
    dontStrip = true;
    installPhase = ''
      install -Dm755 bin/bun "$out/bin/bun"
      patchelf --set-interpreter "${stdenv.cc.bintools.dynamicLinker}" "$out/bin/bun"
    '';
  };
  workspace = stdenv.mkDerivation {
    name = "src";
    src = fetchurl { name = "source.tar.gz"; inherit (gui.source) url hash; };
    nativeBuildInputs = [ tool pkgs.cacert ];
    dontFixup = true;
    dontConfigure = true;
    dontBuild = true;
    installPhase = ''
      export HOME="$TMPDIR/home" BUN_INSTALL_CACHE_DIR="$TMPDIR/cache"
      mkdir -p "$HOME"
      bun install --ignore-scripts --frozen-lockfile --filter ${lib.escapeShellArg gui.workspace}
      cp -a . "$out"
    '';
    outputHashMode = "recursive";
    outputHash = gui.dependenciesHash;
    outputHashAlgo = "sha256";
  };
  frontend = let
    subdir = lib.concatMapStringsSep "/" token gui.directory;
    node = lookup gui.node;
  in stdenv.mkDerivation {
    pname = "${pname}-frontend";
    inherit version;
    src = workspace;
    nativeBuildInputs = [ tool node ];
    dontConfigure = true;
    dontFixup = true;
    buildPhase = ''
      export HOME="$TMPDIR/home"
      mkdir -p "$HOME"
      cd ${subdir}
      ${lib.concatStringsSep "\n" (lib.mapAttrsToList (key: val:
        "export ${token key}=${lib.escapeShellArg (lib.replaceStrings ["{version}"] [version] val)}") gui.environment)}
      mkdir -p resources
      ${lib.concatMapStringsSep "\n" (script: "bun script/${token script} ${token gui.channel}") gui.prepare}
      node node_modules/electron-vite/bin/electron-vite.js build
      test -s out/main/index.js && test -s out/renderer/index.html || exit 1
    '';
    installPhase = ''
      mkdir -p "$out"
      cp -r out resources package.json "$out/"
      ln -s "${workspace}/${subdir}/node_modules" "$out/node_modules"
    '';
  };
  installFrontend = let
    sidecar = token gui.sidecar;
    electron = lookup gui.runtime;
  in ''
    app="$out/libexec/${token gui.appDirectory}"
    mkdir -p "$app"
    cp -r ${frontend}/out ${frontend}/resources "$app/"
    printf '%s' ${lib.escapeShellArg (builtins.toJSON {
      name = guiCommand; productName = item.desktop.name; inherit version;
      type = "module"; main = "./out/main/index.js";
    })} > "$app/package.json"
    chmod -R u+w "$app"
    ln -s ${frontend}/node_modules "$app/node_modules"
    ln -s "$out/bin/${token pname}" "$app/resources/${sidecar}"
    printf '%s' ${lib.escapeShellArg version} > "$app/resources/${sidecar}.version"
    install -Dm644 "$app/resources/icons/icon.png" "$out/share/icons/hicolor/512x512/apps/${token item.desktop.icon}.png"
    makeWrapper ${electron}/bin/electron "$out/bin/${token guiCommand}" --add-flags "$app" \
      ${lib.concatStringsSep " " (lib.mapAttrsToList (key: val: "--set ${token key} ${lib.escapeShellArg (lib.replaceStrings ["{version}"] [version] val)}") gui.environment)}
  '';
  desktopText = let
    d = item.desktop;
    field = s: if builtins.isString s && s != "" && !(lib.hasInfix "\n" s || lib.hasInfix "\r" s || lib.hasInfix ";" s)
      then s else throw "Invalid desktop entry field";
    list = xs: lib.concatMapStrings (x: field x + ";") xs;
    command = lib.concatMapStringsSep " " token ((d.launcher or []) ++ [guiCommand]);
  in ''
    [Desktop Entry]
    Type=Application
    Name=${field d.name}
    GenericName=${field d.genericName}
    Exec=${command}
    TryExec=${token guiCommand}
    Icon=${token d.icon}
    Terminal=false
    Categories=${list d.categories}
    Keywords=${list d.keywords}
  '';
  linuxBinary = stdenv.mkDerivation {
    inherit pname version;
    src = fetchurl { inherit url hash; };
    dontUnpack = true;
    # Preserve the embedded Bun payload.
    dontStrip = true;
    nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
    buildInputs = map lookup (item.runtimeLibraries or []);
    installPhase = ''
      install -Dm755 "$src" "$out/bin/${token pname}"
      ${lib.optionalString (item ? frontend) installFrontend}
      ${lib.optionalString (item ? desktop) ''
        mkdir -p "$out/share/applications"
        printf '%s' ${lib.escapeShellArg desktopText} > "$out/share/applications/${token pname}.desktop"
      ''}
    '';
    meta.platforms = [ "x86_64-linux" ];
  };
  binaryBundle = let
    python = (lookup item.python).withPackages (p: map (key: p.${key}) item.pythonPackages);
    libraries = lib.optionalString (item.gpu or false) "/run/opengl-driver/lib:"
      + lib.makeLibraryPath (map lookup item.runtimeLibraries);
    files = lib.concatStringsSep " " (map token item.files);
    check = lib.optionalString (item ? checkModule)
      "${python}/bin/python3 -B -c 'from ${token item.checkModule} import ${token item.checkFunction}; problems = ${token item.checkFunction}(); assert not problems, problems'";
  in stdenv.mkDerivation {
    inherit pname version;
    src = fetchurl { name = builtins.baseNameOf url; inherit url hash; };
    nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
    buildInputs = [ stdenv.cc.cc.lib ];
    dontBuild = true;
    dontStrip = true;
    installPhase = ''
      runHook preInstall
      root="$out/libexec/${pname}"
      mkdir -p "$root" "$out/bin"
      cp -r ${files} "$root/"
      for engine in "$root"/bin/*; do
        makeWrapper "$engine" "$out/bin/$(basename "$engine")" \
          --prefix PATH : "${python}/bin" \
          --set PYTHONNOUSERSITE 1 \
          --prefix LD_LIBRARY_PATH : "${libraries}"
      done
      runHook postInstall
    '';
    doInstallCheck = true;
    installCheckPhase = ''
      cd "$out/libexec/${pname}"
      ${check}
      "$out/bin/${pname}" --version 2>&1 | grep -F "${token item.versionPrefix}$version "
    '';
    meta = {
      inherit (item) description homepage;
      license = lib.licenses.${item.license};
      mainProgram = pname;
      platforms = [ pkgs.stdenv.hostPlatform.system ];
    };
  };
in { inherit embeddedAppImage binaryBundle linuxBinary; }.${item.builder}
