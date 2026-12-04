#!/usr/bin/env bash
# Try the Norvi Office agent bridge in your normal Office, and take it out again.
#
#   try-agent-bridge.sh              install into the Norvi Office profile and register the MCP server
#                                    with Claude Code (what Helios runs)
#   try-agent-bridge.sh --codex      also register it with Codex
#   try-agent-bridge.sh --revert     remove the extension and both registrations
#
# Office must be closed (File > Exit): extensions are never installed into a running profile.
# The MCP server is copied to ~/.local/share/norvi-office/agent so agent configs keep working.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
state="${XDG_STATE_HOME:-$HOME/.local/state}/norvi-office/desktop"
profile="$state/profile-calc"
data="${XDG_DATA_HOME:-$HOME/.local/share}/norvi-office/agent"
package="$here/NorviAgentBridge.oxt"
codex=false
mode=install
for argument in "$@"; do
    case "$argument" in
        --codex) codex=true ;;
        --revert) mode=revert ;;
        *) echo "usage: $0 [--codex] [--revert]" >&2; exit 2 ;;
    esac
done
[[ -d $profile ]] || { echo "No Norvi Office profile at $profile. Open Office once from the dock first." >&2; exit 1; }
if pgrep -f "UserInstallation=file://$profile" >/dev/null; then
    echo "Office is running. Save your work, quit Office (File > Exit), then run this again." >&2
    exit 1
fi

if [[ $mode == revert ]]; then
    unopkg remove dev.norvi.OfficeAgentBridge "-env:UserInstallation=file://$profile" 2>/dev/null \
        && echo "Removed the extension." || echo "The extension was not installed."
    if command -v claude >/dev/null; then claude mcp remove --scope user norvi-office >/dev/null 2>&1 || true; fi
    if command -v codex >/dev/null; then codex mcp remove norvi-office >/dev/null 2>&1 || true; fi
    rm -rf "$data"
    echo "Done. Agents no longer see Norvi Office tools; your documents and Office settings are unchanged."
    exit 0
fi

[[ -f $package && -f $here/agent/norvi_office_mcp.py ]] || { echo "Run this from the folder that holds NorviAgentBridge.oxt and agent/." >&2; exit 1; }
unopkg add --force "-env:UserInstallation=file://$profile" "$package"
mkdir -p "$data"
cp "$here/agent/norvi_office_mcp.py" "$here/agent/schemas.py" "$data/"
chmod 755 "$data/norvi_office_mcp.py"
server=("$(command -v python3)" "$data/norvi_office_mcp.py")
if command -v claude >/dev/null; then
    claude mcp remove --scope user norvi-office >/dev/null 2>&1 || true
    claude mcp add --scope user norvi-office -- "${server[@]}"
    echo "Registered with Claude Code (user scope): new Helios Claude sessions get the Norvi Office tools."
fi
if $codex && command -v codex >/dev/null; then
    codex mcp remove norvi-office >/dev/null 2>&1 || true
    codex mcp add norvi-office -- "${server[@]}"
    echo "Registered with Codex."
fi
cat <<EOF

Installed. Next:
  1. Open Office from the dock and open any document.
  2. In Helios, start a new Claude session and ask, for example:
       "What do I have open in Office?"  or  "Tidy up the table in my open spreadsheet."
  3. The first time an agent touches a document, a bar at the top of its window asks you:
     Allow, Read only, Allow all documents, or Deny. Ctrl+Z undoes each agent step.
Settings: Tools > Add-ons > Agent Access. Undo all of this: $0 --revert
EOF
