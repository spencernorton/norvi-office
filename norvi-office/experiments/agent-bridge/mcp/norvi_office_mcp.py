#!/usr/bin/env python3
"""Norvi Office MCP server (stdio) and command-line client. Python standard library only.

    norvi-office-mcp                      run the MCP server on stdin/stdout (what agents launch)
    norvi-office-mcp status               show open documents
    norvi-office-mcp tools                list tools
    norvi-office-mcp call TOOL [JSON|-]   call one tool (for shell-only agents and scripts)
    norvi-office-mcp config CLIENT        print the config snippet for claude, codex, gemini, opencode, json
    norvi-office-mcp install CLIENT       register with an agent: claude, codex, gemini, antigravity, opencode
                                          or helios (dry run; add --apply to write)
"""
import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIMIT = 64 * 1024 * 1024


def load_schemas():
    for candidate in (HERE / "schemas.py", HERE.parent / "extension/pythonpath/norvi_agent/schemas.py"):
        if candidate.exists():
            spec = importlib.util.spec_from_file_location("norvi_office_schemas", candidate)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise SystemExit("norvi-office-mcp: schemas.py is missing beside the server")


schemas = load_schemas()


def socket_path():
    override = os.environ.get("NORVI_OFFICE_AGENT_SOCKET")
    if override:
        return Path(override)
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "norvi-office" / "agent.sock"


class OfficeUnavailable(Exception):
    """The request may or may not have reached Office."""


class OfficeNotRunning(OfficeUnavailable):
    """The request never reached Office, so nothing happened."""


class Office:
    """One persistent connection to the bridge inside Office; reconnects when Office restarts."""

    def __init__(self, client):
        self.client = client
        self.sock = None
        self.stream = None
        self.counter = 0
        self.lock = threading.Lock()

    def connect(self):
        path = socket_path()
        if not path.exists():
            raise OfficeNotRunning("Office is not running (or the agent bridge is not installed in its profile).")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(str(path))
        except OSError as error:
            sock.close()
            raise OfficeNotRunning("Office is not running (its agent socket does not answer).") from error
        self.sock = sock
        self.stream = sock.makefile("rb")

    def close(self):
        try:
            if self.sock is not None:
                self.sock.close()
        except OSError:
            pass
        self.sock = None
        self.stream = None

    def call(self, tool, args, timeout=200):
        """Send one request. It is sent again only if it never reached Office (a connection left over from
        an Office that has since restarted); once sent, a lost reply is reported, never retried, because the
        edit may already have happened."""
        with self.lock:
            for attempt in (1, 2):
                sent = False
                try:
                    if self.sock is None:
                        self.connect()
                    self.counter += 1
                    payload = {"id": self.counter, "tool": tool, "args": args, "client": self.client}
                    self.sock.settimeout(timeout)
                    self.sock.sendall(json.dumps(payload, ensure_ascii=False).encode() + b"\n")
                    sent = True
                    line = self.stream.readline(LIMIT)
                    if not line:
                        raise ConnectionError("closed")
                    return json.loads(line)
                except (OSError, ValueError) as error:
                    self.close()
                    if sent:
                        raise OfficeUnavailable(
                            f"Lost the connection to Office while it handled {tool} ({type(error).__name__}). It "
                            "may or may not have run: check the document before trying again.") from error
                    if attempt == 2:
                        raise OfficeNotRunning(f"Office is not answering ({type(error).__name__}).") from error


def launcher_command(app):
    custom = os.environ.get("NORVI_OFFICE_LAUNCH")
    if custom:
        return [part.replace("{app}", app) for part in custom.split()]
    # The desktop integration's launcher, which the menu entries use, starts the Norvi profile where the bridge
    # lives. The packaged /usr/bin one starts the stock profile, so it comes second.
    for norvi in (Path.home() / ".local/bin/norvi-office", shutil.which("norvi-office")):
        if norvi and Path(norvi).exists():
            return [str(norvi), "--desktop", "--app", app]
    return ["libreoffice"] if app == "startcenter" else ["libreoffice", "--" + app]


