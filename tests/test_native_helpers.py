import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]


def runtime():
    with patch.dict(sys.modules, {"uno_utils": SimpleNamespace(connect=None, prop=None, stop_office=None),
                                  "calc_ribbon": SimpleNamespace(prepare=None, preview_package=None, SHORTCUTS=None)}):
        spec = importlib.util.spec_from_file_location("native_helper_test", ROOT / "norvi-office/experiments/desktop/launch.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


def broker():
    header = ROOT / "norvi-office/experiments/native-header"
    with patch.object(sys, "path", [str(header), *sys.path]):
        spec = importlib.util.spec_from_file_location("native_broker_test", header / "actions.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class NativeHelperTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("uno"), "LibreOffice's Python bridge required")
    def test_command_state_is_asked_on_the_office_main_thread_or_not_at_all(self):
        actions = broker()
        # Office calls the work back later, from its own main thread.
        later = SimpleNamespace(addCallback=lambda task, _data: threading.Thread(
            target=task.notify, args=(None,)).start())
        self.assertEqual(actions.on_main(later, lambda: 7), 7)
        with self.assertRaises(KeyError):
            actions.on_main(later, lambda: {}["missing"])
        # A busy Office answers too late: the caller gets an error and work not yet started never runs.
        late, ran = [], []
        never = SimpleNamespace(addCallback=lambda task, _data: late.append(task))
        with patch.object(actions.threading.Event, "wait", return_value=False), self.assertRaises(TimeoutError):
            actions.on_main(never, lambda: ran.append(1))
        late[0].notify(None)
        self.assertEqual(ran, [])

        # A description and an action touch the frame only from inside that callback.
        inside, touched, replies = [], [], []

        def call_back(task, _data):
            inside.append(True)
            task.notify(None)
            inside.pop()
        instance = actions.Broker.__new__(actions.Broker)
        instance.main = SimpleNamespace(addCallback=call_back)
        instance.frame = lambda *_arguments, **_options: SimpleNamespace(
            activate=lambda: touched.append(("activate", bool(inside))))
        instance.enabled = lambda _frame, name: touched.append((name, bool(inside))) or True
        instance.dispatcher = SimpleNamespace(executeDispatch=lambda *arguments: replies.append(arguments[1]))
        invocation = SimpleNamespace(return_value=replies.append, return_dbus_error=lambda *error: replies.append(error))
        instance.call(None, ":1.7", None, None, "Describe",
                      SimpleNamespace(unpack=lambda: (1, 2, "window", "token")), invocation)
        instance.call(None, ":1.7", None, None, "Activate",
                      SimpleNamespace(unpack=lambda: (1, 2, "window", "save", "token")), invocation)
        self.assertEqual([name for name, _on_main in touched], [*actions.COMMANDS, "activate", "save"])
        self.assertTrue(all(on_main for _name, on_main in touched))
        self.assertEqual(replies[1], ".uno:Save")
        self.assertEqual(len(replies), 3)

    @unittest.skipUnless(importlib.util.find_spec("uno"), "LibreOffice's Python bridge required")
    def test_helper_leaves_with_the_suite_and_starts_over_for_a_restarted_engine(self):
        actions = broker()
        suite = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "--accept=pipe,name=check;urp;"])
        try:
            with tempfile.TemporaryDirectory() as directory:
                def close(record, pipe="check"):
                    Path(directory, "running.json").write_text(json.dumps(record))
                    with patch.dict(actions.os.environ, {"NORVI_OFFICE_SESSION_DIR": directory}), \
                            patch.object(actions.os, "execv") as start_over, patch.object(actions.os, "_exit") as leave:
                        actions.Gone(pipe).disposing(None)
                    leave.assert_called_once_with(0)
                    return start_over.call_args_list

                self.assertEqual(close({}), [])  # no launcher record: the isolated harness
                self.assertEqual(close([]), [])  # a record that is not one
                self.assertEqual(close({"office_group": suite.pid}, "other"), [])  # not this suite's process
                self.assertEqual(close({"office_group": suite.pid}), [call(sys.executable, sys.orig_argv)])
                # Starting over fails: the helper still leaves instead of staying with a closed pipe.
                with patch.dict(actions.os.environ, {"NORVI_OFFICE_SESSION_DIR": directory}), \
                        patch.object(actions.os, "execv", side_effect=OSError("no interpreter")), \
                        patch.object(actions.os, "_exit") as leave, self.assertRaises(OSError):
                    actions.Gone("check").disposing(None)
                leave.assert_called_once_with(0)
                suite.kill()
                suite.wait()
                self.assertEqual(close({"office_group": suite.pid}), [])  # the suite has gone
        finally:
            suite.kill()
            suite.wait()

    @unittest.skipUnless(importlib.util.find_spec("uno"), "LibreOffice's Python bridge required")
    def test_helper_waiting_for_a_restarted_engine_leaves_once_the_suite_has_gone(self):
        actions = broker()
        with patch.object(actions, "suite", return_value=False), self.assertRaises(SystemExit) as stop:
            actions.Broker("norvi-check-no-such-pipe", "token")
        self.assertEqual(stop.exception.code, 0)

    def test_reused_pid_and_other_session_are_not_accepted_as_live_helpers(self):
        launch = runtime()
        with tempfile.TemporaryDirectory() as directory:
            root, proc = Path(directory) / "session", Path(directory) / "proc"
            process = proc / "123"
            process.mkdir(parents=True)
            process.joinpath("cmdline").write_bytes(b"/usr/bin/python3\0/runtime/native-header/actions.py\0legacy-channel\0")
            process.joinpath("environ").write_bytes(b"NORVI_OFFICE_SESSION_DIR=" + str(root).encode() + b"\0")
            record = {"broker": 123, "pipe": "legacy-channel"}
            self.assertTrue(launch.helper_alive(root, record, "broker", proc))
            self.assertFalse(launch.helper_alive(root, {**record, "pipe": "another-channel"}, "broker", proc))
            self.assertFalse(launch.helper_alive(root, record, "geometry", proc))
            process.joinpath("environ").write_bytes(b"NORVI_OFFICE_SESSION_DIR=/another/session\0")
            self.assertFalse(launch.helper_alive(root, record, "broker", proc))
            process.joinpath("environ").write_bytes(b"NORVI_OFFICE_SESSION_DIR=" + str(root).encode() + b"\0")
            process.joinpath("cmdline").write_bytes(b"/usr/bin/python3\0/other/native-header/unrelated.py\0")
            self.assertFalse(launch.helper_alive(root, record, "broker", proc))
            process.joinpath("cmdline").write_bytes(b"")
            self.assertFalse(launch.helper_alive(root, record, "broker", proc))
            self.assertFalse(launch.helper_alive(root, {"broker": True}, "broker", proc))

    def test_missing_broker_recovers_using_running_legacy_channel_and_preserves_live_geometry(self):
        launch = runtime()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            record = {"office_group": 100, "pipe": "legacy-desktop-channel", "broker": 111, "geometry": 222}
            env = {"NORVI_OFFICE_SESSION_DIR": str(root)}
            with patch.object(launch, "helper_alive", side_effect=lambda _root, _record, role: role == "geometry"), \
                    patch.object(launch.subprocess, "Popen", return_value=SimpleNamespace(pid=333)) as spawn:
                launch.ensure_helpers(root, record, env)
            self.assertEqual(record["broker"], 333)
            self.assertEqual(record["geometry"], 222)
            arguments = spawn.call_args.args[0]
            self.assertEqual(arguments[-2:], [str(launch.HEADER / "actions.py"), "legacy-desktop-channel"])
            self.assertEqual(json.loads((root / "running.json").read_text()), record)

    def test_partial_helper_recovery_is_recorded_for_next_launch(self):
        launch = runtime()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            record = {"office_group": 100, "pipe": "private-channel"}
            with patch.object(launch, "helper_alive", return_value=False), \
                    patch.object(launch.subprocess, "Popen", side_effect=[SimpleNamespace(pid=333), OSError("spawn failed")]):
                with self.assertRaises(OSError):
                    launch.ensure_helpers(root, record, {})
            saved = json.loads((root / "running.json").read_text())
            self.assertEqual(saved["broker"], 333)
            self.assertNotIn("geometry", saved)

    def test_reused_service_profile_is_verified_before_helpers_or_documents(self):
        launch = runtime()
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            root = state / "norvi-office/desktop"
            root.mkdir(parents=True)
            profile = root / "profile-calc"
            (root / "running.json").write_text(json.dumps({"pipe": "legacy-channel"}))
            with patch.dict(launch.os.environ, {"XDG_STATE_HOME": str(state)}), \
                    patch.object(launch, "qualified", return_value=True), \
                    patch.object(launch, "initialize", return_value=profile), \
                    patch.object(launch, "running", return_value=True), \
                    patch.object(launch, "connect", side_effect=RuntimeError("wrong profile")) as connect, \
                    patch.object(launch, "ensure_helpers") as helpers, \
                    patch.object(launch.subprocess, "Popen") as spawn:
                with self.assertRaises(RuntimeError):
                    launch.launch("calc", ["/tmp/example.ods"])
            connect.assert_called_once_with("legacy-channel", profile)
            helpers.assert_not_called()
            spawn.assert_not_called()

    def test_versions_are_asked_once_per_engine_and_shell_build(self):
        launch = runtime()
        with tempfile.TemporaryDirectory() as directory:
            engine, shell = Path(directory, "engine"), Path(directory, "shell")
            engine.write_text("1")
            shell.write_text("1")
            replies = {"libreoffice": "LibreOffice 26.2 620\n", "gnome-shell": "GNOME Shell 50.1\n"}
            with patch.dict(launch.os.environ, {"XDG_STATE_HOME": str(Path(directory, "state"))}), \
                    patch.object(launch, "ENGINE", (engine, shell)), \
                    patch.object(launch.subprocess, "check_output", side_effect=lambda args, **_: replies[args[0]]) as ask:
                self.assertEqual(launch.versions(), ("26.2", "50"))
                self.assertEqual(launch.versions(), ("26.2", "50"))
                self.assertEqual(ask.call_count, 2)
                # A package update replaces the file: the new engine is asked, never assumed.
                replies["libreoffice"] = "LibreOffice 26.8 1\n"
                engine.write_text("22")
                self.assertEqual(launch.versions(), ("26.8", "50"))
                (launch.state_root() / "engine.json").write_text("[]")
                self.assertEqual(launch.versions(), ("26.8", "50"))
                engine.unlink()
                before = ask.call_count
                launch.versions()
                self.assertEqual(ask.call_count, before + 2, "An engine we cannot see is asked every time")

    def test_ready_starts_the_engine_without_a_window_once_office_was_used(self):
        launch = runtime()
        self.assertIn("--nodefault", launch.command(launch.READY, []))
        self.assertNotIn("--ready", launch.command(launch.READY, []))
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(launch.os.environ, {"XDG_STATE_HOME": directory}), \
                patch.object(launch, "qualified", return_value=False), \
                patch.object(launch.subprocess, "Popen") as spawn:
            self.assertFalse(launch.launch(launch.READY, [])["ready"])
            root = Path(directory, "norvi-office/desktop")
            root.mkdir(parents=True)
            (root / "profile-ready.json").write_text("{}")
            self.assertFalse(launch.launch(launch.READY, [])["native"])
            self.assertFalse(launch.launch(launch.PREPARE, [])["native"])
            spawn.assert_not_called()

    def test_prepare_refreshes_the_profile_and_starts_nothing(self):
        launch = runtime()
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(launch.os.environ, {"XDG_STATE_HOME": directory, "GTK_THEME": "Inherited"}), \
                patch.object(launch, "qualified", return_value=True), \
                patch.object(launch, "retire_idle"), \
                patch.object(launch.accents, "current", return_value="purple"), \
                patch.object(launch, "initialize") as initialize, \
                patch.object(launch, "running", return_value=False), \
                patch.object(launch.subprocess, "Popen") as spawn:
            root = Path(directory, "norvi-office/desktop")
            root.mkdir(parents=True)
            (root / "profile-ready.json").write_text("{}")
            with patch.object(launch.accents, "high_contrast", return_value=False):
                self.assertTrue(launch.launch(launch.PREPARE, [])["prepared"])
            self.assertIn("dark", initialize.call_args.args[1]["GTK_THEME"])
            # High contrast keeps the desktop's own theme: a forced dark one hid the text of coloured cells.
            with patch.object(launch.accents, "high_contrast", return_value=True):
                launch.launch(launch.PREPARE, [])
            self.assertNotIn("GTK_THEME", initialize.call_args.args[1])
            self.assertEqual(initialize.call_count, 2)
            spawn.assert_not_called()

    def test_a_running_office_is_never_started_a_second_time(self):
        launch = runtime()
        manager = SimpleNamespace(createInstanceWithContext=lambda _name, _context: None)
        for marked, shown in ((True, None), (False, None), (False, "a Base window")):
            with tempfile.TemporaryDirectory() as directory, \
                    patch.dict(launch.os.environ, {"XDG_STATE_HOME": directory}), \
                    patch.object(launch, "qualified", return_value=True), \
                    patch.object(launch, "retire_idle"), \
                    patch.object(launch.accents, "current", return_value="purple"), \
                    patch.object(launch.accents, "high_contrast", return_value=False), \
                    patch.object(launch, "initialize", return_value=Path(directory, "profile")), \
                    patch.object(launch, "running", return_value=True), \
                    patch.object(launch, "connect", return_value=SimpleNamespace(ServiceManager=manager)), \
                    patch.object(launch, "ensure_helpers"), \
                    patch.object(launch, "shown_frame", return_value=shown), \
                    patch.object(launch, "wait_for_window") as wait, \
                    patch.object(launch.subprocess, "Popen") as spawn:
                root = Path(directory, "norvi-office/desktop")
                root.mkdir(parents=True)
                record = json.dumps({"pipe": "kept", "office_group": 7})
                (root / "running.json").write_text(record)
                if marked:
                    (root / "first-window.json").write_text("{}")
                self.assertTrue(launch.launch("calc", ["/tmp/plan.ods"])["reused"])
                spawn.assert_called_once()
                self.assertFalse([part for part in spawn.call_args.args[0] if part.startswith("--accept")])
                self.assertEqual((root / "running.json").read_text(), record)
                # Only an Office kept ready before its first window ever still gets that window's defaults.
                self.assertEqual(wait.called, not marked and shown is None)

    def test_a_refresh_never_waits_for_a_launch_in_progress(self):
        launch = runtime()
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(launch.os.environ, {"XDG_STATE_HOME": directory}), \
                patch.object(launch, "qualified", return_value=True), \
                patch.object(launch, "initialize") as initialize:
            root = Path(directory, "norvi-office/desktop")
            root.mkdir(parents=True)
            (root / "profile-ready.json").write_text("{}")
            with (root / "launch.lock").open("w") as held:
                launch.fcntl.flock(held, launch.fcntl.LOCK_EX)
                self.assertFalse(launch.launch(launch.PREPARE, [])["prepared"])
            initialize.assert_not_called()

    def test_parallel_profiles_have_distinct_header_bus_names(self):
        launch = runtime()
        first = launch.service_bus(Path("/tmp/first-profile"))
        self.assertEqual(first, launch.service_bus(Path("/tmp/first-profile")))
        self.assertNotEqual(first, launch.service_bus(Path("/tmp/second-profile")))
        self.assertTrue(first.rsplit(".", 1)[1].startswith("p"))
