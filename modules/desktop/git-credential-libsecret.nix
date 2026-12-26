{ runCommandCC, git, pkg-config, libsecret }:
# Compile Git's own helper without rebuilding Git or changing its package selection.
runCommandCC "git-credential-libsecret-${git.version}" {
  nativeBuildInputs = [ pkg-config ];
  buildInputs = [ libsecret ];
} ''
  mkdir -p "$out/bin"
  $CC -O2 ${git}/share/git/contrib/credential/libsecret/git-credential-libsecret.c \
    $(pkg-config --cflags --libs libsecret-1) -o "$out/bin/git-credential-libsecret"
''
