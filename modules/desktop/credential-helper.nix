{ runCommandCC, pkgs, vcs, pkg-config, libsecret }:
let package = pkgs.${vcs.name}; in
runCommandCC "${vcs.helper}-${package.version}" {
  nativeBuildInputs = [ pkg-config ];
  buildInputs = [ libsecret ];
} ''
  mkdir -p "$out/bin"
  $CC -O2 ${package}/${vcs.helperSource} \
    $(pkg-config --cflags --libs libsecret-1) -o "$out/bin/${vcs.helper}"
''
