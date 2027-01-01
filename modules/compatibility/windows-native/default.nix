# Native catalog commands only. Do not select as a replacement for the full
# Windows service until install/uninstall/launch and migration parity is proven.
{ lib, rustPlatform, sqlite, python3, systemd }:
rustPlatform.buildRustPackage {
  pname = "mosaic-windows-catalog";
  version = "0.1.0";
  src = ./.;
  cargoLock.lockFile = ./Cargo.lock;
  MOSAIC_WINDOWS_SYSTEMCTL = "${systemd}/bin/systemctl";
  buildInputs = [ sqlite ];
  nativeCheckInputs = [ python3 ];
  # Python is test-only. Run the independent legacy reader against disposable
  # fixtures, never using a user's application database or downloaded files.
  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    mkdir -p "$TMPDIR/parity/windows-native/tests"
    cp -R ${../windows} "$TMPDIR/parity/windows"
    cp tests/{parity,fixtures,formats,downloads,lifecycle}.py "$TMPDIR/parity/windows-native/tests/"
    python3 -B "$TMPDIR/parity/windows-native/tests/parity.py" "$out/bin/mosaic-windows-catalog"
    python3 -B "$TMPDIR/parity/windows-native/tests/formats.py" "$out/bin/mosaic-windows-catalog"
    python3 -B "$TMPDIR/parity/windows-native/tests/downloads.py" "$out/bin/mosaic-windows-catalog"
    python3 -B "$TMPDIR/parity/windows-native/tests/lifecycle.py" "$out/bin/mosaic-windows-catalog"
    runHook postInstallCheck
  '';
  meta.platforms = lib.platforms.linux;
}
