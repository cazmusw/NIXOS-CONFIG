{ stdenvNoCC, python3, gtk4, glib, gobject-introspection, wrapGAppsHook4, makeWrapper, nix }:
let python = python3.withPackages (ps: [ ps.pygobject3 ]);
in stdenvNoCC.mkDerivation {
  pname = "mosaic-updater";
  version = "0.1.0";
  src = ./.;
  nativeBuildInputs = [ gobject-introspection wrapGAppsHook4 makeWrapper ];
  buildInputs = [ gtk4 glib ];
  installPhase = ''
    mkdir -p "$out/libexec/mosaic-updater" "$out/share/applications"
    cp app.py backend.py "$out/libexec/mosaic-updater/"
    install -Dm644 org.mosaic.Updater.desktop "$out/share/applications/org.mosaic.Updater.desktop"
    makeWrapper ${python}/bin/python3 "$out/bin/mosaic-updater" \
      --add-flags "$out/libexec/mosaic-updater/app.py" \
      --prefix PATH : ${nix}/bin
  '';
}
