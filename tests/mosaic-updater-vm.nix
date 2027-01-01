# Disposable visual/package smoke. This does not certify system activation or rollback.
{ testers, mosaicUpdater, writeShellScript, dbus, xvfb-run, xdotool, coreutils, gnugrep
, stdenvNoCC, gobject-introspection, wrapGAppsHook4, makeWrapper, python3, gtk4, glib, nix }:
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
    ${dbus}/bin/dbus-run-session -- ${xvfb-run}/bin/xvfb-run -a -s '-screen 0 3200x2000x24' ${exercise pkg variant} "$project"
    snapshot >after
    diff -u before after
  '';
  # Separate candidate, intentionally not a fallback or installed menu entry.
  pure = mosaicUpdater.standaloneCandidate;
  pureWindow = writeShellScript "mosaic-native-window" ''
    set -euo pipefail
    ${pure}/bin/mosaic-updater "$1" >"$HOME/native-window.log" 2>&1 &
    client=$!
    trap 'kill "$client" 2>/dev/null || true' EXIT
    w=
    for i in $(seq 1 60); do
      kill -0 "$client" || { cat "$HOME/native-window.log"; exit 1; }
      w=$(${xdotool}/bin/xdotool search --onlyvisible --name '^(Mosaic Applications|Приложения Mosaic)$' | head -n1 || true)
      [ -z "$w" ] || break
      sleep 0.5
    done
    test -n "$w" || { cat "$HOME/native-window.log"; exit 1; }
    ${xdotool}/bin/xdotool windowfocus --sync "$w"
    ${xdotool}/bin/xdotool key --clearmodifiers ctrl+f Tab shift+Tab alt+Home
    test "$(${xdotool}/bin/xdotool getwindowfocus)" = "$w"
    kill -0 "$client"
    ${pure.tests}/bin/test-gtk --ignored --exact window::tests::installed_window --nocapture
  '';
  pureSmoke = writeShellScript "mosaic-native-app-smoke" ''
    set -eu
    export HOME=/home/mosaic XDG_RUNTIME_DIR="$(mktemp -d)"
    export GDK_BACKEND=x11 GSK_RENDERER=cairo G_DEBUG=fatal-criticals
    export PATH=${coreutils}/bin:${gnugrep}/bin:${nix}/bin
    if command -v python >/dev/null || command -v python3 >/dev/null; then
      echo "Standalone VM smoke must run without a Python executable on PATH" >&2
      exit 1
    fi
    # Reports are NOT project inputs. Keep the permitted source tree separate
    # from diagnostics created by the shell before exec and by the test driver.
    work="$(mktemp -d)"; report="$(mktemp -d)"; cd "$work"
    mkdir -p settings modules/compatibility/{windows-native,proton-launch-rs}
    printf '%s\n' 'audit-only local note' >modules/compatibility/windows-native/README.ru.md
    printf '%s\n' 'audit-only local note' >modules/compatibility/proton-launch-rs/README.md
    echo '{"formatVersion":2,"applications":{}}' >settings/package-sources.json
    echo '{"nodes":{"root":{"inputs":{}}},"root":"root","version":7}' >flake.lock
    echo '{ outputs = { self }: { mosaicUpdaterCatalog = { fixture = { title = "Native fixture"; version = "1.0"; source = "vm"; }; }; }; }' >flake.nix
    sha256sum settings/package-sources.json flake.nix flake.lock modules/compatibility/*/README* >"$report/before"
    ${pure}/bin/mosaic-updater --help | grep -F -- --list-json
    ${pure}/bin/mosaic-updater "$work" --list-json >"$report/out.json"
    ${python3}/bin/python3 -I -c 'import json,sys; r=next(i for i in json.load(open(sys.argv[1])) if i["name"]=="fixture"); assert r["configured"]=="1.0" and not r["installed"] and r["title"]=="Native fixture"' "$report/out.json"
    export MOSAIC_VM_CAPTURES="$HOME/native-mosaic-captures";mkdir -p "$MOSAIC_VM_CAPTURES"
    for language in en ru; do
      LANGUAGE="$language" ${dbus}/bin/dbus-run-session -- ${xvfb-run}/bin/xvfb-run -a -s '-screen 0 3200x2000x24' ${pureWindow} "$work"
    done
    sha256sum --check "$report/before"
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
    machine.succeed("runuser -u mosaic -- ${pureSmoke}", timeout=180)
    machine.copy_from_vm("/home/mosaic/native-mosaic-captures", "native-mosaic-captures")
  '';
}
