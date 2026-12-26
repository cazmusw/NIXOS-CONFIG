{ lib, stdenv, fetchurl, autoPatchelfHook, makeWrapper, python313, cudaPackages_13, ffmpeg-headless }:
let
  release = (import ../../versions/desktop-apps.nix).basalt;
  python = python313.withPackages (p: with p; [
    numpy jinja2 markupsafe regex pyyaml tqdm pillow pypdf psutil
  ]);
in stdenv.mkDerivation {
  pname = "basalt";
  inherit (release) version;
  src = fetchurl {
    name = "basalt-v${release.version}-linux-x64.tar.gz";
    url = "https://github.com/jesdga95/basalt/releases/download/v${release.version}/basalt-v${release.version}-linux-x64.tar.gz";
    inherit (release) hash;
  };

  nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
  buildInputs = [ stdenv.cc.cc.lib ];
  dontBuild = true;
  dontStrip = true;

  # Engine, Python server and frontend locate each other relative to bin/.
  installPhase = ''
    runHook preInstall
    root="$out/libexec/basalt"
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
    cd "$out/libexec/basalt"
    ${python}/bin/python3 -B -c 'from serve.doctor import environment_problems; problems = environment_problems(); assert not problems, problems'
    "$out/bin/basalt" --version 2>&1 | grep -F "v$version "
  '';

  meta = {
    description = "Basalt local LLM engine for NVIDIA Blackwell";
    homepage = "https://github.com/jesdga95/basalt";
    license = lib.licenses.mit;
    mainProgram = "basalt";
    platforms = [ "x86_64-linux" ];
  };
}
