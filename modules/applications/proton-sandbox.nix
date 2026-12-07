{ pkgs, ... }:
let
  runtimeVersion = "4.0.20261110.268882";
  archive = pkgs.fetchurl {
    url = "https://repo.steampowered.com/steamrt4/images/${runtimeVersion}/SteamLinuxRuntime_4.tar.xz";
    sha256 = "44ac1a893aab6d8b602e08f36e857c1aaae268a7842731683b09db83dc627f24";
  };
  runtime = pkgs.runCommand "mosaic-steam-runtime-${runtimeVersion}" {
    nativeBuildInputs = [ pkgs.xz pkgs.python3 ];
  } ''
    tar -xJf ${archive}
    python3 ${./expand-steam-runtime.py} SteamLinuxRuntime_4/steamrt4_platform_* "$out"
    test -x "$out/bin/python3.13"
  '';
  guest = pkgs.closureInfo {
    rootPaths = [ pkgs.proton-ge-bin.steamcompattool pkgs.cacert ];
  };
  audio = pkgs.closureInfo {
    rootPaths = [ pkgs.pulseaudio ];
  };
  settings = pkgs.writeText "mosaic-proton-sandbox.json" (builtins.toJSON {
    inherit runtime;
    bubblewrap = "${pkgs.bubblewrap}/bin/bwrap";
    network = "${pkgs.slirp4netns}/bin/slirp4netns";
    compositor = "${pkgs.cage}/bin/cage";
    pulseaudio = "${pkgs.pulseaudio}/bin/pulseaudio";
    pacat = "${pkgs.pulseaudio}/bin/pacat";
    audio_closure = "${audio}/store-paths";
    closure = "${guest}/store-paths";
    proton = pkgs.proton-ge-bin.steamcompattool;
    certs = "${pkgs.cacert}/etc/ssl/certs";
    compatibility."loliland.exe" = {
      xwayland = true;
      java_tcp_loopback = true;
    };
  });
in {
  environment.systemPackages = [
    (pkgs.writeShellScriptBin "mosaic-umu-run" ''
      exec ${pkgs.python3}/bin/python3 ${./proton-sandbox.py} ${settings} "$@"
    '')
  ];
}
