if [ -n "${GIO_LAUNCHED_DESKTOP_FILE:-}" ]; then
  # Some Windows applications require valid stdout and stderr handles.
  state="${XDG_STATE_HOME:-$HOME/.local/state}/@panel@"
  (umask 077; @utils@/bin/mkdir -p "$state" && : >> "$state/@binary@-launch.log") || exit
  exec </dev/null >> "$state/@binary@-launch.log" 2>&1
  export WINEDEBUG="${WINEDEBUG:--all}"
fi
exec @root@/bin/@binary@ "$@"