def start_office():
    """Start Office on its Start Center, with no document, and wait for the bridge. The agent's own
    office_open then opens the document, so its options (template, read only) and its access apply."""
    subprocess.Popen(launcher_command("startcenter"), start_new_session=True, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            probe.connect(str(socket_path()))
            probe.close()
            return
        except OSError:
            time.sleep(0.4)
    raise OfficeNotRunning("Office did not start its agent bridge within 60 s. Is the Norvi Office Agent Bridge "
                           "extension installed in the Office profile?")


def tool_result(office, name, args):
    """Call a tool and shape the reply as MCP content."""
    try:
        reply = office.call(name, args)
    except OfficeNotRunning as error:
        # Only a request that never reached Office may start it; a lost reply is reported below instead.
        if name == "office_open":
            try:
                start_office()
                reply = office.call(name, args)
            except OfficeUnavailable as second:
                return error_content(str(second))
        elif name == "office_help":
            topic = (args.get("topic") or "all").lower()
            return {"content": [{"type": "text", "text": schemas.GUIDE.get(topic, schemas.GUIDE["all"])}]}
        else:
            return error_content(f"{error} Use office_open to start Office with a document, or ask the user to "
                                 "open it.")
    except OfficeUnavailable as error:
        return error_content(str(error))
    if not reply.get("ok"):
        error = reply.get("error") or {}
        return error_content(error.get("message") or "Office reported an error.")
    result = reply.get("result") or {}
    text = result.get("text")
    if text is None and "data" in result:
        text = json.dumps(result["data"], ensure_ascii=False, indent=1)
    if text is None:
        text = json.dumps({k: v for k, v in result.items() if k != "images"}, ensure_ascii=False)
    content = [{"type": "text", "text": text}]
    for image in result.get("images") or []:
        content.append({"type": "image", "data": image["data"], "mimeType": image.get("mime", "image/png")})
    return {"content": content}


FRIENDLY = {"claude-code": "Claude Code", "claude": "Claude", "codex-mcp-client": "Codex", "codex": "Codex",
            "gemini-cli": "Gemini CLI", "gemini": "Gemini", "opencode": "opencode", "cursor": "Cursor",
            "cursor-vscode": "Cursor", "goose": "Goose", "kimi": "Kimi", "zed": "Zed"}


def display_name(raw):
    """How the user sees the agent in Office's access bar: 'Helios (Claude Code)' when Helios runs it."""
    name = FRIENDLY.get(str(raw or "").lower(), raw or "An agent")
    return f"Helios ({name})" if os.environ.get("HELIOS_CHILD_GROUP") else name


def error_content(message):
    return {"content": [{"type": "text", "text": message}], "isError": True}


def listed_tools(profile, protocol):
    names = schemas.COMPACT if profile == "compact" else schemas.TOOL_NAMES
    tools = []
    for name in names:
        spec = dict(schemas.BY_NAME[name])
        if protocol == "2024-11-05":
            spec = {k: v for k, v in spec.items() if k in ("name", "description", "inputSchema")}
        elif protocol == "2025-03-26":
            spec.pop("title", None)
        tools.append(spec)
    return tools


def serve(profile, client):
    office = Office(client)
    protocol = PROTOCOLS[1]
    out = sys.stdout

    def send(payload):
        out.write(json.dumps(payload, ensure_ascii=False) + "\n")
        out.flush()

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            request = json.loads(raw)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        if isinstance(request, list):  # JSON-RPC batches are not used by MCP clients; answer each.
            items = request
        else:
            items = [request]
        for item in items:
            if not isinstance(item, dict) or "id" not in item:
                continue  # notifications (initialized, cancelled) need no reply
            rid = item["id"]
            method = item.get("method")
            params = item.get("params") or {}
            try:
                if method == "initialize":
                    wanted = params.get("protocolVersion")
                    protocol = wanted if wanted in PROTOCOLS else PROTOCOLS[1]
                    if client == "agent":
                        office.client = display_name((params.get("clientInfo") or {}).get("name"))
                    result = {"protocolVersion": protocol, "capabilities": {"tools": {"listChanged": False}},
                              "serverInfo": {"name": "norvi-office", "version": schemas.VERSION},
                              "instructions": schemas.INSTRUCTIONS}
                elif method == "ping":
                    result = {}
                elif method == "tools/list":
                    result = {"tools": listed_tools(profile, protocol)}
                elif method == "tools/call":
                    name = params.get("name")
                    if name not in schemas.BY_NAME:
                        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602,
                                                                     "message": f"Unknown tool {name}"}})
                        continue
                    result = tool_result(office, name, params.get("arguments") or {})
                elif method in ("resources/list", "prompts/list", "resources/templates/list"):
                    result = {method.split("/")[0] if method != "resources/templates/list" else "resourceTemplates": []}
                else:
                    send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found"}})
                    continue
                send({"jsonrpc": "2.0", "id": rid, "result": result})
            except Exception as error:  # keep serving whatever one request does
                send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": str(error)}})


