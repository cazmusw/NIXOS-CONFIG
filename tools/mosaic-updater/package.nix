{ lib, stdenvNoCC, python3, gtk4, glib, gobject-introspection, wrapGAppsHook4
, makeWrapper, desktop-file-utils, nix, coreutils, gitMinimal }:
let python = python3.withPackages (ps: [ ps.pygobject3 ]);
in stdenvNoCC.mkDerivation {
  pname = "mosaic-updater";
  version = "0.3.0";
  src = ./.;
  strictDeps = true;
  nativeBuildInputs = [ gobject-introspection wrapGAppsHook4 makeWrapper ];
  buildInputs = [ gtk4 glib ];
  nativeInstallCheckInputs = [ desktop-file-utils ];
  installPhase = ''
    runHook preInstall
    app="$out/libexec/mosaic-updater"
    bash ./install-runtime.sh "$PWD" ${../../versions} "$app"
    install -Dm644 org.mosaic.Updater.desktop "$out/share/applications/org.mosaic.Updater.desktop"
    makeWrapper ${python}/bin/python3 "$out/bin/mosaic-updater" \
      --add-flags "-E -s -B $app/app.py" \
      --prefix PATH : ${lib.makeBinPath [ nix coreutils gitMinimal ]}
    runHook postInstall
  '';
  # Smoke-test the actual wrapped executable with an unrelated, empty cwd.
  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    desktop-file-validate "$out/share/applications/org.mosaic.Updater.desktop"
    mkdir -p "$TMPDIR/empty-cwd" "$TMPDIR/blank-home"
    pushd "$TMPDIR/empty-cwd"
    HOME="$TMPDIR/blank-home" DISPLAY= WAYLAND_DISPLAY= "$out/bin/mosaic-updater" --help >help.txt
    grep -F -- '--list-json' help.txt
    ${python}/bin/python3 -I -B ${./check-installed.py.in} "$out/libexec/mosaic-updater"
    popd
    runHook postInstallCheck
  '';
  meta = {
    description = "Mosaic Applications — graphical editor for declarative package choices";
    mainProgram = "mosaic-updater";
    platforms = lib.platforms.linux;
  };
}
