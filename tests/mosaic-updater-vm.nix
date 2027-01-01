# Disposable visual/package smoke. This does not certify system activation or rollback.
{ testers, mosaicUpdater, writeShellScript, dbus, xvfb-run, xdotool, coreutils, gnugrep
, stdenvNoCC, gobject-introspection, wrapGAppsHook4, makeWrapper, python3, gtk4, glib }:
let
  # The test-only launcher has GTK's real typelib closure. No diagnostic entry point
  # or test code is added to the shipped application. A skipped GUI test fails this VM.
  candidate = mosaicUpdater.override { enableNativeWindow = true; };
  nativeProbe = pkg: variant: stdenvNoCC.mkDerivation {
    pname = "mosaic-installed-gtk-test";
    version = "1";
    dontUnpack = true;
    nativeBuildInputs = [ gobject-introspection wrapGAppsHook4 makeWrapper ];
    buildInputs = [ gtk4 glib ];
    installPhase = ''
      makeWrapper ${python3.withPackages (ps: [ ps.pygobject3 ])}/bin/python3 "$out/bin/test" \
        --add-flags "-I -B ${./run-installed-gtk.py} ${pkg}/libexec/mosaic-updater ${./test_apps_gtk.py} ${variant}"
    '';
  };
  exercise = pkg: variant: writeShellScript "mosaic-apps-window-smoke" ''
    set -euo pipefail
    project="$1"
    export GDK_BACKEND=x11 GSK_RENDERER=cairo GDK_SCALE=2
    export G_DEBUG=fatal-criticals
    ${pkg}/bin/mosaic-updater "$project" >"$HOME/app.log" 2>&1 &
    client=$!
    trap 'kill "$client" 2>/dev/null || true' EXIT
    w=
    for i in $(seq 1 60); do
       kill -0 "$client" || { cat "$HOME/app.log"; exit 1; }
       w=$(${xdotool}/bin/xdotool search --onlyvisible --name '^(Mosaic Applications|Приложения Mosaic)$' | head -n1 || true)
       [ -z "$w" ] || break
       sleep 0.5
    done
    test -n "$w" || { cat "$HOME/app.log"; exit 1; }
    ${xdotool}/bin/xdotool windowfocus --sync "$w"
    ${xdotool}/bin/xdotool key --clearmodifiers Tab Tab Shift+Tab
    test "$(${xdotool}/bin/xdotool getwindowfocus)" = "$w"
    kill -0 "$client"
    ${nativeProbe pkg variant}/bin/test
  '';
  smoke = pkg: variant: writeShellScript "mosaic-apps-store-smoke" ''
    set -euo pipefail
    export PATH=${coreutils}/bin:${gnugrep}/bin:$PATH
    cd "$(mktemp -d)"
    export XDG_RUNTIME_DIR="$(mktemp -d)" HOME=/home/mosaic
    test "$(id -u)" != 0
    test ! -e ./app.py
    test -f ${pkg}/share/applications/org.mosaic.Updater.desktop
    ${pkg}/bin/mosaic-updater --help | grep -F -- --list-json

    project="$PWD/Тест Mosaic"
    mkdir -p "$project/settings"
    printf '%s\n' '{"formatVersion":2,"applications":{}}' >"$project/settings/package-sources.json"
    printf '%s\n' '{"nodes":{"root":{"inputs":{}}},"root":"root","version":7}' >"$project/flake.lock"
    printf '%s\n' '{ outputs = { self }: { mosaicUpdaterCatalog = { vm-fixture = { title = "VM fixture"; version = "1.0"; source = "vm"; }; }; mosaicApplications = { system="x86_64-linux"; channels={}; packages={}; }; }; }' >"$project/flake.nix"
    snapshot() { (cd "$project"; find . -print0 | sort -z | xargs -0 -r stat --format='%n %F %s %a %Y'; find . -type f -print0 | sort -z | xargs -0 -r sha256sum); }
    snapshot >before
    ${pkg}/bin/mosaic-updater "$project" --list-json >inventory.json
    ${python3}/bin/python3 -I -B -c 'import json; xs=json.load(open("inventory.json")); fixture=next(row for row in xs if row["name"]=="vm-fixture"); assert fixture["configured"]=="1.0" and not fixture["installed"] and fixture["title"]=="VM fixture"'
    ${dbus}/bin/dbus-run-session -- ${xvfb-run}/bin/xvfb-run -a -s '-screen 0 1920x1080x24' ${exercise pkg variant} "$project"
    snapshot >after
    diff -u before after
  '';
in testers.runNixOSTest {
  name = "mosaic-updater-store-gtk";
  # This is an ordinary GUI smoke, not a KVM-dependent hardware test.
  # Keep the real NixOS guest assertions with the test driver's kvm:tcg fallback.
  requiredFeatures.kvm = false;
  qemu.forceAccel = false;
  nodes.machine = {
    # No wheel/admin or per-user authorization bypass. User path is only a disposable fixture.
    users.users.mosaic = { isNormalUser = true; createHome = true; };
    services.dbus.enable = true;
    environment.systemPackages = [ mosaicUpdater ];
    virtualisation.memorySize = 1536;
  };
  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")
    # Run 53147122849: the prior one-test stable route took 89.71s (guest
    # startup/CLI included). The expanded RU/EN windows add real interaction,
    # recovery/cancel and settings/group intents; allow 180s per whole variant.
    # This is not a readiness timeout: all existing in-probe deadlines remain.
    machine.succeed("runuser -u mosaic -- ${smoke mosaicUpdater "stable"}", timeout=180)
    machine.succeed("runuser -u mosaic -- ${smoke candidate "native"}", timeout=180)
  '';
}