# ---------------------------------------------------------------- command line

def server_command():
    return [sys.executable, str(Path(__file__).resolve())]


def snippet(client):
    command = server_command()
    if client == "claude":
        return "claude mcp add --scope user norvi-office -- " + " ".join(command)
    if client == "codex":
        return ("[mcp_servers.norvi-office]\ncommand = " + json.dumps(command[0]) + "\nargs = " +
                json.dumps(command[1:]) + "\nstartup_timeout_sec = 20\ntool_timeout_sec = 240\n")
    if client == "opencode":
        return json.dumps({"mcp": {"norvi-office": {"type": "local", "command": command, "enabled": True}}},
                          indent=2)
    return json.dumps({"mcpServers": {"norvi-office": {"type": "stdio", "command": command[0],
                                                       "args": command[1:]}}}, indent=2)


INSTALL_CLIENTS = ("claude", "codex", "gemini", "antigravity", "opencode", "helios")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def config_home():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def helios_state():
    """Helios's state directory, found the way Helios finds it."""
    return Path(os.environ.get("HELIOS_STATE_DIR", "").strip() or Path.home() / ".helios").expanduser()


def load_settings(path):
    """A JSON settings file as an object ({} when there is none), and the bytes it was read from (None when
    there is none). Anything else stops the install and leaves the file as it was."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}, None
    except OSError as error:
        raise SystemExit(f"{path} could not be read; left unchanged.") from error
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise SystemExit(f"{path} could not be read as JSON; left unchanged.") from error
    if not isinstance(data, dict):
        raise SystemExit(f"{path} is not a JSON object; left unchanged.")
    return data, raw


def read_settings(path):
    return load_settings(path)[0]


def settings_bytes(data):
    """A settings file's contents as written, so a check reads the same bytes as the program will."""
    return (json.dumps(data, indent=2) + "\n").encode()


def current_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def replace_file(path, data, mode, unchanged=None):
    """Write a file in one step through a new private file beside it. Whatever is at the path now, a link
    included, is replaced rather than written through. With `unchanged`, the file is replaced only if that
    still holds just before the replacement, the last moment Helios's own setup checks too."""
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), mode)
        if unchanged is not None and not unchanged():
            raise SystemExit(f"{path} changed while Norvi Office was being added; left as it is now. Try again.")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def write_settings(path, data, before):
    """Replace a settings file, keeping its permissions and a copy of the old one beside it, unless it
    changed since it was read (`before`, None when it did not exist): another program's change is never
    overwritten. These files often hold other servers' credentials: a new file and the copy are readable
    by the owner only."""
    path = path.resolve()  # a settings file that links elsewhere is updated where it lives
    path.parent.mkdir(parents=True, exist_ok=True)
    if current_bytes(path) != before:
        raise SystemExit(f"{path} changed while Norvi Office was being added; left as it is now. Try again.")
    mode = stat.S_IMODE(path.stat().st_mode) if before is not None else 0o600
    if before is not None:
        replace_file(path.with_name(path.name + ".bak-norvi-office"), before, 0o600)
    replace_file(path, settings_bytes(data), mode, unchanged=lambda: current_bytes(path) == before)


