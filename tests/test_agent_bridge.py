"""The agent bridge's contract and MCP server, without a running Office.

The live behaviour (every tool against real Writer, Calc, Impress and Draw documents, and the
consent bar) is qualified by norvi-office/experiments/agent-bridge/qualify.py.
"""
import ast
import importlib.util
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "norvi-office/experiments/agent-bridge"
PACKAGE = BRIDGE / "extension/pythonpath/norvi_agent"
SERVER = BRIDGE / "mcp/norvi_office_mcp.py"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


schemas = load("agent_schemas", PACKAGE / "schemas.py")


class Server:
    def __init__(self, *arguments, env=None):
        environment = dict(os.environ, NORVI_OFFICE_AGENT_SOCKET="/nonexistent/norvi-office/agent.sock")
        environment.pop("HELIOS_CHILD_GROUP", None)
        environment.update(env or {})
        self.process = subprocess.Popen([sys.executable, str(SERVER), *arguments], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True, env=environment)
        self.counter = 0

    def request(self, method, params=None):
        self.counter += 1
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.counter, "method": method,
                                             "params": params or {}}) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def close(self):
        self.process.stdin.close()
        self.process.wait(10)
        self.process.stdout.close()


class ContractTests(unittest.TestCase):
    def test_every_listed_tool_has_a_handler(self):
        tree = ast.parse((PACKAGE / "tools.py").read_text())
        handlers = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "HANDLERS":
                handlers = {key.value for key in node.value.keys}
        self.assertIsNotNone(handlers)
        direct = {"office_help", "office_status", "office_open"}
        self.assertEqual(handlers | direct, set(schemas.TOOL_NAMES))

    def test_schemas_are_strict_and_described(self):
        for spec in schemas.TOOLS:
            schema = spec["inputSchema"]
            self.assertFalse(schema["additionalProperties"], spec["name"])
            self.assertTrue(set(schema["required"]) <= set(schema["properties"]), spec["name"])
            self.assertLess(len(spec["description"]), 600, spec["name"])
        self.assertTrue(set(schemas.COMPACT) <= set(schemas.TOOL_NAMES))
        self.assertEqual(len(schemas.TOOLS), 26)

    def test_reads_never_need_edit_access(self):
        for name in ("office_status", "doc_read", "doc_outline", "doc_find", "doc_render", "doc_inspect"):
            self.assertFalse(schemas.needs_edit(name, {}), name)
        self.assertFalse(schemas.needs_edit("chart", {"action": "list"}))
        self.assertFalse(schemas.needs_edit("office_command", {"search": "sort"}))
        self.assertTrue(schemas.needs_edit("office_command", {"command": ".uno:Bold"}))
        self.assertTrue(schemas.needs_edit("calc_write", {"values": [[1]]}))
        self.assertTrue(schemas.needs_edit("office_undo", {"action": "undo"}))
        self.assertFalse(schemas.needs_edit("office_undo", {"action": "history"}))

    def test_unsafe_conditional_formats_are_not_offered(self):
        # LibreOffice 26.2 crashes when these are filled through the API; the bridge refuses them.
        text = json.dumps(schemas.BY_NAME["calc_format"])
        self.assertNotIn("color_scale", text)
        self.assertIn("cannot be created safely", (PACKAGE / "calc.py").read_text())

    def test_extension_package_registers_its_components(self):
        build = load("agent_build", BRIDGE / "build.py")
        with tempfile.TemporaryDirectory() as directory:
            package = build.build(Path(directory))
            with ZipFile(package) as archive:
                names = set(archive.namelist())
                manifest = ET.fromstring(archive.read("META-INF/manifest.xml"))
            self.assertTrue((Path(directory) / "agent/schemas.py").exists())
        entries = {e.get("{http://openoffice.org/2001/manifest}full-path"):
                   e.get("{http://openoffice.org/2001/manifest}media-type") for e in manifest}
        self.assertEqual(entries["agent_bridge.py"], "application/vnd.sun.star.uno-component;type=Python")
        self.assertIn("AgentBridge.xcs", entries)
        for name in entries:
            self.assertIn(name, names)
        self.assertIn("pythonpath/norvi_agent/server.py", names)


