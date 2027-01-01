{ release, stdenvNoCC, python3, gtk4, glib, gobject-introspection, wrapGAppsHook4, makeWrapper, nix }:
let python = python3.withPackages (ps: [ ps.pygobject3 ]);
in stdenvNoCC.mkDerivation {
  inherit (release) pname;
  inherit (release) version;
  src = ./.;
  nativeBuildInputs = [ gobject-introspection wrapGAppsHook4 makeWrapper ];
  buildInputs = [ gtk4 glib ];
  installPhase = ''
    mkdir -p "$out/libexec/${release.pname}" "$out/share/applications"
    cp app.py backend.py "$out/libexec/${release.pname}/"
    install -Dm644 ${release.desktop} "$out/share/applications/${release.desktop}"
    makeWrapper ${python}/bin/python3 "$out/bin/${release.pname}" \
      --add-flags "$out/libexec/${release.pname}/app.py" \
      --prefix PATH : ${nix}/bin
  '';
}