def add_server(path, section, entry, apply):
    """Add norvi-office to one list of MCP servers in a JSON settings file and keep everything else in it.
    The preview shows only the entry it adds, because the file's other servers may carry credentials."""
    data, before = load_settings(path)
    servers = data.setdefault(section, {})
    if not isinstance(servers, dict):
        raise SystemExit(f"{path} has no usable {section} list; left unchanged.")
    if not apply:
        return f"Would add to {section} in {path}:\n" + json.dumps({"norvi-office": entry}, indent=2)
    servers["norvi-office"] = entry
    write_settings(path, data, before)
    return f"Registered in {path} (backup beside it)."


def runnable(path):
    return path.is_file() and os.access(path, os.X_OK)


# Where Helios looks for the programs it runs: its override variable first, then each command on PATH or
# path in turn (helios.backend.claude_binary and muse_binary). Helios uses the Muse and Antigravity
# overrides alone when they are set; an unusable Claude override falls through to the other places.
CLAUDE = ("HELIOS_CLAUDE_BINARY", ("claude", "~/.local/bin/claude", "~/.local/share/claude/versions/*",
                                   "~/.vscode*/extensions/anthropic.claude-code-*-linux-x64/resources/native-binary/claude",
                                   "~/.local/share/JetBrains/*/claude-code/*linux-x64/resources/native-binary/claude"))
MUSE = ("HELIOS_MUSE_BINARY", ("muse", "~/.local/bin/muse", "/opt/homebrew/bin/muse", "/usr/local/bin/muse"))
STRICT_OVERRIDES = {"HELIOS_MUSE_BINARY", "HELIOS_GOOGLE_BINARY"}
SELECTION_LIMIT = 16 * 1024  # the most of its selection Helios reads (estate_config.load_selected)


def version_order(path):
    """Sorts 2.1.100 after 2.1.99, as Helios sorts installed versions."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(path))]


def find_program(override, commands, home=None):
    """A program's path, found where Helios finds it, without running it; None when it is not here."""
    home = Path(home or Path.home())
    if override and os.environ.get(override):
        path = Path(os.environ[override]).expanduser()
        if runnable(path) or override in STRICT_OVERRIDES:
            return path if runnable(path) else None
    for command in commands:
        if command.startswith("~/") and "*" in command:  # an installer's versions: the newest that runs
            path = next((path for path in sorted(home.glob(command[2:]), key=version_order, reverse=True)
                         if runnable(path)), None)
            if path:
                return path
        elif command.startswith(("~/", "/")):
            path = home / command[2:] if command.startswith("~/") else Path(command)
            if runnable(path):
                return path
        elif shutil.which(command):
            return Path(shutil.which(command))
    return None


def helios_problem(definition):
    """Why Helios would refuse a server's definition, by the rules its loader applies, or None."""
    if not isinstance(definition, dict) or definition.get("type", "stdio") != "stdio":
        return "Helios shares only servers it starts itself (stdio)"
    if set(definition) - {"type", "command", "args", "env"}:
        return "it has settings Helios does not take"
    command, args, env = definition.get("command"), definition.get("args", []), definition.get("env", {})
    if not isinstance(command, str) or "\0" in command or not Path(command).is_absolute():
        return "its command needs an absolute path"
    if not isinstance(args, list) or len(args) > 32 or any(
            not isinstance(arg, str) or "\0" in arg or len(arg) > 8192 for arg in args):
        return "its arguments are not a short list of text"
    if not isinstance(env, dict) or any(not isinstance(name, str) or not ENV_NAME.fullmatch(name)
                                        or not isinstance(value, str) or "\0" in value
                                        for name, value in env.items()):
        return "its environment is not plain NAME and text pairs"
    return None


