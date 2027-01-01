set -eu
monoReady="$WINEPREFIX/.mosaic-@component@-installed"
export WINEDLLOVERRIDES='mshtml='
if [ ! -f "$monoReady" ]; then
  WINEDLLOVERRIDES='winemenubuilder.exe=d;mscoree,mshtml=' @root@/bin/@binary@boot --init
  installer=$(@root@/bin/@binary@path -w '@mono@')
  @root@/bin/@binary@ msiexec /i "$installer" /qn /norestart
  : > "$monoReady"
fi
# Select Anthropic's signed Squirrel package with WinVerifyTrust still enabled.
exec @root@/bin/@binary@ "$1" --exe
