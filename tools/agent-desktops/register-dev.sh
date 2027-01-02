#!/usr/bin/env bash
# Register only for this account, without system units or autostart.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
[[ "$EUID" != 0 && -r .dev ]] || { echo 'Сначала запусти ./setup-dev.sh без sudo.' >&2; exit 1; }
[[ "$PWD" =~ ^/[a-zA-Z0-9._/-]+$ ]] || exit 2
dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$dir"
file="$dir/org.mosaic.AgentDesktops.desktop"
if [[ -e "$file" ]] && ! grep -Fxq "Exec=$PWD/run panel" "$file"; then
  echo "Ярлык уже существует: $file" >&2
  exit 1
fi
if codex mcp get agent_desktops --json > /dev/null 2>&1; then
  codex mcp get agent_desktops --json | python3 -c 'import json,sys; assert json.load(sys.stdin)["transport"]["command"]==sys.argv[1]' "$PWD/run"
else
  codex mcp add agent_desktops -- "$PWD/run" mcp
fi
cat > "$file" <<ENTRY
[Desktop Entry]
Type=Application
Name=Столы агентов
GenericName=Agent Desktops
Comment=Просмотр и остановка виртуальных сеансов labwc
Keywords=Agents;AI;MCP;VibeShell;Рабочие столы;Агенты;
Exec=$PWD/run panel
TryExec=$PWD/run
Icon=$PWD/icon.svg
Terminal=false
Categories=Development;
StartupWMClass=org.mosaic.AgentDesktops
ENTRY
if command -v shellctl >/dev/null; then shellctl reload; fi