def helios_refusal(selection, source=None):
    """Why Helios's own loader would refuse a selection, or None (also where Helios is not installed).
    `source` stands in for the contents of the selection's source file, to check a change before making
    it."""
    try:
        from helios.backend.estate_config import EstateConfigError, load_selected
    except ImportError:
        return None
    with tempfile.TemporaryDirectory() as folder:  # private to the owner, and gone afterwards
        trial = dict(selection)
        if source is not None:  # differs from the final selection only in this path
            (Path(folder) / "source.json").write_bytes(settings_bytes(source))
            trial["source"] = str(Path(folder) / "source.json")
        (Path(folder) / "estate-mcp.json").write_bytes(settings_bytes(trial))  # the bytes install writes
        try:
            load_selected(Path(folder) / "estate-mcp.json")
        except EstateConfigError as error:  # its messages name fields and reasons, never values
            return str(error)
    return None


def install_helios(command, apply):
    """Add norvi-office to the tools Helios shares. Kimi and OpenRouter sessions take Helios's selection
    of MCP servers; Muse keeps a list of its own, which gets an entry too. Helios reads each selected
    server's definition from the selection's source (Claude Code's settings unless set otherwise), so the
    source needs norvi-office first. Helios refuses the whole selection over one bad entry, which would
    cost its agents every shared tool, so the result is checked before anything is written: by Helios's
    rules, and by Helios's own loader where Helios is installed."""
    path = helios_state() / "estate-mcp.json"
    claude = Path.home() / ".claude.json"
    selection, selection_before = load_settings(path)
    selection = selection or {"version": 2, "source": str(claude), "servers": {}}
    if (selection.get("version") != 2 or not isinstance(selection.get("servers"), dict)
            or not isinstance(selection.get("source"), str) or not Path(selection["source"]).is_absolute()):
        raise SystemExit(f"{path} is in a form this version does not know; left unchanged.")
    source = Path(selection["source"])
    source_data, source_before = load_settings(source)
    servers = source_data.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise SystemExit(f"{source} has no usable mcpServers list; left unchanged.")
    definition = servers.get("norvi-office")
    register_claude = definition is None and source == claude
    if register_claude:  # what `claude mcp add` writes, checked before it is written
        definition = {"type": "stdio", "command": command[0], "args": command[1:], "env": {}}
        source_data = {**source_data, "mcpServers": {**servers, "norvi-office": definition}}
    if definition is None:
        raise SystemExit(f"Add norvi-office to {source} first: Helios shares the servers listed there.")
    problem = helios_problem(definition)
    if problem:
        raise SystemExit(f"Helios cannot share the norvi-office entry in {source}: {problem}. Left unchanged.")
    # The names Helios lets through to the server, pinned as its own setup pins them.
    selection["servers"] = {**selection["servers"], "norvi-office": sorted(definition.get("env", {}))}
    # The staged check reads the selection with a stand-in source path, so its size is checked as written.
    refusal = ("its selection would be larger than Helios reads" if len(settings_bytes(selection)) > SELECTION_LIMIT
               else helios_refusal(selection, source_data if register_claude else None))
    if refusal:
        raise SystemExit(f"Helios would not load its tools with this entry ({refusal}); left unchanged.")
    steps = []
    if register_claude and not find_program(*CLAUDE):
        # Claude Code is not here to write its own settings: the file Helios reads gets the checked entry.
        if apply:
            write_settings(source, source_data, source_before)
        steps.append(f"{'Added' if apply else 'Would add'} norvi-office to {source}, where Helios reads it.")
    elif register_claude:
        steps.append(install("claude", apply))
    if register_claude and apply:  # check the source as written, and the selection as it will be written
        definition = read_settings(source).get("mcpServers", {}).get("norvi-office")
        refusal = helios_problem(definition) if definition is not None else f"{source} does not list it"
        if not refusal:
            selection["servers"]["norvi-office"] = sorted(definition.get("env", {}))
            refusal = helios_refusal(selection)
        if refusal:
            raise SystemExit(f"norvi-office is in {source} now, but Helios would not load its tools with it "
                             f"({refusal}); Helios's settings left unchanged.")
    # Muse's list, where Helios keeps it; created as Helios's own setup creates it when Muse has none yet.
    muse = Path.home() / ".config/muse/settings.json"
    if muse.exists() or find_program(*MUSE):
        steps.append(add_server(muse, "mcpServers", {"type": "stdio", "mode": "optional", "command": command[0],
                                                     "args": command[1:]}, apply))
    # Helios's own list last: it is what shows Helios as set up, so a failure before it leaves the step to redo.
    if apply:
        write_settings(path, selection, selection_before)
        steps.append(f"Added to the tools Helios shares, in {path} (backup beside it).")
    else:
        steps.append(f"Would add norvi-office to the tools Helios shares, in {path}.")
    return "\n".join(steps)