class ServerTests(unittest.TestCase):
    def test_initialize_lists_tools_and_instructions(self):
        server = Server()
        try:
            reply = server.request("initialize", {"protocolVersion": "2025-06-18",
                                                  "clientInfo": {"name": "claude-code"}})["result"]
            self.assertEqual(reply["protocolVersion"], "2025-06-18")
            self.assertIn("office_status", reply["instructions"])
            tools = server.request("tools/list")["result"]["tools"]
            self.assertEqual([t["name"] for t in tools], schemas.TOOL_NAMES)
            self.assertTrue(all("annotations" in t and "title" in t for t in tools))
        finally:
            server.close()

    def test_older_clients_get_plain_tool_definitions(self):
        server = Server()
        try:
            server.request("initialize", {"protocolVersion": "2024-11-05"})
            tools = server.request("tools/list")["result"]["tools"]
            self.assertTrue(all(set(t) == {"name", "description", "inputSchema"} for t in tools))
        finally:
            server.close()

    def test_compact_profile_keeps_everything_reachable_through_batch(self):
        server = Server("--profile", "compact")
        try:
            server.request("initialize", {"protocolVersion": "2025-06-18"})
            names = [t["name"] for t in server.request("tools/list")["result"]["tools"]]
            self.assertEqual(names, schemas.COMPACT)
        finally:
            server.close()

    def test_closed_office_is_reported_and_help_still_works(self):
        server = Server()
        try:
            server.request("initialize", {"protocolVersion": "2025-06-18"})
            reply = server.request("tools/call", {"name": "doc_read", "arguments": {}})["result"]
            self.assertTrue(reply["isError"])
            self.assertIn("Office is not running", reply["content"][0]["text"])
            reply = server.request("tools/call", {"name": "office_help", "arguments": {"topic": "targets"}})["result"]
            self.assertFalse(reply.get("isError"))
            self.assertIn("p:12", reply["content"][0]["text"])
            unknown = server.request("tools/call", {"name": "format_disk", "arguments": {}})
            self.assertEqual(unknown["error"]["code"], -32602)
        finally:
            server.close()

    def test_notifications_get_no_reply(self):
        server = Server()
        try:
            server.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            reply = server.request("ping")
            self.assertEqual(reply["id"], 1)
        finally:
            server.close()


class RuntimeFolderTests(unittest.TestCase):
    def test_render_and_temp_folders_keep_the_bridge_folder_private(self):
        # The bridge refuses to start in a norvi-office folder others can read, so helpers that run
        # first must not create it with the default umask.
        try:
            sys.path.insert(0, str(PACKAGE.parent))
            import norvi_agent.tools as tools
        except Exception as error:  # python3-uno is missing
            self.skipTest(f"UNO bindings unavailable: {error}")
        finally:
            sys.path.remove(str(PACKAGE.parent))
        with tempfile.TemporaryDirectory() as directory:
            saved = os.environ.get("XDG_RUNTIME_DIR")
            os.environ["XDG_RUNTIME_DIR"] = directory
            try:
                folder = tools.runtime_dir("renders")
                for path in (Path(directory) / "norvi-office", folder):
                    self.assertEqual(path.stat().st_mode & 0o077, 0, path)
            finally:
                if saved is None:
                    del os.environ["XDG_RUNTIME_DIR"]
                else:
                    os.environ["XDG_RUNTIME_DIR"] = saved


def bridge_package():
    """The in-Office package, importable where python3-uno is installed."""
    sys.path.insert(0, str(PACKAGE.parent))
    try:
        import norvi_agent.docs as docs
        import norvi_agent.util as util
        return docs, util
    finally:
        sys.path.remove(str(PACKAGE.parent))


