{ lib, release, stdenv, fetchurl, autoPatchelfHook, makeWrapper, python313, cudaPackages_13, ffmpeg-headless }:
let
  python = python313.withPackages (p: with p; [
    numpy jinja2 markupsafe regex pyyaml tqdm pillow pypdf psutil
  ]);
in stdenv.mkDerivation {
  inherit (release) pname;
  inherit (release) version;
  src = fetchurl {
    name = "${release.pname}-v${release.version}-linux-x64.tar.gz";
    url = (import ../../versions).download release;
    inherit (release) hash;
  };

  nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
  buildInputs = [ stdenv.cc.cc.lib ];
  dontBuild = true;
  dontStrip = true;

  # Engine, Python server and frontend locate each other relative to bin/.
  installPhase = ''
    runHook preInstall
    root="$out/libexec/${release.pname}"
    mkdir -p "$root" "$out/bin"
    cp -r bin data serve tools docs pyproject.toml uv.lock LICENSE THIRD_PARTY_LICENSES "$root/"
    for engine in "$root"/bin/*; do
      makeWrapper "$engine" "$out/bin/$(basename "$engine")" \
        --prefix PATH : "${python}/bin" \
        --set PYTHONNOUSERSITE 1 \
        --prefix LD_LIBRARY_PATH : "/run/opengl-driver/lib:${lib.makeLibraryPath [ cudaPackages_13.libcublas ffmpeg-headless ]}"
    done
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    cd "$out/libexec/${release.pname}"
    ${python}/bin/python3 -B -c 'from serve.doctor import environment_problems; problems = environment_problems(); assert not problems, problems'
    "$out/bin/${release.pname}" --version 2>&1 | grep -F "v$version "
  '';

  meta = {
    inherit (release) description homepage;
    license = lib.licenses.mit;
    mainProgram = release.pname;
    platforms = [ "x86_64-linux" ];
  };
}
