"""Office Settings: what it shows, how it reaches Office, and the launch paths around it."""
import ast
import importlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "norvi-office/experiments/settings"
KINDS = {"switch", "choice", "number", "text", "folder", "action", "motion", "ready", "tidy", "agent_mode", "agent_scripts",
         "agent_documents", "agent_clients"}


def load(name, path, extra_path=None):
    with patch.object(sys, "path", [str(extra_path or path.parent), *sys.path]):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


spec = load("settings_spec", SETTINGS / "spec.py")
agents = load("settings_agents", SETTINGS / "agents.py")


class SpecTests(unittest.TestCase):
    def test_every_setting_is_complete_and_unique(self):
        keys = [setting.key for _category, _group, setting in spec.settings()]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertGreater(len(keys), 150)
        for category, group, setting in spec.settings():
            with self.subTest(setting.key):
                self.assertIn(setting.kind, KINDS)
                self.assertTrue(category.icon.endswith("-symbolic"))
                if setting.kind in ("switch", "choice", "number", "text", "folder"):
                    self.assertTrue(setting.node.startswith("/org.openoffice.") and setting.prop)
                    self.assertTrue(setting.label)
                if setting.kind == "action":
                    self.assertTrue(setting.command.startswith((".uno:", "dev.norvi.agent:")))
                if setting.kind == "choice":
                    values = [option[0] for option in setting.options]
                    self.assertEqual(len(values), len(set(values)))
                    self.assertTrue(all(len(option) in (2, 3) for option in setting.options))
                    if setting.unset_value is not None:
                        self.assertIn(setting.unset_value, values)
                if setting.kind == "number":
                    self.assertLess(setting.lo, setting.hi)
                if setting.requires:
                    required = next(s for _c, _g, s in spec.settings() if s.key == setting.requires.lstrip("!"))
                    self.assertEqual(required.kind, "switch")

    def test_values_follow_libreoffice_numbering(self):
        options = {setting.key: dict(option[:2] for option in setting.options)
                   for _c, _g, setting in spec.settings() if setting.kind == "choice"}
        # SymbolSet: 0 small, 1 large, 2 automatic, 3 extra large (Common.xcs).
        self.assertEqual(options["toolbar_icons"], {2: "Automatic", 0: "Small", 1: "Large", 3: "Extra large"})
        # Writer reads one numbering for tracked changes; 3 strikes deletions through (modcfg.cxx).
        self.assertEqual(options["change_delete"][3], "Struck through")
        self.assertEqual(options["change_insert"][3], "Underlined")
        self.assertEqual(options["change_insert"][9], "Background colour")
        self.assertEqual(options["pdf_version"][0], "Default (PDF 1.7)")
        self.assertEqual(options["macro_security"], {3: "Very high", 2: "High", 1: "Medium", 0: "Low"})

    def test_new_document_formats_say_they_wait_for_a_restart(self):
        formats = [setting for _category, _group, setting in spec.settings() if setting.node.startswith(spec.FACTORIES)]
        self.assertEqual([setting.key for setting in formats], ["writer_format", "calc_format", "impress_format"])
        self.assertTrue(all(setting.restart for setting in formats))

    def test_settings_each_document_keeps_are_left_to_the_document(self):
        """LibreOffice keeps these in each document, and Norvi's default templates set them too (defaults/
        writer.ott, calc.ots), so a switch for all of Office could not keep its promise: they are not offered."""
        keys = {setting.key for _c, _g, setting in spec.settings()}
        # use_user_data: saving checks each document's ApplyUserData, which the default templates switch on.
        # calc_keys: the Options dialog also rewrites Calc's shortcut map (ScDocShell::ResetKeyBindings).
        for key in ("use_user_data", "calc_keys", "writer_tab", "document_language", "case_sensitive", "precision_shown",
                    "whole_cells",
                    "find_labels", "iterations", "iteration_steps", "sheet_count", "show_zero", "show_comment_marks",
                    "show_headers", "show_sheet_tabs", "show_outline"):
            self.assertNotIn(key, keys)
        calc = next(category for category in spec.CATEGORIES if category.key == "calc")
        self.assertIn("Each spreadsheet keeps its own", calc.description)
        scopes = {setting.key: setting.scope for _c, _g, setting in spec.settings()}
        self.assertEqual(scopes["formula_syntax"], "spreadsheets opened from now on")

    def test_search_ranks_labels_first_and_ignores_section_names_when_better_matches_exist(self):
        labels = [setting.label for _c, _g, setting in spec.search("pdf")]
        self.assertEqual(labels[0], "Warn when exporting such a file to PDF")
        self.assertIn("JPEG quality", labels)  # by its group, PDF export
        self.assertNotIn("Print in greyscale", labels)  # only its section, Printing & PDF
        self.assertEqual([s.key for _c, _g, s in spec.search("dark")], ["style"])  # by a choice
        self.assertEqual([s.key for _c, _g, s in spec.search("docx")], ["writer_format"])
        self.assertEqual(spec.search("no such setting"), [])
        self.assertEqual(spec.search("   "), [])
        everything_in = [s.key for c, _g, s in spec.search("draw") if c.key != "impress"]
        self.assertEqual(everything_in, [])