class AccessTests(unittest.TestCase):
    def setUp(self):
        try:
            self.docs, self.util = bridge_package()
        except Exception as error:  # python3-uno is missing
            self.skipTest(f"UNO bindings unavailable: {error}")

    def test_a_choice_for_one_document_wins_over_allow_all(self):
        access = self.docs.Access("ask")
        access.decide("d1", "read")
        access.decide("d2", "all")
        self.assertEqual((access.level("d1"), access.level("d2"), access.level("d3")), ("read", "edit", "edit"))
        access.decide("d3", "revoke")
        self.assertIsNone(access.level("d3"), "Stop asks again even when all documents are allowed")
        access.decide("d4", "deny")
        self.assertEqual(access.level("d4"), "denied")
        access.mode = "off"
        self.assertEqual(access.level("d2"), "off")

    def test_allow_mode_does_not_override_stop_or_read_only(self):
        access = self.docs.Access("allow")
        access.decide("d1", "revoke")
        access.decide("d2", "read")
        self.assertEqual((access.level("d1"), access.level("d2"), access.level("d3")), (None, "read", "edit"))

    def test_script_and_command_urls_are_recognised(self):
        for url in ("macro:///Tools.Misc.Run", "vnd.sun.star.script:a.b?language=Basic", "dev.norvi.agent:scripts",
                    " .uno:Open", "slot:5500", "service:org.x"):
            self.assertTrue(self.util.script_url(url), url)
        for value in ("https://example.org", "Heading 1", "file:///tmp/a.odt", 3):
            self.assertFalse(self.util.script_url(value), value)
        self.assertTrue(self.util.script_url({"Args": ["x", {"URL": "macro:x"}]}))

    def test_script_urls_are_found_inside_text_but_prose_passes(self):
        for sample in ('<a href="vnd.sun.star.script:Standard.Module1.Main?language=Basic">Go</a>',
                       "[go](macro:///Tools.Misc.Run)", '=HYPERLINK("dev.norvi.agent:scripts")', "Use .uno:Bold",
                       "slot:5500", "service:com.sun.star.comp.Foo"):
            self.assertTrue(self.util.carries_script_url(sample), sample)
        for sample in ("Macro: record it first", "Customer service: call us", "time slot: 5 pm", "see file.uno:x",
                       "https://example.org/a?b=c", "The deadline is 09:30"):
            self.assertFalse(self.util.carries_script_url(sample), sample)
        self.assertTrue(self.util.carries_script_url({"ops": [{"args": {"content": "<a href='macro:x.y'>"}}]}))

    def test_encoded_links_and_html_event_code_are_found(self):
        for sample in ('<a href="&#118;nd.sun.star.script:a.b?language=Basic">x</a>', r"[x](vnd\.sun\.star\.script:a.b)",
                       '<a href="vnd.sun.star.scr&#x69;pt:a">x</a>', "vnd.sun.star.scr\tipt:a.b",
                       "%76nd.sun.star.script:a", "[x](dev.norvi.agent&#58;scripts)", "javascript:alert(1)"):
            self.assertTrue(self.util.carries_script_url(sample), sample)
        for sample in ("AT&amp;T", "50% off", "onboarding=done", "Slot: 5 pm", "Service: call us. We are available."):
            self.assertFalse(self.util.carries_script_url(sample), sample)
        for sample in ('<a href="https://x" onclick="run()">x</a>', "<script>alert(1)</script>",
                       '<a sdonclick="Standard.Module1.Main">x</a>', '<body sdlibrary="Standard">'):
            self.assertTrue(self.util.carries_html_code(sample), sample)
        for sample in ("<p>Hello</p>", '<a href="https://example.org">site</a>', '<td sdval="3" sdnum="1033">3</td>',
                       "<p>Set onboarding=done after orientation.</p>", '&lt;a onclick="x"&gt;'):
            self.assertFalse(self.util.carries_html_code(sample), sample)
        self.assertFalse(self.util.carries_html_code("Set onboarding=done after orientation."))
        # Markdown is read whole: an example that shows such a tag is refused, never parsed apart. Backticks
        # inside attribute values once hid an event attribute from a code-span filter.
        for sample in ("<a href=h onclick=x", "< script>x</script>", '<a/onclick="x">y</a>', "<svg/onload=x>"):
            self.assertTrue(self.util.carries_html_code(sample), sample)
        for sample in ("<p>Use 3 < 4 and 5 > 2.</p>", '<p data-onboarding="1">x</p>',
                       '<p title="Set onboarding=done after orientation.">Welcome</p>',
                       "<p>When x < y, set onboarding=done.</p>",
                       '<p title="If x < y then continue onboarding tomorrow">Welcome</p>',
                       "# Comparison\n\nUse x < y"):
            self.assertFalse(self.util.carries_html_code(sample), sample)
        self.assertTrue(self.util.carries_html_code("<p title=x <a onclick=y>"))
        # LibreOffice's importer rewinds an unterminated tag and parses what it held, so content that ends inside
        # a tag or a quoted value is refused rather than followed.
        for sample in ('<p title="<a href=https://example.org sdonclick=Standard.Module1.Main>Go</a>',
                       '<p title="<a sdonclick=S.M.Main>Go</a>"'):
            self.assertTrue(self.util.carries_html_code(sample), sample)

    def test_html_checks_take_linear_time(self):
        # The checks run on Office's main thread; repeated tag starts once made them quadratic (9 s for 24 KB).
        import time
        for text in ('<p title="' + "<a " * 100000 + '">Welcome</p>', "<a " * 100000, '<a title="' * 50000):
            started = time.monotonic()
            self.util.carries_html_code(text)
            self.assertLess(time.monotonic() - started, 1.0)
        for sample in ('Text <a onclick="x">y</a>', 'Use `<a onclick="x">` in HTML.', "    <script>alert(1)</script>",
                       '<p title="`"><a href="https://example.org" sdonclick="Standard.Module1.Main">Go</a>'
                       '<span title="`"></span></p>'):
            self.assertTrue(self.util.carries_html_code(sample), sample)

    def test_a_shared_or_linked_runtime_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            shared = Path(directory) / "shared"
            shared.mkdir(mode=0o755)
            shared.chmod(0o755)
            with self.assertRaises(self.util.ToolError):
                self.util.private_dir(shared)
            target = Path(directory) / "elsewhere"
            target.mkdir(mode=0o700)
            link = Path(directory) / "link"
            link.symlink_to(target)
            with self.assertRaises(self.util.ToolError):
                self.util.private_dir(link)
            self.assertEqual(self.util.private_dir(Path(directory) / "fresh").stat().st_mode & 0o777, 0o700)


