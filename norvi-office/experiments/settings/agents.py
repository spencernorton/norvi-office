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
# The page's agents: (row, name, where it runs).
CLIENTS = (("helios", "Helios", "Kimi, Muse and OpenRouter sessions in Helios"),
           ("claude", "Claude Code", "Helios and terminal sessions"), ("codex", "Codex", "OpenAI's coding agent"),
           ("gemini", "Gemini", "Antigravity in Helios, or the Gemini CLI"),
           ("opencode", "opencode", "Any model provider"))
# The programs behind each row, as (norvi-office-mcp install client, override variable, where to look), found
# where Helios finds them: the override first, then each command on PATH or path in turn.
# Gemini comes as Antigravity's agy, which Helios runs, and as the Gemini CLI; each keeps its own list.
PROGRAMS = {"helios": (("helios", None, ("helios",)),),
            "claude": (("claude", "HELIOS_CLAUDE_BINARY", (
                "claude", "~/.local/bin/claude", "~/.local/share/claude/versions/*",
                "~/.vscode*/extensions/anthropic.claude-code-*-linux-x64/resources/native-binary/claude",
                "~/.local/share/JetBrains/*/claude-code/*linux-x64/resources/native-binary/claude")),),
            "codex": (("codex", None, ("codex",)),),
            "gemini": (("antigravity", "HELIOS_GOOGLE_BINARY", ("agy", "~/.gemini/antigravity/bin/agy",
                                                                "~/.local/bin/agy", "/opt/homebrew/bin/agy",
                                                                "/usr/local/bin/agy")),
                       ("gemini", None, ("gemini",))),
            "opencode": (("opencode", None, ("opencode", "~/.opencode/bin/opencode")),)}
MUSE = ("HELIOS_MUSE_BINARY", ("muse", "~/.local/bin/muse", "/opt/homebrew/bin/muse", "/usr/local/bin/muse"))
# Helios uses these overrides alone when they are set; an unusable Claude override falls through.
STRICT_OVERRIDES = {"HELIOS_MUSE_BINARY", "HELIOS_GOOGLE_BINARY"}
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


def listed(program, home=None):
    """Whether norvi-office is in the MCP servers one program lists (by install client), read from the
    file the program itself keeps."""
    home = Path(home or Path.home())
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")

    def has(path, section):
        return "norvi-office" in json.loads(path.read_text()).get(section, {})
    try:
        if program == "codex":
            return "[mcp_servers.norvi-office]" in (home / ".codex/config.toml").read_text()
        if program == "helios":
            # Helios's selection of shared tools, as Helios's own loader accepts it (it loads none of them
            # over one bad entry), and Muse's own list, in the file Helios keeps it in, where Muse is here.
            state = Path(os.environ.get("HELIOS_STATE_DIR", "").strip() or home / ".helios").expanduser()
            selection, muse = state / "estate-mcp.json", home / ".config/muse/settings.json"
            return (has(selection, "servers") and has(Path(json.loads(selection.read_text())["source"]), "mcpServers")
                    and helios_loads(selection)
                    and (not (muse.exists() or found(*MUSE, home)) or has(muse, "mcpServers")))
        path, section = {"claude": (home / ".claude.json", "mcpServers"),
                         "gemini": (home / ".gemini/settings.json", "mcpServers"),
                         "antigravity": (home / ".gemini/config/mcp_config.json", "mcpServers"),
                         "opencode": (config / "opencode/opencode.json", "mcp")}[program]
        return has(path, section)
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return False


def found(override, commands, home):
    """Whether a program is here, looked for where Helios looks, without running it."""
    def runnable(path):
        return path.is_file() and os.access(path, os.X_OK)
    if override and os.environ.get(override):
        if runnable(Path(os.environ[override]).expanduser()):
            return True
        if override in STRICT_OVERRIDES:
            return False
    return any(any(runnable(path) for path in home.glob(command[2:])) if command.startswith("~/") and "*" in command
               else runnable(home / command[2:] if command.startswith("~/") else Path(command))
               if command.startswith(("~/", "/")) else shutil.which(command) for command in commands)


def helios_loads(selection):
    """Whether Helios's own loader accepts its selection (it refuses all of it over one bad entry); taken as
    yes where Helios's loader is not importable."""
    try:
        from helios.backend.estate_config import EstateConfigError, load_selected
    except ImportError:
        return True
    try:
        load_selected(selection)
    except EstateConfigError:
        return False
    return True


def programs(client, home=None):
    """The install clients of a row's programs that are installed here."""
    home = Path(home or Path.home())
    return [program for program, override, commands in PROGRAMS[client] if found(override, commands, home)]


def installed(client, home=None):
    return bool(programs(client, home))


def registered(client, home=None):
    """Whether a row's agent has norvi-office: every installed program behind it lists it (any of them, when
    none is installed here)."""
    present = programs(client, home)
    if present:
        return all(listed(program, home) for program in present)
    return any(listed(program, home) for program, _override, _commands in PROGRAMS[client])


def register(client, home=None):
    """Register norvi-office with each installed program behind a row that does not list it yet, through
    the CLI that knows each program's format."""
    done = []
    for program in programs(client, home) or [PROGRAMS[client][0][0]]:
        if listed(program, home):
            continue
        result = subprocess.run([*mcp(), "install", program, "--apply"], capture_output=True, text=True,
                                timeout=60)
        output = (result.stderr or result.stdout).strip()
        if result.returncode:
            raise RuntimeError(output.splitlines()[-1] if output else "registration failed")
        done.append(result.stdout.strip())
    return "\n".join(done)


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