def install(client, apply):
    command = server_command()
    if client in ("claude", "codex"):
        program = find_program(*CLAUDE) if client == "claude" else find_program(None, ("codex",))
        if program is None:
            raise SystemExit(("Claude Code" if client == "claude" else "Codex") + " was not found here.")
        argv = [str(program), "mcp", "add", *(("--scope", "user") if client == "claude" else ()), "norvi-office",
                "--", *command]
        if not apply:
            return "Would run: " + " ".join(argv)
        subprocess.run(argv, check=True)
        return ("Registered with Claude Code (user scope). New sessions, including Helios's, will see it."
                if client == "claude" else "Registered with Codex.")
    if client == "helios":
        return install_helios(command, apply)
    files = {"gemini": (Path.home() / ".gemini/settings.json", "mcpServers",
                        {"command": command[0], "args": command[1:], "timeout": 240000}),
             # Antigravity's agy, the Gemini that Helios runs, keeps its own list.
             "antigravity": (Path.home() / ".gemini/config/mcp_config.json", "mcpServers",
                             {"command": command[0], "args": command[1:]}),
             "opencode": (config_home() / "opencode/opencode.json", "mcp",
                          {"type": "local", "command": command, "enabled": True})}
    if client in files:
        return add_server(*files[client], apply)
    raise SystemExit("Clients: " + ", ".join(INSTALL_CLIENTS) + " (or use config json for others).")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="norvi-office-mcp", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", choices=("full", "compact"), default=os.environ.get("NORVI_OFFICE_MCP_PROFILE",
                                                                                         "full"))
    parser.add_argument("--client", default=os.environ.get("NORVI_OFFICE_CLIENT", "agent"),
                        help="Name shown to the user in Office (default: the MCP client's own name).")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve")
    sub.add_parser("status")
    sub.add_parser("tools")
    call = sub.add_parser("call")
    call.add_argument("tool")
    call.add_argument("arguments", nargs="?", default="{}")
    config = sub.add_parser("config")
    config.add_argument("client", choices=("claude", "codex", "gemini", "opencode", "json"))
    setup = sub.add_parser("install")
    setup.add_argument("client", choices=INSTALL_CLIENTS)
    setup.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        return serve(args.profile, args.client)
    if args.command == "tools":
        for spec in listed_tools(args.profile, PROTOCOLS[0]):
            print(f"{spec['name']}: {spec['description']}")
        return 0
    if args.command == "config":
        print(snippet(args.client))
        return 0
    if args.command == "install":
        print(install(args.client, args.apply))
        return 0
    office = Office(args.client if args.client != "agent" else "command line")
    if args.command == "status":
        name, payload = "office_status", {}
    else:
        name = args.tool
        raw = sys.stdin.read() if args.arguments == "-" else args.arguments
        payload = json.loads(raw or "{}")
    result = tool_result(office, name, payload)
    for item in result["content"]:
        if item["type"] == "text":
            print(item["text"])
        else:
            print(f"[{item['mimeType']} image, {len(base64.b64decode(item['data']))} bytes]")
    return 1 if result.get("isError") else 0


if __name__ == "__main__":
    sys.exit(main())
