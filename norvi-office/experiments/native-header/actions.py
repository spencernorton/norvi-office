"""Allowlisted UNO actions for a launch-scoped native GTK header."""
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import threading
import time

import uno
import unohelper
from urllib.parse import unquote, urlsplit

from com.sun.star.awt import XCallback
from com.sun.star.frame import XStatusListener
from com.sun.star.lang import IndexOutOfBoundsException, XEventListener
from gi.repository import Gio, GLib

from routing import COMMANDS, matching_frame, uses_pipe
from uno_utils import verify_profile

API = """<node><interface name="dev.norvi.OfficeHeader">
  <method name="Describe">
    <arg type="u" direction="in"/><arg type="t" direction="in"/>
    <arg type="s" direction="in"/><arg type="s" direction="in"/>
    <arg type="a{sb}" direction="out"/>
  </method>
  <method name="Activate">
    <arg type="u" direction="in"/><arg type="t" direction="in"/><arg type="s" direction="in"/>
    <arg type="s" direction="in"/><arg type="s" direction="in"/>
    <arg type="b" direction="out"/>
  </method>
</interface></node>"""


SETTINGS = Path(__file__).resolve().parents[1] / "settings/app.py"
# What Office's own processes carry that Office Settings must not: the header's secret, and the GTK 3
# module, theme and toolkit choices that belong to Office alone (libadwaita styles itself; a GTK_THEME
# meant for Office's GTK 3 would override it).
PRIVATE = ("NORVI_OFFICE_HEADER_TOKEN", "GTK3_MODULES", "GTK_THEME", "SAL_USE_VCLPLUGIN", "NORVI_OFFICE_STYLE",
           "NORVI_OFFICE_POPUP_SCHEMAS")


def typelibs(*names, environ=os.environ):
    """Whether GObject typelibs are installed, without loading GTK 4 into this GTK-free process."""
    folders = [Path(path) for path in environ.get("GI_TYPELIB_PATH", "").split(":") if path]
    folders += [Path("/usr/lib", sysconfig.get_config_var("MULTIARCH") or "", "girepository-1.0"),
                Path("/usr/lib/girepository-1.0")]
    return all(any((folder / f"{name}.typelib").is_file() for folder in folders) for name in names)


