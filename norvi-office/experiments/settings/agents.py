"""The Agents page: what the Norvi Office agent bridge allows, the documents it sees, and the agents set up here.

Changes go through the bridge's own commands (dev.norvi.agent:), so they keep its rules: lowering access
works at once, and raising it asks in Office first. Nothing here holds the access bar's key.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent

STATUS_LINE = re.compile(r"^[* ] (d\d+) (\w+) · (.*) · access (\S+)$")
# Agent clients norvi-office-mcp can register, and where each keeps its MCP servers.
CLIENTS = (("claude", "Claude Code", "Helios and terminal sessions"), ("codex", "Codex", "OpenAI's coding agent"),
           ("gemini", "Gemini CLI", "Google's coding agent"), ("opencode", "opencode", "Any model provider"))
MODES = {"ask": "AgentModeAsk", "allow": "AgentModeAll", "off": "AgentModeOff"}
LEVELS = {"edit": "Allow editing", "read": "Read only", "revoke": "Stop"}


def mcp():
    """The bridge's command-line client from this installation (or the source tree), so both always match."""
    for script in (HERE.parents[1] / "agent/norvi_office_mcp.py", HERE.parent / "agent-bridge/mcp/norvi_office_mcp.py"):
        if script.is_file():
            return [sys.executable, str(script)]
    return [shutil.which("norvi-office-mcp") or "/usr/bin/norvi-office-mcp"]


def status(timeout=10):
    """The bridge's view: mode, scripts, and (id, kind, title, access) for each open document; None when the
    bridge does not answer."""
    try:
        result = subprocess.run([*mcp(), "status"], capture_output=True, text=True, timeout=timeout,
                                env=dict(os.environ, NORVI_OFFICE_CLIENT="Office Settings"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = result.stdout.splitlines()
    if result.returncode or not lines or "access " not in lines[0]:
        return None
    head = lines[0].split("access ", 1)[1]
    mode = head.split()[0]
    documents = []
    for line in lines[1:]:
        match = STATUS_LINE.match(line)
        if match:
            ident, kind, middle, level = match.groups()
            documents.append((ident, kind, middle.split(" · ")[0], level))
    return {"mode": mode, "all_documents_session": "all documents allowed this session" in head,
            "scripts": "scripts allowed" in head, "documents": documents}


def registered(client, home=None):
    """Whether norvi-office is registered with a client, from the file the client itself keeps."""
    home = Path(home or Path.home())
    config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    try:
        if client == "claude":
            return "norvi-office" in json.loads((home / ".claude.json").read_text()).get("mcpServers", {})
        if client == "codex":
            return "[mcp_servers.norvi-office]" in (home / ".codex/config.toml").read_text()
        if client == "gemini":
            return "norvi-office" in json.loads((home / ".gemini/settings.json").read_text()).get("mcpServers", {})
        if client == "opencode":
            return "norvi-office" in json.loads((config / "opencode/opencode.json").read_text()).get("mcp", {})
    except (OSError, ValueError, AttributeError):
        return False
    return False


def installed(client):
    return shutil.which(client) is not None


def register(client):
    """Register norvi-office with a client through the CLI that knows each client's format."""
    result = subprocess.run([*mcp(), "install", client, "--apply"], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip().splitlines()[-1] if
                           (result.stderr or result.stdout).strip() else "registration failed")
    return result.stdout.strip()


def switch_position(status):
    """Where the access switch stands, as Office's own switch shows it: All documents for a session in which
    every document was allowed, though the saved mode is still Ask first."""
    if status["mode"] == "off":
        return "off"
    return "allow" if status["mode"] == "allow" or status.get("all_documents_session") else "ask"


def mode_asks(wanted, current):
    """Whether Office asks before the access switch moves from `current` to `wanted` (positions as
    switch_position gives them). Turning access off, or down from All documents to Ask first, applies at
    once; anything that raises it, leaving Off included, asks."""
    return not (wanted == "off" or (wanted == "ask" and current == "allow"))


def grant_asks(level):
    """Whether Office asks before a document's access changes from outside the access bar: every grant does,
    read only included; stopping access does not."""
    return level != "revoke"


def mode_command(mode):
    return "dev.norvi.agent:" + MODES[mode]


def grant_command(document, level):
    return f"dev.norvi.agent:grant?doc={document}&level={level}"