class AgentTests(unittest.TestCase):
    STATUS = "\n".join([
        "Norvi Office agent bridge 1.4 · LibreOffice 26.2 · access allow (all documents allowed this session)"
        " · scripts allowed",
        "* d1 writer · Quarterly report · /home/user/Report.odt · modified · 3 page(s) · access edit",
        "    selection: “Revenue”",
        "  d2 calc · Budget · Budget · access ask",
        "* = active document (the default for every tool)"])

    def test_status_reads_mode_scripts_and_documents(self):
        result = subprocess.CompletedProcess([], 0, self.STATUS + "\n", "")
        with patch.object(agents.subprocess, "run", return_value=result) as run:
            status = agents.status()
        self.assertEqual(run.call_args.args[0][-1], "status")
        self.assertEqual(status, {"mode": "allow", "all_documents_session": True, "scripts": True, "documents": [
            ("d1", "writer", "Quarterly report", "edit"), ("d2", "calc", "Budget", "ask")]})

    def test_status_is_none_when_the_bridge_does_not_answer(self):
        for outcome in (subprocess.CompletedProcess([], 1, "", "Office is not running"),
                        subprocess.TimeoutExpired("status", 10), FileNotFoundError("norvi-office-mcp")):
            with self.subTest(outcome=type(outcome).__name__), \
                    patch.object(agents.subprocess, "run", side_effect=[outcome] if isinstance(outcome, Exception)
                                 else None, return_value=outcome):
                self.assertIsNone(agents.status())

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def isolated(self, home, which=None):
        environ = {name: value for name, value in os.environ.items() if not name.startswith("HELIOS_")}
        environ["XDG_CONFIG_HOME"] = str(home / ".config")
        return patch.dict(os.environ, environ, clear=True), \
            patch.object(agents.shutil, "which", side_effect=lambda command: (which or {}).get(command))

    def test_registered_reads_each_programs_own_file(self):
        rows = [client for client, _n, _d in agents.CLIENTS]
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            environment, which = self.isolated(home)
            with environment, which:
                self.assertFalse(any(agents.registered(c, home) or agents.installed(c, home) for c in rows))
                self.write(home / ".claude.json", {"mcpServers": {"norvi-office": {}}})
                self.write(home / ".codex/config.toml", '[mcp_servers.norvi-office]\ncommand = "x"\n')
                self.write(home / ".gemini/settings.json", {"mcpServers": {"other": {}}})
                self.write(home / ".config/opencode/opencode.json", {"mcp": {"norvi-office": {}}})
                self.write(home / ".helios/estate-mcp.json", {"version": 2, "servers": {"other": []}})
                self.assertEqual({c: agents.registered(c, home) for c in rows}, {
                    "helios": False, "claude": True, "codex": True, "gemini": False, "opencode": True})
                self.write(home / ".claude.json", "not json")
                self.assertFalse(agents.registered("claude", home))

    def test_gemini_is_antigravity_or_the_gemini_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            environment, which = self.isolated(home)
            with environment, which:
                self.write(home / ".gemini/config/mcp_config.json", {"mcpServers": {"norvi-office": {}}})
                self.assertFalse(agents.installed("gemini", home))
                self.assertTrue(agents.registered("gemini", home), "listed, though nothing is installed")
                agy = self.write(home / ".gemini/antigravity/bin/agy", "")  # where its installer puts agy
                self.assertFalse(agents.installed("gemini", home), "not executable")
                agy.chmod(0o755)
                self.assertEqual(agents.programs("gemini", home), ["antigravity"])
                self.assertTrue(agents.registered("gemini", home))
                agy.unlink()
                self.write(home / ".local/bin/agy", "").chmod(0o755)
                self.assertEqual(agents.programs("gemini", home), ["antigravity"])
                elsewhere = self.write(home / "tools/agy", "")
                elsewhere.chmod(0o755)
                with patch.dict(os.environ, {"HELIOS_GOOGLE_BINARY": str(home / "tools/missing")}):
                    self.assertEqual(agents.programs("gemini", home), [], "Helios uses its override alone")
                with patch.dict(os.environ, {"HELIOS_GOOGLE_BINARY": str(elsewhere)}):
                    self.assertEqual(agents.programs("gemini", home), ["antigravity"])
            environment, which = self.isolated(home, {"claude": "/usr/bin/claude"})
            with environment, which, patch.dict(os.environ, {"HELIOS_CLAUDE_BINARY": str(home / "tools/missing")}):
                self.assertEqual(agents.programs("claude", home), ["claude"], "a stale Claude override falls through")
            environment, which = self.isolated(home)
            with environment, which:
                self.assertEqual(agents.programs("claude", home), [])
                self.write(home / ".local/share/JetBrains/IU2026.3/claude-code/x-linux-x64/resources/native-binary/"
                           "claude", "").chmod(0o755)
                self.assertEqual(agents.programs("claude", home), ["claude"], "the JetBrains plugin's Claude")
            environment, which = self.isolated(home, {"agy": "/usr/bin/agy", "gemini": "/usr/bin/gemini"})
            with environment, which:
                self.assertEqual(agents.programs("gemini", home), ["antigravity", "gemini"])
                self.assertFalse(agents.registered("gemini", home), "the Gemini CLI does not list it yet")

    def test_helios_counts_its_selection_and_muse(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            environment, which = self.isolated(home, {"helios": "/usr/bin/helios"})
            with environment, which:
                source = self.write(home / ".claude.json", {"mcpServers": {"other": {}}})
                self.write(home / ".helios/estate-mcp.json", {"version": 2, "source": str(source),
                                                              "servers": {"norvi-office": []}})
                self.assertFalse(agents.registered("helios", home), "selected, but Helios cannot load it")
                self.write(source, {"mcpServers": {"norvi-office": {"command": sys.executable}}})
                self.assertTrue(agents.installed("helios", home) and agents.registered("helios", home))
                with patch.object(agents.shutil, "which", side_effect={"helios": "/usr/bin/helios",
                                                                       "muse": "/usr/bin/muse"}.get):
                    self.assertFalse(agents.registered("helios", home), "Muse is here, with no settings yet")
                muse = self.write(home / "tools/muse-code", "#!/bin/sh\n")
                muse.chmod(0o755)
                with patch.dict(os.environ, {"HELIOS_MUSE_BINARY": str(muse)}):
                    self.assertFalse(agents.registered("helios", home), "Muse where Helios is told to find it")
                self.assertTrue(agents.registered("helios", home))
                self.write(home / ".config/muse/settings.json", {"mcpServers": {"other": {}}})
                self.assertFalse(agents.registered("helios", home), "Muse keeps its own list")
                self.write(home / ".config/muse/settings.json", {"mcpServers": {"norvi-office": {}}})
                self.assertTrue(agents.registered("helios", home))
                os.environ["HELIOS_STATE_DIR"] = str(home / "elsewhere")
                self.assertFalse(agents.registered("helios", home), "Helios's state directory moved")

    def test_the_helios_row_follows_helios_own_loader(self):
        """Helios refuses its whole selection over one bad entry, and then shares nothing."""
        try:
            import helios.backend.estate_config  # noqa: F401
        except ImportError:
            self.skipTest("Helios is not installed here")
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            environment, which = self.isolated(home, {"helios": "/usr/bin/helios"})
            with environment, which:
                source = self.write(home / ".claude.json", {"mcpServers": {"norvi-office": {"command": "python3"}}})
                self.write(home / ".helios/estate-mcp.json", {"version": 2, "source": str(source),
                                                              "servers": {"norvi-office": []}})
                self.assertFalse(agents.registered("helios", home), "a command without a path")
                self.write(source, {"mcpServers": {"norvi-office": {"command": sys.executable,
                                                                    "env": {"NEW_KEY": "x"}}}})
                self.assertFalse(agents.registered("helios", home), "an environment name it was not given")
                self.write(source, {"mcpServers": {"norvi-office": {"command": sys.executable}}})
                self.assertTrue(agents.registered("helios", home))

    def test_opencode_is_found_where_its_installer_puts_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            environment, which = self.isolated(home)
            with environment, which:
                self.assertFalse(agents.installed("opencode", home))
                self.write(home / ".opencode/bin/opencode", "").chmod(0o755)
                self.assertTrue(agents.installed("opencode", home))

    def test_register_sets_up_each_program_that_lacks_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            environment, which = self.isolated(home, {"agy": "/usr/bin/agy", "gemini": "/usr/bin/gemini"})
            done = subprocess.CompletedProcess([], 0, "Registered in settings.json\n", "")
            with environment, which, patch.object(agents.subprocess, "run", return_value=done) as run:
                self.write(home / ".gemini/config/mcp_config.json", {"mcpServers": {"norvi-office": {}}})
                self.assertEqual(agents.register("gemini", home), "Registered in settings.json")
            self.assertEqual([call.args[0][-3:] for call in run.call_args_list], [["install", "gemini", "--apply"]])
            failed = subprocess.CompletedProcess([], 1, "", "Traceback ...\nSystemExit: settings.json is broken\n")
            with environment, which, patch.object(agents.subprocess, "run", return_value=failed):
                with self.assertRaisesRegex(RuntimeError, "settings.json is broken"):
                    agents.register("gemini", home)

    def test_the_switch_shows_what_office_shows(self):
        self.assertEqual(agents.switch_position({"mode": "ask", "all_documents_session": True}), "allow")
        self.assertEqual(agents.switch_position({"mode": "ask"}), "ask")
        self.assertEqual(agents.switch_position({"mode": "allow"}), "allow")
        self.assertEqual(agents.switch_position({"mode": "off", "all_documents_session": True}), "off")

    def test_commands_go_through_the_bridge_rules(self):
        self.assertEqual(agents.mode_command("allow"), "dev.norvi.agent:AgentModeAll")
        self.assertEqual(agents.grant_command("d2", "read"), "dev.norvi.agent:grant?doc=d2&level=read")
        # The ribbon's names run quietly; none of them carries the access bar's key.
        self.assertNotIn("key=", agents.grant_command("d2", "edit"))

    def test_the_bridge_client_comes_from_this_installation(self):
        command = agents.mcp()
        self.assertEqual(command[0], sys.executable)
        self.assertTrue(command[1].endswith("norvi_office_mcp.py") and Path(command[1]).is_file())


class BridgeContractTests(unittest.TestCase):
    """Office Settings steps aside exactly when the bridge asks in Office: run the bridge's own handler."""

    def setUp(self):
        package = ROOT / "norvi-office/experiments/agent-bridge/extension/pythonpath"
        with patch.object(sys, "path", [str(package), *sys.path]):
            self.runtime = importlib.import_module("norvi_agent.runtime")
        source = (ROOT / "norvi-office/experiments/agent-bridge/extension/agent_bridge.py").read_text()
        tree = ast.parse(source)
        self.ribbon = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                           and getattr(node.targets[0], "id", "") == "RIBBON")

    def asks(self, url, mode="ask", allow_all=False, scripts=False, level="ask"):
        """Whether the bridge asks before running a command Office Settings sends (ribbon names run quietly)."""
        asked, path, quiet = [], url.split(":", 1)[1], False
        if path in self.ribbon:
            url, quiet = "dev.norvi.agent:" + self.ribbon[path], True
        document = SimpleNamespace(id="d1", model=SimpleNamespace(getTitle=lambda: "Report"), opened_by_agent=False)
        access = SimpleNamespace(mode=mode, allow_all=allow_all, allow_scripts=scripts, level=lambda _id: level,
                                 decide=lambda *_arguments: None)
        bridge = SimpleNamespace(key="bar-key", access=access, save_config=lambda: None,
                                 docs=SimpleNamespace(all=lambda: [document], entry=lambda _model: document),
                                 consent=SimpleNamespace(decided=lambda *_arguments: None))
        with patch.object(self.runtime, "bridge", bridge), patch.object(self.runtime, "message", lambda *a, **k: None), \
                patch.object(self.runtime, "confirm", lambda *_arguments, **_options: asked.append(1) or False):
            self.runtime.command(None, None, url, quiet=quiet)
        return bool(asked)

    def test_the_switch_asks_exactly_when_the_bridge_does(self):
        for current in ("ask", "allow", "off"):
            for wanted in ("ask", "allow", "off"):
                if wanted == current:
                    continue
                with self.subTest(current=current, wanted=wanted):
                    self.assertEqual(self.asks(agents.mode_command(wanted), mode=current),
                                     agents.mode_asks(wanted, current))

    def test_document_access_asks_exactly_when_the_bridge_does(self):
        for current in ("edit", "read", "ask"):
            for level in ("edit", "read", "revoke"):
                if level == current:
                    continue
                with self.subTest(current=current, level=level):
                    self.assertEqual(self.asks(agents.grant_command("d1", level), level=current),
                                     agents.grant_asks(level))

    def test_scripts_ask_to_turn_on_but_not_off(self):
        self.assertTrue(self.asks("dev.norvi.agent:AgentScripts", scripts=False))
        self.assertFalse(self.asks("dev.norvi.agent:AgentScripts", scripts=True))


