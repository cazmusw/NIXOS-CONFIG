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
in { inherit embeddedAppImage binaryBundle; }.${item.builder}
