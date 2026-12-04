#!/usr/bin/env python3
"""Norvi Office MCP server (stdio) and command-line client. Python standard library only.

    norvi-office-mcp                      run the MCP server on stdin/stdout (what agents launch)
    norvi-office-mcp status               show open documents
    norvi-office-mcp tools                list tools
    norvi-office-mcp call TOOL [JSON|-]   call one tool (for shell-only agents and scripts)
    norvi-office-mcp config CLIENT        print the config snippet for claude, codex, gemini, opencode, json
    norvi-office-mcp install CLIENT       register with an agent (dry run; add --apply to write)
"""
import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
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


def install(client, apply):
    command = server_command()
    if client == "claude":
        argv = ["claude", "mcp", "add", "--scope", "user", "norvi-office", "--", *command]
        if not apply:
            return "Would run: " + " ".join(argv)
        subprocess.run(argv, check=True)
        return "Registered with Claude Code (user scope). New sessions, including Helios's, will see it."
    if client == "codex":
        argv = ["codex", "mcp", "add", "norvi-office", "--", *command]
        if not apply:
            return "Would run: " + " ".join(argv)
        subprocess.run(argv, check=True)
        return "Registered with Codex."
    if client in ("gemini", "opencode"):
        path = (Path.home() / ".gemini/settings.json") if client == "gemini" else \
            (Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "opencode/opencode.json")
        data = json.loads(path.read_text()) if path.exists() else {}
        if client == "gemini":
            data.setdefault("mcpServers", {})["norvi-office"] = {"command": command[0], "args": command[1:],
                                                                 "timeout": 240000}
        else:
            data.setdefault("mcp", {})["norvi-office"] = {"type": "local", "command": command, "enabled": True}
        if not apply:
            return f"Would write {path}:\n" + json.dumps(data.get("mcpServers", data.get("mcp")), indent=2)
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak-norvi-office"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n")
        return f"Registered in {path} (backup beside it)."
    raise SystemExit("Clients: claude, codex, gemini, opencode (or use config json for others).")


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
    setup.add_argument("client", choices=("claude", "codex", "gemini", "opencode"))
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