class GearTests(unittest.TestCase):
    def broker(self):
        header = ROOT / "norvi-office/experiments/native-header"
        return load("settings_broker_test", header / "actions.py", header)

    @unittest.skipUnless(importlib.util.find_spec("uno"), "LibreOffice's Python bridge required")
    def test_the_gear_starts_office_settings_without_the_header_secret(self):
        actions = self.broker()
        spawned = []

        def spawn(arguments, **options):
            spawned.append((arguments, options))
            return SimpleNamespace(pid=4242)
        with tempfile.TemporaryDirectory() as session, patch.object(actions, "typelibs", return_value=True), \
                patch.object(actions.GLib, "child_watch_add") as reap:
            environ = {"NORVI_OFFICE_SESSION_DIR": session, "NORVI_OFFICE_HEADER_TOKEN": "secret",
                       "GTK3_MODULES": "/x/libnorvi-office-header.so", "SAL_USE_VCLPLUGIN": "gtk3",
                       "GTK_THEME": "Yaru-purple-dark", "WAYLAND_DISPLAY": "wayland-0", "GDK_BACKEND": "wayland"}
            self.assertTrue(actions.open_settings("norvi_runtime_abc", environ, spawn))
            self.assertTrue(Path(session, "settings.log").exists())
        arguments, options = spawned[0]
        self.assertEqual(arguments[1:], [str(actions.SETTINGS), "--pipe", "norvi_runtime_abc"])
        self.assertTrue(options["start_new_session"])
        self.assertEqual(options["env"]["WAYLAND_DISPLAY"], "wayland-0")
        for private in ("NORVI_OFFICE_HEADER_TOKEN", "GTK3_MODULES", "GTK_THEME", "SAL_USE_VCLPLUGIN"):
            self.assertNotIn(private, options["env"])
        self.assertEqual(reap.call_args.args[1], 4242)

    @unittest.skipUnless(importlib.util.find_spec("uno"), "LibreOffice's Python bridge required")
    def test_without_gtk4_the_gear_opens_the_libreoffice_options(self):
        actions = self.broker()
        with patch.object(actions, "typelibs", return_value=False):
            self.assertFalse(actions.open_settings("pipe", {}, spawn=lambda *a, **k: self.fail("spawned")))
        with patch.object(actions, "typelibs", return_value=True):
            self.assertFalse(actions.open_settings("pipe", {}, spawn=lambda *a, **k: (_ for _ in ()).throw(
                OSError("no interpreter"))))
        replies = []
        instance = actions.Broker.__new__(actions.Broker)
        instance.pipe = "pipe"
        instance.main = SimpleNamespace(addCallback=lambda task, _data: task.notify(None))
        instance.frame = lambda *_arguments, **_options: SimpleNamespace(activate=lambda: None)
        instance.enabled = lambda _frame, _name: True
        instance.dispatcher = SimpleNamespace(executeDispatch=lambda *arguments: replies.append(arguments[1]))
        invocation = SimpleNamespace(return_value=replies.append, return_dbus_error=lambda *error: replies.append(error))
        with patch.object(actions, "open_settings", return_value=False):
            instance.call(None, ":1.7", None, None, "Activate",
                          SimpleNamespace(unpack=lambda: (1, 2, "window", "settings", "token")), invocation)
        self.assertEqual(replies[0], ".uno:OptionsTreeDialog")
        replies.clear()
        with patch.object(actions, "open_settings", return_value=True) as opened:
            instance.call(None, ":1.7", None, None, "Activate",
                          SimpleNamespace(unpack=lambda: (1, 2, "window", "settings", "token")), invocation)
        opened.assert_called_once_with("pipe")
        self.assertEqual(len(replies), 1)  # the reply only: nothing dispatched

    @unittest.skipUnless(importlib.util.find_spec("uno"), "LibreOffice's Python bridge required")
    def test_typelibs_are_found_on_the_typelib_path(self):
        actions = self.broker()
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "Adw-1.typelib").write_bytes(b"")
            self.assertTrue(actions.typelibs("Adw-1", environ={"GI_TYPELIB_PATH": folder}))
            self.assertFalse(actions.typelibs("Adw-1", "NoSuch-9", environ={"GI_TYPELIB_PATH": folder}))