def open_settings(pipe, environ=os.environ, spawn=subprocess.Popen):
    """Start Office Settings, the window the gear opens, for the Office on this pipe. A second start only
    brings the open window forward (it is a single-instance application). False when it cannot run here,
    so the gear opens LibreOffice's own options instead."""
    if not SETTINGS.is_file() or not typelibs("Gtk-4.0", "Adw-1", environ=environ):
        return False
    env = {key: value for key, value in environ.items() if key not in PRIVATE}
    root = environ.get("NORVI_OFFICE_SESSION_DIR")
    try:
        log = open(Path(root, "settings.log"), "ab") if root else subprocess.DEVNULL
    except OSError:
        log = subprocess.DEVNULL  # a log is no reason to refuse the window
    try:
        process = spawn([sys.executable, str(SETTINGS), "--pipe", pipe], env=env, stdin=subprocess.DEVNULL,
                        stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError:
        return False
    finally:
        if log is not subprocess.DEVNULL:
            log.close()
    # Reaped by the main loop when it exits, so closed windows leave no zombie behind.
    GLib.child_watch_add(GLib.PRIORITY_DEFAULT, process.pid, lambda *_: None)
    return True


class Status(unohelper.Base, XStatusListener):
    def __init__(self):
        self.enabled = False

    def statusChanged(self, event):
        self.enabled = bool(event.IsEnabled)

    def disposing(self, _event):
        self.enabled = False


def suite(pipe):
    """Whether the process the launcher started is still there, checked as the launcher checks it; None without
    the launcher's record (the isolated harness). That process outlives an engine that restarts itself in place."""
    try:
        leader = json.loads(Path(os.environ["NORVI_OFFICE_SESSION_DIR"], "running.json").read_text())["office_group"]
    except (KeyError, OSError, TypeError, ValueError):
        return None
    try:
        return f"--accept=pipe,name={pipe};urp;".encode() in Path(f"/proc/{leader}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False


class Gone(unohelper.Base, XEventListener):
    """Office closed its end of the pipe. While the suite's own process is still there its engine may be
    restarting itself, so the helper starts over and waits for it; once the suite has gone the helper leaves."""
    def __init__(self, pipe):
        self.pipe = pipe

    def disposing(self, _event):
        try:
            if suite(self.pipe):
                os.execv(sys.executable, sys.orig_argv)
        finally:
            os._exit(0)  # whatever failed above, never stay behind with a closed pipe


class OnMain(unohelper.Base, XCallback):
    """One piece of work for Office's own main thread."""
    def __init__(self, work):
        self.work = work
        self.done = threading.Event()
        self.result = self.error = None

    def notify(self, _data):
        work = self.work
        if work is None:
            return
        try:
            self.result = work()
        except Exception as error:
            self.error = error
        self.done.set()


def on_main(main, work, wait=0.9):
    """Base's controller is main-thread only: asking it from a bridge thread corrupted Office's
    memory and froze every open window. `main` is Office's AsyncCallback service; the calls
    `work` makes run on the thread that calls it back."""
    task = OnMain(work)
    main.addCallback(task, None)
    if not task.done.wait(wait):
        task.work = None  # Office is busy and the caller has stopped waiting
        raise TimeoutError
    if task.error:
        raise task.error
    return task.result


class Broker:
    def __init__(self, pipe, token):
        self.token = token
        self.pipe = pipe
        self.bindings = {}
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        for _ in range(150):
            try:
                self.context = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
                break
            except Exception:
                if suite(pipe) is False:
                    sys.exit(0)  # the suite closed: this helper was only waiting in case its engine came back
                time.sleep(0.1)
        else:
            raise RuntimeError("Private LibreOffice pipe did not become available")
        self.gone = Gone(pipe)
        for bridge in local.ServiceManager.createInstanceWithContext(
                "com.sun.star.bridge.BridgeFactory", local).getExistingBridges():
            bridge.addEventListener(self.gone)
        manager = self.context.ServiceManager
        expected_profile = os.environ.get("NORVI_OFFICE_PROFILE_URI")
        if expected_profile:
            verify_profile(self.context, Path(unquote(urlsplit(expected_profile).path)))
        self.desktop = manager.createInstanceWithContext("com.sun.star.frame.Desktop", self.context)
        self.transformer = manager.createInstanceWithContext("com.sun.star.util.URLTransformer", self.context)
        self.dispatcher = manager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", self.context)
        self.main = manager.createInstanceWithContext("com.sun.star.awt.AsyncCallback", self.context)
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.registration = self.bus.register_object(
            "/dev/norvi/OfficeHeader", Gio.DBusNodeInfo.new_for_xml(API).interfaces[0],
            self.call, None, None,
        )
        self.owner = Gio.bus_own_name_on_connection(
            self.bus, os.environ.get("NORVI_OFFICE_HEADER_BUS", "dev.norvi.OfficeHeader"),
            Gio.BusNameOwnerFlags.NONE, None, None,
        )

    def frame(self, sender, pid, handle, identity, token, bind=False):
        if token != self.token:
            return None
        peer = self.bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
            GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 500, None,
        ).unpack()[0]
        if peer != pid or not uses_pipe(Path(f"/proc/{peer}/cmdline").read_bytes(), self.pipe):
            return None
        key = (pid, identity)
        collection = self.desktop.getFrames()
        try:
            frames = [collection.getByIndex(i) for i in range(collection.getCount())]
        except IndexOutOfBoundsException:
            return None  # a window closed while they were counted; the header asks again
        frame = matching_frame(frames, handle)
        if key in self.bindings:
            return frame if frame is not None and frame == self.bindings[key] else None
        if not bind:
            return None
        if frame is not None:
            if len(self.bindings) >= 128:
                self.bindings.pop(next(iter(self.bindings)))
            self.bindings[key] = frame
        return frame

    def enabled(self, frame, command):
        url = uno.createUnoStruct("com.sun.star.util.URL")
        url.Complete = COMMANDS[command]
        _, url = self.transformer.parseStrict(url)
        dispatch = frame.queryDispatch(url, "", 0)
        if dispatch is None:
            return False
        listener = Status()
        dispatch.addStatusListener(listener, url)
        dispatch.removeStatusListener(listener, url)
        return listener.enabled

    def call(self, _connection, sender, _path, _interface, method, parameters, invocation):
        try:
            arguments = parameters.unpack()
            pid, handle, identity = arguments[:3]
            frame = self.frame(sender, pid, handle, identity, arguments[-1], bind=method == "Describe")
            if method == "Describe":
                # The header gives up on a description after one second.
                states = {name: False for name in COMMANDS} if frame is None else on_main(
                    self.main, lambda: {name: self.enabled(frame, name) for name in COMMANDS})
                invocation.return_value(GLib.Variant("(a{sb})", (states,)))
            elif method == "Activate":
                command = arguments[3]
                allowed = frame is not None and command in COMMANDS
                if allowed:
                    def ready():
                        frame.activate()
                        return self.enabled(frame, command)
                    # The header waits 30 s for an action, so a busy Office still gets the click.
                    allowed = on_main(self.main, ready, 25)
                if allowed and not (command == "settings" and open_settings(self.pipe)):
                    # Dispatch against the matched frame, preserving LibreOffice's
                    # own Save/Open dialogs, undo manager and command semantics.
                    self.dispatcher.executeDispatch(frame, COMMANDS[command], "", 0, ())
                invocation.return_value(GLib.Variant("(b)", (allowed,)))
        except Exception as error:
            print(f"{method}: {type(error).__name__}", flush=True)
            invocation.return_dbus_error("dev.norvi.OfficeHeader.Error", "Office action unavailable")


if __name__ == "__main__":
    root = os.environ.get("NORVI_OFFICE_SESSION_DIR") or os.environ.get("NORVI_OFFICE_TEST_DIR")
    desktop = root and os.environ.get("NORVI_OFFICE_SESSION_DIR") == root and Path(root, "native-session.json").is_file()
    if not root or (not desktop and os.environ.get("XDG_CONFIG_HOME") != str(Path(root) / "config")):
        sys.exit("Run the isolated native header harness.")
    token = os.environ["NORVI_OFFICE_HEADER_TOKEN"]
    broker = Broker(sys.argv[1], token)
    Path(root, "actions-ready.json").write_text(json.dumps({"ready": True}))
    GLib.MainLoop().run()