class ResendTests(unittest.TestCase):
    """The MCP server never sends a request twice once Office may have run it."""

    def setUp(self):
        self.module = load("agent_mcp_resend", SERVER)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "agent.sock"
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(self.path))
        self.listener.listen(4)
        self.listener.settimeout(5)
        self.addCleanup(self.listener.close)
        saved = os.environ.get("NORVI_OFFICE_AGENT_SOCKET")
        os.environ["NORVI_OFFICE_AGENT_SOCKET"] = str(self.path)
        self.addCleanup(lambda: os.environ.pop("NORVI_OFFICE_AGENT_SOCKET") if saved is None
                        else os.environ.__setitem__("NORVI_OFFICE_AGENT_SOCKET", saved))
        self.received = []

    def read(self, connection):
        with connection.makefile("rb") as stream:
            self.received.append(json.loads(stream.readline())["tool"])

    def test_a_lost_reply_is_reported_not_resent(self):
        def office():
            connection, _ = self.listener.accept()
            self.read(connection)
            connection.close()  # Office ran it, then the reply was lost.
            try:
                again, _ = self.listener.accept()
                self.read(again)
                again.close()
            except (socket.timeout, OSError, ValueError):
                pass

        self.listener.settimeout(1)
        worker = threading.Thread(target=office)
        worker.start()
        client = self.module.Office("test")
        with self.assertRaises(self.module.OfficeUnavailable) as caught:
            client.call("writer_edit", {"action": "insert"}, timeout=5)
        worker.join(10)
        self.assertEqual(self.received, ["writer_edit"])
        self.assertIn("may or may not have run", str(caught.exception))

    def test_a_connection_from_before_an_office_restart_is_replaced(self):
        closed = threading.Event()

        def office():
            connection, _ = self.listener.accept()
            stream = connection.makefile("rb")
            self.received.append(json.loads(stream.readline())["tool"])
            connection.sendall(b'{"id": 1, "ok": true, "result": {"text": "one"}}\n')
            stream.close()
            connection.close()  # Office quits; the client still holds this connection.
            closed.set()
            again, _ = self.listener.accept()
            self.read(again)
            again.sendall(b'{"id": 2, "ok": true, "result": {"text": "two"}}\n')
            again.close()

        worker = threading.Thread(target=office)
        worker.start()
        client = self.module.Office("test")
        self.assertEqual(client.call("office_status", {}, timeout=5)["result"]["text"], "one")
        closed.wait(5)
        self.assertEqual(client.call("office_status", {}, timeout=5)["result"]["text"], "two")
        worker.join(10)
        self.assertEqual(self.received, ["office_status", "office_status"])


FAKE_OFFICE = """
import json, os, socket, sys
log = os.environ["FAKE_OFFICE_LOG"]
with open(log, "a") as out:
    out.write(json.dumps({"launched": sys.argv[1:]}) + "\\n")
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(os.environ["NORVI_OFFICE_AGENT_SOCKET"])
server.listen(4)
server.settimeout(10)
while True:
    try:
        connection, _ = server.accept()
    except socket.timeout:
        break
    with connection, connection.makefile("rb") as stream:
        for line in stream:
            request = json.loads(line)
            with open(log, "a") as out:
                out.write(json.dumps({"tool": request["tool"], "args": request["args"]}) + "\\n")
            connection.sendall(json.dumps({"id": request["id"], "ok": True, "result": {"text": "opened"}}).encode()
                               + b"\\n")
            if request["tool"] == "office_open":
                raise SystemExit
"""