class IdleOfficeTests(unittest.TestCase):
    def launcher(self):
        with patch.dict(sys.modules, {"uno_utils": SimpleNamespace(connect=None, prop=None, stop_office=None),
                                      "calc_ribbon": SimpleNamespace(prepare=None, preview_package=None,
                                                                     SHORTCUTS=None)}):
            return load("settings_launch_test", ROOT / "norvi-office/experiments/desktop/launch.py")

    def office(self, frames=0, documents=False, terminated=True):
        calls, inside = [], []

        class Enumeration:
            def hasMoreElements(self):
                calls.append(("components", bool(inside)))
                return documents

        def count():
            calls.append(("frames", bool(inside)))
            return frames

        def terminate():
            calls.append(("terminate", bool(inside)))
            return terminated

        desktop = SimpleNamespace(getFrames=lambda: SimpleNamespace(getCount=count),
                                  getComponents=lambda: SimpleNamespace(createEnumeration=Enumeration),
                                  terminate=terminate)
        context = SimpleNamespace(ServiceManager=SimpleNamespace(createInstanceWithContext=lambda *_: desktop))

        def on_main(_main, work, _wait):
            """Office's main thread: nothing else runs there until the work returns."""
            inside.append(True)
            try:
                return work()
            finally:
                inside.pop()
        return context, calls, on_main

    def test_an_idle_office_restarts_only_for_a_waiting_update(self):
        launch = self.launcher()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            profile = root / "profile-calc"
            (root / "running.json").write_text(json.dumps({"pipe": "p"}))
            (root / "profile-ready.json").write_text(json.dumps({"presentation_revision": "old"}))
            states = []
            with patch.object(launch, "presentation_revision", return_value="new"), \
                    patch.object(launch, "running", side_effect=lambda *_: states.pop(0) if states else False):
                # Nothing running: nothing to do.
                self.assertFalse(launch.retire_idle(root, profile, {}, wait=0))
                # Running with a window open: left alone.
                states[:] = [True]
                context, calls, on_main = self.office(frames=1)
                with patch.object(launch, "connect", return_value=context):
                    self.assertFalse(launch.retire_idle(root, profile, {}, wait=0, run=on_main))
                self.assertNotIn("terminate", [name for name, _inside in calls])
                # Running with nothing open: closed, so this launch starts the update. The check and the
                # close run in one piece of main-thread work, so nothing can open in between.
                states[:] = [True, True, False]
                context, calls, on_main = self.office()
                with patch.object(launch, "connect", return_value=context):
                    self.assertTrue(launch.retire_idle(root, profile, {}, wait=5, run=on_main))
                self.assertEqual(calls, [("frames", True), ("components", True), ("terminate", True)])
                # A document open: left alone.
                states[:] = [True]
                context, calls, on_main = self.office(documents=True)
                with patch.object(launch, "connect", return_value=context):
                    self.assertFalse(launch.retire_idle(root, profile, {}, wait=0, run=on_main))
                self.assertNotIn("terminate", [name for name, _inside in calls])
                # Office refused to close, or was too busy to answer: reused as before.
                for outcome in (dict(terminated=False), None):
                    states[:] = [True]
                    context, calls, on_main = self.office(**(outcome or {}))
                    run = on_main if outcome else (lambda *_arguments: (_ for _ in ()).throw(TimeoutError()))
                    with patch.object(launch, "connect", return_value=context):
                        self.assertFalse(launch.retire_idle(root, profile, {}, wait=0, run=run))
            # High contrast was switched since this idle Office started: closed too, though nothing else changed.
            states = [True, True, False]
            context, calls, on_main = self.office()
            with patch.object(launch, "presentation_revision", return_value="old"), \
                    patch.object(launch.accents, "high_contrast", return_value=True), \
                    patch.object(launch, "running", side_effect=lambda *_: states.pop(0) if len(states) > 1 else states[0]), \
                    patch.object(launch, "connect", return_value=context):
                self.assertTrue(launch.retire_idle(root, profile, {}, wait=5, run=on_main))
            # Up to date: never even connects.
            with patch.object(launch, "presentation_revision", return_value="old"), \
                    patch.object(launch, "running", return_value=True), \
                    patch.object(launch, "connect", side_effect=AssertionError("connected")):
                self.assertFalse(launch.retire_idle(root, profile, {}, wait=0))


