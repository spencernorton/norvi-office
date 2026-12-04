"""Norvi Office Agent Bridge: UNO entry points (startup job and dev.norvi.agent: commands)."""
from urllib.parse import urlsplit

import unohelper
from com.sun.star.frame import FeatureStateEvent, XDispatch, XDispatchProvider
from com.sun.star.lang import XInitialization
from com.sun.star.task import XJob

from norvi_agent import runtime

PROTOCOL = "dev.norvi.agent:"

# The ribbon's Extensions tab has its own command names, because the engine names a custom command's
# icon after its URL path and the menu commands share paths (grant?level=…). Each stands for exactly
# one menu command and adds nothing: none carries the access bar's key, so raising access still asks.
RIBBON = {
    "AgentAccess": "status",
    "AgentAllowHere": "grant?level=edit",
    "AgentReadHere": "grant?level=read",
    "AgentStopHere": "grant?level=revoke",
    "AgentModeAsk": "mode?value=ask",
    "AgentModeAll": "mode?value=allow",
    "AgentModeOff": "mode?value=off",
    "AgentScripts": "scripts",
}
MODES = {"AgentModeAsk": "ask", "AgentModeAll": "allow", "AgentModeOff": "off"}
DOCUMENT = ("AgentAllowHere", "AgentReadHere", "AgentStopHere")

# Ribbon buttons, in every window, that show the access state: [listener, url, path, source].
_buttons = []


def switch_position(access):
    """The access switch's position. "Allow all documents" from an access bar lasts the session without
    changing the mode, and agents may then work on every document, so the switch shows All documents."""
    if access.mode == "off":
        return "off"
    return "allow" if access.mode == "allow" or access.allow_all else "ask"


def ribbon_path(url):
    path = urlsplit(url).path if url.startswith(PROTOCOL) else ""
    return path if path in RIBBON else None


def button_state(path):
    """(enabled, pressed) for a ribbon button; pressed is None for a plain action."""
    active = runtime.bridge
    if active is None:
        # Agent access shows why the bridge is not running; nothing else can work.
        return path == "AgentAccess", None
    access = active.access
    if path in MODES:
        return True, switch_position(access) == MODES[path]
    if path == "AgentScripts":
        return True, bool(access.allow_scripts)
    if path in DOCUMENT:
        # With access off, a grant for one document would wait unused; the switch comes first.
        return access.mode != "off", None
    return True, None


def send(entry):
    listener, url, path, source = entry
    enabled, pressed = button_state(path)
    event = FeatureStateEvent()
    event.FeatureURL = url
    event.Source = source
    event.IsEnabled = enabled
    event.Requery = False
    if pressed is not None:
        event.State = pressed
    try:
        listener.statusChanged(event)
    except Exception:
        # A closed window's button.
        if entry in _buttons:
            _buttons.remove(entry)


def broadcast():
    for entry in list(_buttons):
        send(entry)


class StartJob(unohelper.Base, XJob):
    def __init__(self, ctx):
        self.ctx = ctx

    def execute(self, _arguments):
        runtime.start(self.ctx)
        return None


class Handler(unohelper.Base, XInitialization, XDispatchProvider, XDispatch):
    def __init__(self, ctx):
        self.ctx = ctx
        self.frame = None

    def initialize(self, arguments):
        if arguments:
            self.frame = arguments[0]
        runtime.start(self.ctx)

    def queryDispatch(self, url, _target, _flags):
        return self if url.Complete.startswith(PROTOCOL) else None

    def queryDispatches(self, requests):
        return tuple(self.queryDispatch(r.FeatureURL, r.FrameName, r.SearchFlags) for r in requests)

    def dispatch(self, url, _arguments):
        path = ribbon_path(url.Complete)
        active = runtime.bridge
        if path is None:
            runtime.command(self.ctx, self.frame, url.Complete)
        elif path in MODES and active is not None and active.access.mode == MODES[path] and not (
                MODES[path] == "ask" and active.access.allow_all):
            return   # Already the setting. Ask still ends a session's "Allow all documents", as the menu's does.
        else:
            # The ribbon shows the switch and scripts state itself, so it skips the notes that follow a
            # change made from a menu. The questions before raising access are unchanged.
            runtime.command(self.ctx, self.frame, PROTOCOL + RIBBON[path], quiet=True)
        # A menu item or an access bar may have changed what the ribbon shows, in any window.
        broadcast()

    def addStatusListener(self, listener, url):
        path = ribbon_path(url.Complete)
        if path is None:
            return
        entry = [listener, url, path, self]
        _buttons.append(entry)
        send(entry)

    def removeStatusListener(self, listener, url):
        for entry in list(_buttons):
            if entry[0] == listener and entry[1].Complete == url.Complete:
                _buttons.remove(entry)


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(StartJob, "dev.norvi.office.AgentBridgeJob", ("com.sun.star.task.Job",))
g_ImplementationHelper.addImplementation(Handler, "dev.norvi.office.AgentBridgeHandler",
                                         ("com.sun.star.frame.ProtocolHandler",))