class ColdStartTests(unittest.TestCase):
    """office_open with Office closed starts it empty, then sends the agent's own request."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        folder = Path(self.directory.name)
        self.socket = folder / "agent.sock"
        self.log = folder / "office.log"
        fake = folder / "fake_office.py"
        fake.write_text(FAKE_OFFICE)
        self.env = {"NORVI_OFFICE_AGENT_SOCKET": str(self.socket), "FAKE_OFFICE_LOG": str(self.log),
                    "NORVI_OFFICE_LAUNCH": f"{sys.executable} {fake} {{app}}"}

    def entries(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_the_request_keeps_its_options_after_starting_office(self):
        server = Server(env=self.env)
        try:
            server.request("initialize", {"protocolVersion": "2025-06-18"})
            reply = server.request("tools/call", {"name": "office_open", "arguments": {
                "path": "/srv/report.odt", "read_only": True}})["result"]
        finally:
            server.close()
        self.assertFalse(reply.get("isError"), reply)
        entries = self.entries()
        self.assertEqual(entries[0], {"launched": ["startcenter"]}, "Office starts with no document")
        self.assertIn({"tool": "office_open", "args": {"path": "/srv/report.odt", "read_only": True}}, entries)

    def test_a_lost_reply_never_starts_office_again(self):
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(self.socket))
        listener.listen(2)
        listener.settimeout(5)
        self.addCleanup(listener.close)
        received = []

        def office():
            connection, _ = listener.accept()
            with connection, connection.makefile("rb") as stream:
                received.append(json.loads(stream.readline())["tool"])  # ran it; the reply is lost

        worker = threading.Thread(target=office)
        worker.start()
        server = Server(env=self.env)
        try:
            server.request("initialize", {"protocolVersion": "2025-06-18"})
            reply = server.request("tools/call", {"name": "office_open", "arguments": {"new": "writer"}})["result"]
        finally:
            server.close()
        worker.join(10)
        self.assertTrue(reply["isError"])
        self.assertIn("may or may not have run", reply["content"][0]["text"])
        self.assertEqual(received, ["office_open"])
        self.assertEqual(self.entries(), [], "Office was not launched again")


class NameTests(unittest.TestCase):
    def test_the_access_bar_names_the_agent_and_helios(self):
        module = load("agent_mcp", SERVER)
        os.environ.pop("HELIOS_CHILD_GROUP", None)
        self.assertEqual(module.display_name("claude-code"), "Claude Code")
        self.assertEqual(module.display_name("codex-mcp-client"), "Codex")
        self.assertEqual(module.display_name(None), "An agent")
        os.environ["HELIOS_CHILD_GROUP"] = "1"
        try:
            self.assertEqual(module.display_name("claude-code"), "Helios (Claude Code)")
        finally:
            del os.environ["HELIOS_CHILD_GROUP"]

    def test_config_snippets_point_at_this_server(self):
        module = load("agent_mcp_config", SERVER)
        self.assertIn(str(SERVER.resolve()), module.snippet("claude"))
        self.assertIn('"type": "local"', module.snippet("opencode"))
        self.assertIn("[mcp_servers.norvi-office]", module.snippet("codex"))


class InstallTests(unittest.TestCase):
    """norvi-office-mcp install: what it adds for each agent, what it keeps, and what its preview shows."""

    def setUp(self):
        self.module = load("agent_mcp_install", SERVER)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        environment = {name: value for name, value in os.environ.items()
                       if not name.startswith("HELIOS_") and name != "XDG_CONFIG_HOME"}
        patcher = patch.dict(os.environ, dict(environment, HOME=str(self.home)), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.programs = {}  # what is on PATH, for this test only
        which = patch.object(self.module.shutil, "which", side_effect=lambda name: self.programs.get(name))
        which.start()
        self.addCleanup(which.stop)

    def write(self, relative, data, mode=0o600):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        path.chmod(mode)
        return path

    def read(self, relative):
        return json.loads((self.home / relative).read_text())

    def claude_code(self, others=None, **extra):
        definition = {"type": "stdio", "command": sys.executable, "args": [str(SERVER.resolve())], **extra}
        return self.write(".claude.json", {"mcpServers": {"norvi-office": definition, **(others or {})},
                                           "projects": {}})

    def test_the_preview_shows_only_the_entry_it_adds(self):
        secret = "value-of-another-servers-key"
        path = self.write(".config/opencode/opencode.json", {"mcp": {"other": {
            "type": "local", "command": ["/bin/other"], "environment": {"OTHER_KEY": secret}}}})
        before = path.read_bytes()
        preview = self.module.install("opencode", apply=False)
        self.assertIn("norvi-office", preview)
        self.assertNotIn(secret, preview)
        self.assertNotIn("other", preview)
        self.assertEqual(path.read_bytes(), before)

    def test_apply_keeps_the_rest_its_permissions_and_a_private_backup(self):
        path = self.write(".gemini/config/mcp_config.json",
                          {"mcpServers": {"other": {"command": "/bin/other", "env": {"OTHER_KEY": "v"}}}, "kept": 1},
                          mode=0o640)
        self.assertIn("Registered", self.module.install("antigravity", apply=True))
        data = self.read(".gemini/config/mcp_config.json")
        self.assertEqual((data["kept"], data["mcpServers"]["other"]["env"]), (1, {"OTHER_KEY": "v"}))
        self.assertEqual(data["mcpServers"]["norvi-office"], {"command": sys.executable,
                                                              "args": [str(SERVER.resolve())]})
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        backup = path.with_name(path.name + ".bak-norvi-office")
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.assertNotIn("norvi-office", json.loads(backup.read_text())["mcpServers"])
        self.assertEqual(sorted(item.name for item in path.parent.iterdir()), sorted([path.name, backup.name]))
        self.module.install("gemini", apply=True)
        created = self.home / ".gemini/settings.json"
        self.assertEqual(stat.S_IMODE(created.stat().st_mode), 0o600, "a new settings file is the owner's only")
        self.assertEqual(self.read(".gemini/settings.json")["mcpServers"]["norvi-office"]["timeout"], 240000)

    def test_the_backup_replaces_links_instead_of_writing_through_them(self):
        path = self.write(".config/opencode/opencode.json", {"mcp": {"other": {"command": ["/bin/other"]}}})
        original = path.read_bytes()
        backup = path.with_name(path.name + ".bak-norvi-office")
        elsewhere = self.write("elsewhere.txt", "someone else's file")
        backup.symlink_to(elsewhere)
        self.module.install("opencode", apply=True)
        self.assertEqual(elsewhere.read_text(), "someone else's file")
        self.assertFalse(backup.is_symlink())
        self.assertEqual(backup.read_bytes(), original)
        # A backup that is another name for the settings file itself keeps the original too.
        backup.unlink()
        os.link(path, backup)
        before = path.read_bytes()
        self.module.install("opencode", apply=True)
        self.assertEqual(backup.read_bytes(), before)
        self.assertIn("norvi-office", self.read(".config/opencode/opencode.json")["mcp"])

    def test_a_change_made_meanwhile_is_not_overwritten(self):
        path = self.write(".gemini/config/mcp_config.json", {"mcpServers": {}})
        data, before = self.module.load_settings(path)
        self.write(".gemini/config/mcp_config.json", {"mcpServers": {"added-meanwhile": {}}})
        with self.assertRaisesRegex(SystemExit, "changed while Norvi Office was being added"):
            self.module.write_settings(path, data, before)
        self.assertEqual(self.read(".gemini/config/mcp_config.json"), {"mcpServers": {"added-meanwhile": {}}})
        # Helios's selection too, whatever happens between reading it and writing it.
        self.claude_code()
        selection = self.write(".helios/estate-mcp.json", {"version": 2, "source": str(self.home / ".claude.json"),
                                                           "servers": {}})

        def helios_meanwhile(*_arguments):
            selection.write_text(json.dumps({"version": 2, "source": "/elsewhere.json", "servers": {}}))
        with patch.object(self.module, "helios_refusal", side_effect=helios_meanwhile):
            with self.assertRaisesRegex(SystemExit, "changed while Norvi Office was being added"):
                self.module.install("helios", apply=True)
        self.assertEqual(self.read(".helios/estate-mcp.json")["source"], "/elsewhere.json")

    def test_a_save_made_while_the_backup_is_written_is_kept(self):
        settings = self.write(".gemini/config/mcp_config.json", {"mcpServers": {}})
        replace = self.module.replace_file

        def save_during_the_backup(path, data, mode, unchanged=None):
            replace(path, data, mode, unchanged)
            if path.name.endswith(".bak-norvi-office"):
                settings.write_text(json.dumps({"mcpServers": {"saved-meanwhile": {}}}))
        with patch.object(self.module, "replace_file", side_effect=save_during_the_backup):
            with self.assertRaisesRegex(SystemExit, "changed while Norvi Office was being added"):
                self.module.install("antigravity", apply=True)
        self.assertEqual(self.read(".gemini/config/mcp_config.json"), {"mcpServers": {"saved-meanwhile": {}}})
        self.assertEqual([item.name for item in settings.parent.iterdir() if item.name.startswith(".")], [],
                         "no staged file is left behind")

    def test_unreadable_settings_are_left_alone(self):
        path = self.write(".config/opencode/opencode.json", "{ not json")
        with self.assertRaisesRegex(SystemExit, "left unchanged"):
            self.module.install("opencode", apply=True)
        self.assertEqual(path.read_text(), "{ not json")

    def test_helios_shares_what_claude_code_has_and_muse_gets_its_own_entry(self):
        self.claude_code({"other": {"command": "/bin/other", "env": {"OTHER_KEY": "v"}}},
                         env={"NORVI_OFFICE_MCP_PROFILE": "compact"})
        selection = self.write(".helios/estate-mcp.json", {
            "version": 2, "source": str(self.home / ".claude.json"), "servers": {"other": ["OTHER_KEY"]}})
        self.write(".config/muse/settings.json", {"mcpServers": {"other": {"command": "/bin/other"}}, "tui": {}})
        before = selection.read_bytes()
        self.assertIn("Would add norvi-office to the tools Helios shares", self.module.install("helios", apply=False))
        self.assertEqual(selection.read_bytes(), before)
        self.module.install("helios", apply=True)
        self.assertEqual(self.read(".helios/estate-mcp.json")["servers"],
                         {"other": ["OTHER_KEY"], "norvi-office": ["NORVI_OFFICE_MCP_PROFILE"]})
        muse = self.read(".config/muse/settings.json")
        self.assertEqual(muse["tui"], {})
        self.assertEqual({key: muse["mcpServers"]["norvi-office"][key] for key in ("type", "mode", "command")},
                         {"type": "stdio", "mode": "optional", "command": sys.executable})

    def test_an_installed_muse_gets_its_list_even_before_it_has_settings(self):
        self.claude_code()
        self.programs["muse"] = "/usr/bin/muse"
        self.module.install("helios", apply=True)
        muse = self.home / ".config/muse/settings.json"
        self.assertEqual(self.read(".config/muse/settings.json")["mcpServers"]["norvi-office"]["mode"], "optional")
        self.assertEqual(stat.S_IMODE(muse.stat().st_mode), 0o600)

    def test_muse_is_found_where_helios_finds_it(self):
        self.assertFalse(self.module.find_program(*self.module.MUSE))
        override = self.write("tools/muse-code", "#!/bin/sh\n", mode=0o755)
        with patch.dict(os.environ, {"HELIOS_MUSE_BINARY": str(override)}):
            self.assertTrue(self.module.find_program(*self.module.MUSE))
            self.claude_code()
            self.module.install("helios", apply=True)
            self.assertIn("norvi-office", self.read(".config/muse/settings.json")["mcpServers"])
            override.chmod(0o644)
            self.assertFalse(self.module.find_program(*self.module.MUSE), "Helios does not run a file it cannot execute")
        self.write(".local/bin/muse", "#!/bin/sh\n", mode=0o755)
        self.assertTrue(self.module.find_program(*self.module.MUSE))

    def test_helios_without_a_selection_starts_one_from_claude_code(self):
        self.programs["claude"] = "/usr/bin/claude"

        def claude(argv, check):
            self.assertEqual(argv[:6], ["/usr/bin/claude", "mcp", "add", "--scope", "user", "norvi-office"])
            self.claude_code(env={})
        self.assertIn("Would run: /usr/bin/claude mcp add --scope user norvi-office --",
                      self.module.install("helios", apply=False))
        with patch.object(self.module.subprocess, "run", side_effect=claude) as run:
            self.module.install("helios", apply=True)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(self.read(".helios/estate-mcp.json"), {
            "version": 2, "source": str(self.home / ".claude.json"), "servers": {"norvi-office": []}})
        self.assertEqual(stat.S_IMODE((self.home / ".helios/estate-mcp.json").stat().st_mode), 0o600)
        self.assertFalse((self.home / ".config/muse").exists(), "Muse is not set up here")

    def test_helios_without_claude_code_gets_the_entry_in_the_file_it_reads(self):
        """Kimi and OpenRouter sessions need no Claude Code; Helios still reads its settings file."""
        self.write(".claude.json", {"mcpServers": {"other": {"command": "/bin/other"}}, "kept": 1})
        with patch.object(self.module.subprocess, "run", side_effect=AssertionError("no Claude Code to run")):
            self.assertIn("Would add norvi-office to", self.module.install("helios", apply=False))
            self.module.install("helios", apply=True)
        claude = self.read(".claude.json")
        self.assertEqual((claude["kept"], sorted(claude["mcpServers"])), (1, ["norvi-office", "other"]))
        self.assertEqual(self.read(".helios/estate-mcp.json")["servers"], {"norvi-office": []})
        with self.assertRaisesRegex(SystemExit, "Claude Code was not found here"):
            self.module.install("claude", apply=True)

    def test_programs_are_found_where_helios_finds_them(self):
        self.assertIsNone(self.module.find_program(*self.module.CLAUDE))
        bundle = self.write(".vscode/extensions/anthropic.claude-code-2.1.0-linux-x64/resources/native-binary/claude",
                            "#!/bin/sh\n", mode=0o755)
        self.assertEqual(self.module.find_program(*self.module.CLAUDE), bundle, "the VS Code extension's Claude")
        self.write(".local/share/claude/versions/2.1.99", "#!/bin/sh\n", mode=0o755)
        newest = self.write(".local/share/claude/versions/2.1.100", "#!/bin/sh\n", mode=0o755)
        self.assertEqual(self.module.find_program(*self.module.CLAUDE), newest, "the newest standalone install")
        local = self.write(".local/bin/claude", "#!/bin/sh\n", mode=0o755)
        self.assertEqual(self.module.find_program(*self.module.CLAUDE), local)
        override = self.write("tools/claude-code", "#!/bin/sh\n", mode=0o644)
        with patch.dict(os.environ, {"HELIOS_CLAUDE_BINARY": str(override)}):
            self.assertEqual(self.module.find_program(*self.module.CLAUDE), local, "a stale override falls through")
            override.chmod(0o755)
            self.assertEqual(self.module.find_program(*self.module.CLAUDE), override)
        muse = self.write(".local/bin/muse", "#!/bin/sh\n", mode=0o755)
        with patch.dict(os.environ, {"HELIOS_MUSE_BINARY": str(self.home / "missing")}):
            self.assertIsNone(self.module.find_program(*self.module.MUSE), "Helios uses Muse's override alone")
        self.assertEqual(self.module.find_program(*self.module.MUSE), muse)

    def test_the_selection_size_is_checked_as_written_when_the_source_is_staged(self):
        """The staged check reads the selection with a stand-in source path, which can be shorter."""
        self.write(".claude.json", {"mcpServers": {}})
        selection = {"version": 2, "source": str(self.home / ".claude.json"), "servers": {}}
        while len(self.module.settings_bytes(selection)) < 16 * 1024 - 20:
            selection["servers"][f"s{len(selection['servers']):04d}"] = []
        self.write(".claude.json", {"mcpServers": {name: {"command": "/bin/true"} for name in selection["servers"]}})
        path = self.home / ".helios/estate-mcp.json"
        path.parent.mkdir()
        path.write_bytes(self.module.settings_bytes(selection))
        before = (path.read_bytes(), (self.home / ".claude.json").read_bytes())
        with self.assertRaisesRegex(SystemExit, "larger than Helios reads.*left unchanged"):
            self.module.install("helios", apply=True)
        self.assertEqual((path.read_bytes(), (self.home / ".claude.json").read_bytes()), before)

    # Definitions Helios's loader refuses, each of which would cost its agents every shared tool.
    REFUSED = ({"command": sys.executable, "timeout": 5}, {"command": "python3", "args": []},
               {"type": "http", "command": sys.executable}, {"command": sys.executable, "args": "--compact"},
               {"command": sys.executable, "args": ["x"] * 33}, {"command": sys.executable, "args": ["\0"]},
               {"command": sys.executable + "\0"}, {"command": sys.executable, "env": None},
               {"command": sys.executable, "env": {"lower": "x"}}, {"command": sys.executable, "env": {"KEY": 1}},
               {"command": sys.executable, "env": {"KEY": "a\0b"}}, [sys.executable])

    def test_helios_refuses_what_it_could_not_load(self):
        """Nothing is written for a definition Helios would refuse, by its rules or by its own loader."""
        source = self.write("tools.json", {"mcpServers": {}})
        selection = self.write(".helios/estate-mcp.json", {"version": 2, "source": str(source), "servers": {}})
        with self.assertRaisesRegex(SystemExit, "Add norvi-office to .*tools.json first"):
            self.module.install("helios", apply=True)
        for definition in self.REFUSED:
            self.write("tools.json", {"mcpServers": {"norvi-office": definition}})
            with self.subTest(definition=definition), patch.object(self.module, "helios_refusal", return_value=None):
                with self.assertRaisesRegex(SystemExit, "Helios cannot share"):
                    self.module.install("helios", apply=True)
        self.assertEqual(self.read(".helios/estate-mcp.json")["servers"], {})
        selection.write_text(json.dumps({"version": 1, "servers": []}))
        with self.assertRaisesRegex(SystemExit, "form this version does not know"):
            self.module.install("helios", apply=True)

    def test_helios_rules_match_its_loader(self):
        try:
            from helios.backend.estate_config import EstateConfigError, load_selected
        except ImportError:
            self.skipTest("Helios is not installed here")
        source = self.write("tools.json", {"mcpServers": {}})
        trial = self.write("trial.json", {"version": 2, "source": str(source), "servers": {"norvi-office": []}})
        for definition in self.REFUSED:
            self.write("tools.json", {"mcpServers": {"norvi-office": definition}})
            with self.subTest(definition=definition):
                self.assertTrue(self.module.helios_problem(definition))
                with self.assertRaises(EstateConfigError):
                    load_selected(trial)
        # And the loader is asked too: a selection it refuses for any reason is left as it was.
        self.claude_code()
        selection = self.write(".helios/estate-mcp.json", {"version": 2, "source": str(self.home / ".claude.json"),
                                                           "servers": {"other": []}})
        before = selection.read_bytes()
        with self.assertRaisesRegex(SystemExit, "Helios would not load its tools"):
            self.module.install("helios", apply=True)
        self.assertEqual(selection.read_bytes(), before)

    def test_the_check_reads_the_selection_as_it_will_be_written(self):
        """Helios reads at most 16 KiB of its selection: one just under that, as written, is refused once
        norvi-office is added, though the same selection without indentation would fit."""
        try:
            from helios.backend.estate_config import load_selected
        except ImportError:
            self.skipTest("Helios is not installed here")
        claude = self.claude_code()
        selection = {"version": 2, "source": str(claude), "servers": {}}
        while len(self.module.settings_bytes(selection)) < 16 * 1024 - 20:
            selection["servers"][f"s{len(selection['servers']):04d}"] = []
        definitions = {name: {"command": "/bin/true"} for name in selection["servers"]}
        self.claude_code(definitions)
        path = self.home / ".helios/estate-mcp.json"
        path.parent.mkdir()
        path.write_bytes(self.module.settings_bytes(selection))
        self.assertEqual(len(load_selected(path)), len(definitions), "Helios loads it now")
        self.assertLess(len(json.dumps(dict(selection, servers={**selection["servers"], "norvi-office": []}))),
                        16 * 1024, "it would fit without indentation")
        before = path.read_bytes()
        with self.assertRaisesRegex(SystemExit, "Helios would not load its tools.*left unchanged"):
            self.module.install("helios", apply=True)
        self.assertEqual(path.read_bytes(), before)

    def test_claude_code_is_not_changed_for_a_selection_helios_would_refuse(self):
        """Registering with Claude Code first is checked as staged: here the entry would take Claude Code's
        settings past the size Helios reads, and Helios would then load none of its tools."""
        try:
            from helios.backend.estate_config import load_selected
        except ImportError:
            self.skipTest("Helios is not installed here")
        claude = self.home / ".claude.json"
        data = {"mcpServers": {"other": {"command": "/bin/other"}}, "padding": ""}
        data["padding"] = "x" * (4 * 1024 * 1024 - 40 - len(json.dumps(data, indent=2)))
        claude.write_text(json.dumps(data, indent=2))
        selection = self.write(".helios/estate-mcp.json", {"version": 2, "source": str(claude),
                                                           "servers": {"other": []}})
        self.assertEqual([server.name for server in load_selected(selection)], ["other"], "Helios loads it now")
        before = claude.read_bytes(), selection.read_bytes()
        with patch.object(self.module.subprocess, "run", side_effect=AssertionError("Claude Code was changed")):
            with self.assertRaisesRegex(SystemExit, "Helios would not load its tools.*left unchanged"):
                self.module.install("helios", apply=True)
        self.assertEqual((claude.read_bytes(), selection.read_bytes()), before)

    def test_helios_loads_what_install_writes(self):
        try:
            from helios.backend.estate_config import load_selected
        except ImportError:
            self.skipTest("Helios is not installed here")
        self.claude_code()
        self.write(".helios/estate-mcp.json", {"version": 2, "source": str(self.home / ".claude.json"),
                                               "servers": {}})
        self.module.install("helios", apply=True)
        loaded = load_selected(self.home / ".helios/estate-mcp.json")
        self.assertEqual([(server.name, server.command, server.args) for server in loaded],
                         [("norvi-office", sys.executable, (str(SERVER.resolve()),))])


if __name__ == "__main__":
    unittest.main()