@unittest.skipUnless(all(Path(folder, name).is_file() for folder in ["/usr/lib/x86_64-linux-gnu/girepository-1.0"]
                         for name in ("Gtk-4.0.typelib", "Adw-1.typelib")), "GTK 4 and libadwaita required")
class PreviewTests(unittest.TestCase):
    def test_a_preview_never_shares_the_live_window(self):
        """A preview is its own instance: as one application, either could open the other's window."""
        script = (f"import sys; sys.path.insert(0, {str(SETTINGS)!r}); import app; from gi.repository import Gio; "
                  "args = app.argparse.Namespace(values='x.json', pipe=None, page=None); "
                  "live = app.argparse.Namespace(values=None, pipe='p', page=None); "
                  "print(bool(app.App(args).get_flags() & Gio.ApplicationFlags.NON_UNIQUE), "
                  "bool(app.App(live).get_flags() & Gio.ApplicationFlags.NON_UNIQUE))")
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.stdout.split(), ["True", "False"], result.stderr[-500:])


@unittest.skipUnless(shutil.which("soffice") and importlib.util.find_spec("uno") and not os.environ.get("NORVI_SKIP_LO"),
                     "LibreOffice and its Python bridge required")
class RealOfficeTests(unittest.TestCase):
    """Every binding against a real Office's configuration, in a throwaway profile."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        profile = Path(cls.tmp.name, "profile")
        cls.pipe = f"norvi_settings_test_{os.getpid()}"
        env = {key: value for key, value in os.environ.items() if key not in ("SAL_USE_VCLPLUGIN", "GDK_BACKEND")}
        cls.process = subprocess.Popen(["soffice", "--headless", "--norestore", "--nologo",
                                        "-env:UserInstallation=" + profile.as_uri(),
                                        f"--accept=pipe,name={cls.pipe};urp;"],
                                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       start_new_session=True)
        office = load("settings_office", SETTINGS / "office.py")
        until = time.monotonic() + 120
        while True:
            try:
                cls.office = office.Office(cls.pipe)
                break
            except office.OfficeUnavailable:
                if time.monotonic() > until or cls.process.poll() is not None:
                    cls.tearDownClass()
                    raise
                time.sleep(0.25)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.office.desktop.terminate()
        except Exception:
            pass
        try:
            cls.process.wait(30)
        except subprocess.TimeoutExpired:
            os.killpg(cls.process.pid, 9)
            cls.process.wait(10)
        cls.tmp.cleanup()

    def kind_of(self, setting):
        return self.office.node(setting.node).getPropertySetInfo().getPropertyByName(setting.prop).Type.typeName

    def test_every_binding_reads_as_its_kind(self):
        types = {"switch": {"boolean"}, "number": {"short", "long", "hyper", "double"}, "text": {"string"},
                 "folder": {"string"}, "choice": {"short", "long", "string", "boolean"}}
        for _category, _group, setting in spec.settings():
            if setting.kind not in types:
                continue
            with self.subTest(setting.key):
                self.assertIn(self.kind_of(setting), types[setting.kind])
                info = self.office.node(setting.node).getPropertySetInfo()
                for other in (*setting.also, *([setting.nonmetric] if setting.nonmetric else [])):
                    self.assertTrue(info.hasPropertyByName(other), other)
                value = self.office.read(setting)
                if setting.kind == "choice" and value is not None:
                    self.assertIn(value, [option[0] for option in setting.options] + [""])
                if setting.kind == "choice" and value is None:
                    self.assertTrue(setting.unset or setting.unset_value is not None)

    def test_changes_are_stored_with_the_declared_types(self):
        cases = {"tips": False, "recent": 12.0, "completion_min": 10.0, "middle_button": 1,
                 "pdf_dpi": 150, "sheet_prefix": "Tab", "writer_format": "MS Word 2007 XML",
                 "highlight_export": True, "work_folder": "file:///tmp"}
        settings = {setting.key: setting for _c, _g, setting in spec.settings()}
        for key, value in cases.items():
            with self.subTest(key):
                self.office.write(settings[key], value)
                stored = self.office.read(settings[key])
                self.assertEqual(stored, int(round(value)) if isinstance(value, float) else value)

    def test_units_follow_the_locales_measurement_system(self):
        settings = {setting.key: setting for _c, _g, setting in spec.settings()}
        self.assertIsInstance(self.office.metric(), bool)
        node = lambda: self.office.node(settings["impress_unit"].node)  # noqa: E731
        saved = self.office.measures_metric
        try:
            for metric, prop, value in ((True, "Metric", 1), (False, "NonMetric", 7)):
                self.office.measures_metric = metric
                self.office.write(settings["impress_unit"], value)
                self.assertEqual(node().getPropertyValue(prop), value)
                self.assertEqual(self.office.read(settings["impress_unit"]), value)
        finally:
            self.office.measures_metric = saved

    def test_date_and_time_print_together(self):
        setting = next(s for _c, _g, s in spec.settings() if s.key == "print_date_time")
        for value in (True, False):
            self.office.write(setting, value)
            node = self.office.node(setting.node)
            self.assertEqual((node.getPropertyValue("Date"), node.getPropertyValue("Time")), (value, value))
            self.assertEqual(self.office.read(setting), value)

    def test_folders_resolve_office_variables(self):
        work = next(s for _c, _g, s in spec.settings() if s.key == "work_folder")
        self.office.write(work, "$(work)")
        self.assertTrue(self.office.path(self.office.read(work)).startswith("file:///"))

    def test_display_settings_also_change_in_open_windows(self):
        from com.sun.star.beans import PropertyValue
        hidden = PropertyValue()
        hidden.Name, hidden.Value = "Hidden", True
        settings = {setting.key: setting for _c, _g, setting in spec.settings()}
        for factory, key in (("swriter", "mark_space"), ("scalc", "show_formulas")):
            with self.subTest(key):
                document = self.office.desktop.loadComponentFromURL(f"private:factory/{factory}", "_blank", 0,
                                                                   (hidden,))
                try:
                    controller = document.getCurrentController()
                    view = controller.getViewSettings() if factory == "swriter" else controller
                    for value in (False, True, False):
                        self.office.write(settings[key], value)
                        self.assertEqual(view.getPropertyValue(spec.OPEN_WINDOWS[key]), value)
                finally:
                    document.close(True)

    def test_the_options_tidy_switch_creates_what_it_hides(self):
        self.office.set_tidy(True)
        self.assertTrue(self.office.tidy())
        self.office.set_tidy(False)
        self.assertFalse(self.office.tidy())
        self.office.set_tidy(True)
        self.assertTrue(self.office.tidy())


@unittest.skipUnless(shutil.which("soffice") and importlib.util.find_spec("uno") and not os.environ.get("NORVI_SKIP_LO"),
                     "LibreOffice and its Python bridge required")
class OfficeGoneTests(unittest.TestCase):
    def test_settings_hear_when_their_office_closes(self):
        """Office Settings closes with its Office, so the gear never shows a window with a dead connection."""
        with tempfile.TemporaryDirectory() as temporary:
            pipe = f"norvi_settings_gone_{os.getpid()}"
            env = {key: value for key, value in os.environ.items() if key not in ("SAL_USE_VCLPLUGIN", "GDK_BACKEND")}
            process = subprocess.Popen(["soffice", "--headless", "--norestore", "--nologo",
                                        "-env:UserInstallation=" + Path(temporary, "profile").as_uri(),
                                        f"--accept=pipe,name={pipe};urp;"], env=env, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, start_new_session=True)
            try:
                office_module = load("settings_office_gone", SETTINGS / "office.py")
                until = time.monotonic() + 120
                while True:
                    try:
                        office = office_module.Office(pipe)
                        break
                    except office_module.OfficeUnavailable:
                        self.assertLess(time.monotonic(), until, "Office did not start")
                        time.sleep(0.25)
                gone = threading.Event()
                office.on_gone(gone.set)
                try:
                    office.desktop.terminate()
                except Exception:
                    pass
                self.assertTrue(gone.wait(30), "no notice when Office closed")
            finally:
                try:
                    process.wait(30)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, 9)
                    process.wait(10)


if __name__ == "__main__":
    unittest.main()
