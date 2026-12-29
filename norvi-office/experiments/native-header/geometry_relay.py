"""Reuse the shared semantic boundary with a narrow native-header join."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wayland-glass/extension"))
import geometry  # noqa: E402

Atspi, Gio, GLib = geometry.Atspi, geometry.Gio, geometry.GLib
pending = 0
EVENTS = ("object:bounds-changed", "object:children-changed", "object:state-changed:showing")
# Listening for layout events makes every application on the accessibility bus send them, and a resize
# moves every widget: listen only while the Shell side of the glass experiment is there to read reports.
relay = {"listener": None, "timer": 0}
loop = GLib.MainLoop()


def reader_present():
    """Whether the Shell exports the interface these reports go to (the glass experiment's extension)."""
    try:
        reply = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.gnome.Shell", "/dev/norvi", "org.freedesktop.DBus.Introspectable", "Introspect", None,
            GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NO_AUTO_START, 500, None)
    except GLib.Error:
        return False
    return '<node name="OfficeGeometry"' in reply.unpack()[0]


def suite_gone():
    """Whether the Office this helper was started for has ended, read from the launcher's record."""
    try:
        record = json.loads(Path(os.environ["NORVI_OFFICE_SESSION_DIR"], "running.json").read_text())
        return f"--accept=pipe,name={record['pipe']};urp;".encode() not in \
            Path(f"/proc/{record['office_group']}/cmdline").read_bytes().split(b"\0")
    except (FileNotFoundError, ProcessLookupError):
        return "NORVI_OFFICE_SESSION_DIR" in os.environ
    except (KeyError, OSError, TypeError, ValueError):
        return False


def start():
    if relay["listener"] is None:
        listener = Atspi.EventListener.new(layout_changed)
        for event in EVENTS:
            listener.register(event)
        relay["listener"] = listener
        relay["timer"] = GLib.timeout_add(200, tick)


def stop():
    listener, relay["listener"] = relay["listener"], None
    if listener is not None:
        for event in EVENTS:
            listener.deregister(event)
    if relay["timer"]:
        GLib.source_remove(relay["timer"])
        relay["timer"] = 0


def watch():
    if suite_gone():
        loop.quit()
        return GLib.SOURCE_REMOVE
    if reader_present():
        start()
    else:
        stop()
    return GLib.SOURCE_CONTINUE


def layout_changed(event):
    global pending
    if pending or relay["listener"] is None:
        return
    try:
        application = event.source.get_application()
        if application is None or application.get_name() != "soffice":
            return
    except GLib.Error:
        return

    def update():
        global pending
        pending = 0
        if not report():
            stop()  # the reader went away; watch() starts again when it is back
        return GLib.SOURCE_REMOVE

    pending = GLib.idle_add(update)


def header_bars(node, depth=0):
    if node.get_name() == "Document controls":
        return [node]
    if depth >= 4 or node.get_role() in (
        Atspi.Role.ROOT_PANE, Atspi.Role.DOCUMENT_TEXT, Atspi.Role.TABLE,
    ):
        return []
    return [bar for child in geometry.children(node) for bar in header_bars(child, depth + 1)]


def tick():
    """The 200 ms timer: the only place that ends its own source, so a stop never orphans it."""
    if report():
        return GLib.SOURCE_CONTINUE
    relay["timer"] = 0
    stop()  # the reader went away; watch() starts again when it is back
    return GLib.SOURCE_REMOVE


def report():
    """Send the Office windows' geometry to the Shell; False when the Shell no longer has a reader."""
    started = GLib.get_monotonic_time()
    try:
        data = []
        for app in geometry.children(Atspi.get_desktop(0)):
            if app.get_name() != "soffice":
                continue
            for frame in geometry.children(app):
                if frame.get_role() != Atspi.Role.FRAME:
                    continue
                item = geometry.frame_geometry(frame, app.get_process_id())
                if not item:
                    continue
                bars = header_bars(frame)
                if os.environ.get("NORVI_OFFICE_SESSION_DIR") and len(bars) != 1:
                    continue
                box = geometry.rectangle(bars[0]) if len(bars) == 1 else None
                if box:
                    # Use GTK's actual header allocation: VCL's root-pane top
                    # can retain the original decoration offset after injection.
                    join = box[1] + box[3]
                    item["join_start"] = max(0, join - 1)
                    item["join"] = min(join + 3, item["edge"] - 1)
                data.append(item)
    except GLib.Error:
        data = []
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.gnome.Shell", "/dev/norvi/OfficeGeometry", "dev.norvi.OfficeGeometry", "Report",
            GLib.Variant("(s)", (json.dumps({"at": started, "windows": data}),)),
            None, Gio.DBusCallFlags.NONE, 250, None,
        )
    except GLib.Error as error:
        if error.matches(Gio.dbus_error_quark(), Gio.DBusError.UNKNOWN_METHOD) or \
                error.matches(Gio.dbus_error_quark(), Gio.DBusError.UNKNOWN_OBJECT):
            return False
    return True


if __name__ == "__main__":
    if not (os.environ.get("NORVI_OFFICE_TEST_DIR") or os.environ.get("NORVI_OFFICE_SESSION_DIR")):
        sys.exit("Run the isolated native header harness.")
    Atspi.set_timeout(100, 100)
    watch()
    GLib.timeout_add_seconds(10, watch)
    loop.run()
