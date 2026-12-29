"""Work that used to run on every frame of a window resize, and must not."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "norvi-office/experiments/native-header"


def relay():
    with patch.object(sys, "path", [str(HEADER), *sys.path]):
        spec = importlib.util.spec_from_file_location("resize_relay_test", HEADER / "geometry_relay.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


@unittest.skipUnless(importlib.util.find_spec("gi"), "PyGObject required")
class RelayTests(unittest.TestCase):
    """Listening for layout events makes every application send them, and a resize moves every widget:
    the relay listens only while the Shell side of the glass experiment is there to read its reports."""

    def setUp(self):
        try:
            self.relay = relay()
        except (ImportError, ValueError) as error:  # no AT-SPI typelib
            self.skipTest(str(error))
        self.calls = []
        listener = SimpleNamespace(register=lambda event: self.calls.append(("register", event)),
                                   deregister=lambda event: self.calls.append(("deregister", event)))
        self.atspi = patch.object(self.relay, "Atspi", SimpleNamespace(
            EventListener=SimpleNamespace(new=lambda callback: listener), get_desktop=lambda index: None))
        self.timers = patch.multiple(self.relay.GLib, timeout_add=lambda *a: self.calls.append(("timer",)) or 7,
                                     source_remove=lambda source: self.calls.append(("remove", source)))
        self.atspi.start()
        self.timers.start()
        self.addCleanup(self.atspi.stop)
        self.addCleanup(self.timers.stop)

    def test_the_relay_ends_with_its_office(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(self.relay.os.environ, {"NORVI_OFFICE_SESSION_DIR": directory}):
            office = subprocess.Popen(["sleep", "30"])
            record = Path(directory, "running.json")
            try:
                # Another process under a reused number is not our Office.
                record.write_text(json.dumps({"office_group": office.pid, "pipe": "norvi"}))
                self.assertTrue(self.relay.suite_gone())
            finally:
                office.kill()
                office.wait()
            self.assertTrue(self.relay.suite_gone())
            with patch.object(self.relay.Path, "read_bytes", return_value=b"soffice\0--accept=pipe,name=norvi;urp;\0"):
                self.assertFalse(self.relay.suite_gone())
                with patch.object(self.relay, "reader_present", return_value=False):
                    self.assertTrue(self.relay.watch())
            with patch.object(self.relay.loop, "quit") as quit_loop:
                self.assertFalse(self.relay.watch())
            quit_loop.assert_called_once_with()

    def test_the_relay_listens_only_while_its_reader_is_there(self):
        with patch.object(self.relay, "reader_present", return_value=False):
            self.relay.watch()
        self.assertEqual(self.calls, [])
        with patch.object(self.relay, "reader_present", return_value=True):
            self.relay.watch()
            self.relay.watch()  # already listening: nothing twice
        self.assertEqual(self.calls, [("register", event) for event in self.relay.EVENTS] + [("timer",)])
        self.calls.clear()
        with patch.object(self.relay, "reader_present", return_value=False):
            self.relay.watch()
        self.assertEqual(self.calls, [("deregister", event) for event in self.relay.EVENTS] + [("remove", 7)])

    def test_a_reader_that_goes_away_stops_the_relay(self):
        with patch.object(self.relay, "reader_present", return_value=True):
            self.relay.watch()
        Gio, GLib = self.relay.Gio, self.relay.GLib
        gone = GLib.Error.new_literal(Gio.dbus_error_quark(), "no reader", Gio.DBusError.UNKNOWN_OBJECT)
        bus = SimpleNamespace(call_sync=lambda *arguments: (_ for _ in ()).throw(gone))
        with patch.object(self.relay.geometry, "children", return_value=[]), \
                patch.object(Gio, "bus_get_sync", return_value=bus):
            self.assertEqual(self.relay.tick(), GLib.SOURCE_REMOVE)
        self.assertIsNone(self.relay.relay["listener"])
        self.assertIn(("deregister", "object:bounds-changed"), self.calls)

    def test_a_report_from_an_event_stops_the_timer_too(self):
        with patch.object(self.relay, "reader_present", return_value=True):
            self.relay.watch()
        self.calls.clear()
        with patch.object(self.relay, "report", return_value=False):
            idle = []
            with patch.object(self.relay.GLib, "idle_add", side_effect=lambda work: idle.append(work) or 9):
                event = SimpleNamespace(source=SimpleNamespace(
                    get_application=lambda: SimpleNamespace(get_name=lambda: "soffice")))
                self.relay.layout_changed(event)
            self.assertEqual(idle[0](), self.relay.GLib.SOURCE_REMOVE)
        self.assertIn(("remove", 7), self.calls)  # the timer goes with the listener: no orphan
        self.assertIsNone(self.relay.relay["listener"])

    def test_events_are_ignored_once_the_relay_has_stopped(self):
        event = SimpleNamespace(source=SimpleNamespace(get_application=lambda: self.fail("queried Office")))
        self.relay.layout_changed(event)


class HeaderSourceTests(unittest.TestCase):
    """The checks that need a compositor run in native-header/test_lifecycle.c; these pin the contract."""

    def test_opaque_windows_never_wait_for_the_shell_or_the_disk(self):
        source = (HEADER / "header.c").read_text()
        draw = source[source.index("static gboolean chrome_draw("):]
        self.assertLess(draw.index("if (!client_glass)"), draw.index("report_native_geometry"))
        report = source[source.index("static gboolean report_native_geometry("):source.index("static void complete_frame(")]
        opaque = report[report.index("if (!client_glass) {"):report.index("GVariant *reply = g_dbus_connection_call_sync(")]
        self.assertIn("g_dbus_connection_call(", opaque)
        self.assertNotIn("_sync(", opaque)
        receipt = source[source.index("static void geometry_receipt("):source.index("static gint64 geometry_retry_at;")]
        self.assertIn("native_desktop", receipt.split("{", 1)[1].split("gint64 now")[0])
        self.assertIn("G_FILE_SET_CONTENTS_NONE", receipt)


if __name__ == "__main__":
    unittest.main()
