#!/bin/bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
output="${1:-$root/out/candidate}"
package=("$output"/norvi-office_*_amd64.deb)
test "${#package[@]}" = 1
payload="$(mktemp -d /tmp/office-payload.XXXXXXXX)"
export HOME="$(mktemp -d /tmp/office-home.XXXXXXXX)"
export XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share" XDG_CACHE_HOME="$HOME/.cache"
export XDG_RUNTIME_DIR="$(mktemp -d /tmp/office-runtime.XXXXXXXX)"
export GIO_USE_VFS=local SAL_USE_VCLPLUGIN=gtk3 GDK_BACKEND=x11
cleanup() {
    if command -v fusermount3 >/dev/null && [ -d "$XDG_RUNTIME_DIR/doc" ]; then
        fusermount3 -u "$XDG_RUNTIME_DIR/doc" 2>/dev/null || fusermount3 -uz "$XDG_RUNTIME_DIR/doc" 2>/dev/null || true
    fi
    rm -rf -- "$payload" "$HOME" "$XDG_RUNTIME_DIR"
}
trap cleanup EXIT
dpkg-deb -x "${package[0]}" "$payload"
# Root code and preexisting LibreOffice files are never part of this package.
test ! -e "$payload/usr/lib/libreoffice"
test ! -e "$payload/etc"
# Every application icon ships at every theme size, so launchers can name it.
for app in writer calc impress draw base math; do
    for size in 16 22 24 32 48 64 96 128 192 256 512; do
        test -s "$payload/usr/share/icons/hicolor/${size}x${size}/apps/norvi-office-$app.png"
    done
done
# The agent bridge, design pack, MCP server, open fonts and the font substitution file.
for item in usr/share/norvi-office/extensions/NorviAgentBridge.oxt usr/share/norvi-office/extensions/NorviDesign.oxt \
        usr/share/norvi-office/agent/norvi_office_mcp.py usr/share/norvi-office/agent/schemas.py usr/bin/norvi-office-mcp \
        usr/share/fontconfig/conf.avail/30-norvi-office-fonts.conf usr/share/doc/norvi-office/fonts/SourceSerif4-OFL.txt; do
    test -s "$payload/$item"
done
test "$(find "$payload/usr/share/fonts/truetype/norvi-office" -name '*.ttf' | wc -l)" -ge 11
python3 - "$payload/usr/share/norvi-office/extensions" <<'PY'
import sys, zipfile
folder = sys.argv[1]
bridge = set(zipfile.ZipFile(folder + "/NorviAgentBridge.oxt").namelist())
design = set(zipfile.ZipFile(folder + "/NorviDesign.oxt").namelist())
assert "pythonpath/norvi_agent/chart_styles.py" in bridge and "agent_bridge.py" in bridge
assert "templates/Norvi/Report.ott" in design and "defaults/writer.ott" in design
assert "Common.xcu" not in design, "font substitution belongs to the fontconfig file"
assert "ribbon_commands.py" in design and "ProtocolHandler.xcu" in design, "the ribbon's style commands"
PY
test "$(NORVI_OFFICE_AGENT_SOCKET=/nonexistent python3 "$payload/usr/share/norvi-office/agent/norvi_office_mcp.py" tools | wc -l)" = 26
test -d "$payload/usr/share/norvi-office/experimental/motion"
cd /tmp
xvfb-run -a dbus-run-session -- /usr/bin/python3 "$root/scripts/smoke_installed.py" "$payload" "$root/norvi-office/experiments/native-header/fixtures.py"
# Writer's style buttons: their commands apply styles and report the cursor's style in real Writer.
/usr/bin/python3 "$root/scripts/qualify_ribbon_commands.py" "$payload"
