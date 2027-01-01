{ version, lib, stdenvNoCC, python3, gtk4, glib, gobject-introspection, wrapGAppsHook4
, makeWrapper, desktop-file-utils, nix, coreutils, gitMinimal, rustPlatform, pkg-config, enableNativeWindow ? false }:
let python = python3.withPackages (ps: [ ps.pygobject3 ]);
    nativeCore = rustPlatform.buildRustPackage {
      pname = "mosaic-updater-core";
      inherit version;
      src = ./native;
      cargoLock.lockFile = ./native/Cargo.lock;
      doCheck = true;
    };
    nativeStorage = rustPlatform.buildRustPackage {
      pname = "mosaic-updater-storage";
      inherit version;
      src = ./native-storage;
      cargoLock.lockFile = ./native-storage/Cargo.lock;
      doCheck = true;
      postInstall = ''
        test -f "$out/lib/libmosaic_updater_storage.so"
      '';
    };
    nativeShell = rustPlatform.buildRustPackage {
      pname = "mosaic-updater-shell";
      inherit version;
      src = ./native-gtk;
      cargoLock.lockFile = ./native-gtk/Cargo.lock;
      nativeBuildInputs = [ pkg-config ];
      buildInputs = [ gtk4 ];
      doCheck = true;
      postInstall = ''
        test -f "$out/lib/libmosaic_updater_shell.so"
      '';
    };
in stdenvNoCC.mkDerivation {
  pname = "mosaic-updater";
  inherit version;
  src = ./.;
  strictDeps = true;
  nativeBuildInputs = [ gobject-introspection wrapGAppsHook4 makeWrapper ];
  buildInputs = [ gtk4 glib ];
  nativeInstallCheckInputs = [ desktop-file-utils ];
  installPhase = ''
    runHook preInstall
    app="$out/libexec/mosaic-updater"
    bash ./install-runtime.sh "$PWD" ${../../versions} "$app"
    substituteInPlace "$app/native_runtime.py" \
      --replace-fail 'ENGINE = None  #' 'ENGINE = "${nativeCore}/bin/mosaic-updater-core"  #'
    substituteInPlace "$app/native_runtime.py" \
      --replace-fail 'STORAGE_LIBRARY = None  #' 'STORAGE_LIBRARY = "${nativeStorage}/lib/libmosaic_updater_storage.so"  #'
    ${lib.optionalString enableNativeWindow ''
    substituteInPlace "$app/native_runtime.py" \
      --replace-fail 'SHELL_LIBRARY = None  #' 'SHELL_LIBRARY = "${nativeShell}/lib/libmosaic_updater_shell.so"  #'
    ''}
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
    ${python}/bin/python3 -I -B ${./check-installed.py.in} "$out/libexec/mosaic-updater" ${if enableNativeWindow then "native" else "stable"}
    ${python}/bin/python3 -I -B ${./qa/check-rust-release-queue.py} "$out/libexec/mosaic-updater"
    ${python}/bin/python3 -I -B ${./qa/check-rust-inventory-extension.py} "$out/libexec/mosaic-updater"
    ${python}/bin/python3 -I -B ${./qa/check-rust-storage.py} "$out/libexec/mosaic-updater"
    popd
    runHook postInstallCheck
  '';
  meta = {
    description = "Mosaic Applications — graphical editor for declarative package choices";
    mainProgram = "mosaic-updater";
    platforms = lib.platforms.linux;
  };
}
