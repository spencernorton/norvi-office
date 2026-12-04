"""Open documents: stable short ids, kinds, revisions, access grants and undoable edits."""
from contextlib import contextmanager
import threading

import uno
import unohelper
from com.sun.star.util import XModifyListener

from .util import ToolError, uno_message

KINDS = (
    ("com.sun.star.sheet.SpreadsheetDocument", "calc"),
    ("com.sun.star.presentation.PresentationDocument", "impress"),
    ("com.sun.star.drawing.DrawingDocument", "draw"),
    ("com.sun.star.text.TextDocument", "writer"),
    ("com.sun.star.text.WebDocument", "writer"),
    ("com.sun.star.text.GlobalDocument", "writer"),
    ("com.sun.star.formula.FormulaProperties", "math"),
    ("com.sun.star.sdb.OfficeDatabaseDocument", "base"),
)


def kind_of(model):
    for service, kind in KINDS:
        try:
            if model.supportsService(service):
                return kind
        except Exception:
            return None
    return None


class Revision(unohelper.Base, XModifyListener):
    """Counts modifications so cached reads (paragraph lists) know when to refresh."""

    def __init__(self):
        self.value = 0

    def modified(self, _event):
        self.value += 1

    def disposing(self, _event):
        pass


class Entry:
    def __init__(self, model, number):
        self.model = model
        self.id = f"d{number}"
        self.kind = kind_of(model)
        self.revision = Revision()
        self.cache = {}
        self.opened_by_agent = False
        try:
            model.addModifyListener(self.revision)
        except Exception:
            pass

    def cached(self, key, build):
        stamp = self.revision.value
        hit = self.cache.get(key)
        if hit and hit[0] == stamp:
            return hit[1]
        value = build()
        self.cache[key] = (self.revision.value, value)
        return value

    def invalidate(self):
        self.cache.clear()


class Access:
    """The user's consent: off, ask (per document, once per session) or allow.

    A choice made for one document (read only, deny, stop) wins over "allow all" and allow mode.
    """

    def __init__(self, mode="ask", allow_scripts=False):
        self.mode = mode
        self.allow_scripts = allow_scripts
        self.grants = {}      # doc id -> "edit" | "read"
        self.denied = set()
        self.stopped = set()  # Stop pressed: the agent asks again, even when all documents are allowed
        self.allow_all = False
        self.waiters = {}     # doc id -> threading.Event
        self.lock = threading.Lock()

    def level(self, doc_id):
        if self.mode == "off":
            return "off"
        if doc_id in self.denied:
            return "denied"
        if doc_id in self.grants:
            return self.grants[doc_id]
        if doc_id in self.stopped:
            return None
        if self.mode == "allow" or self.allow_all:
            return "edit"
        return None

    def decide(self, doc_id, level):
        with self.lock:
            if level in ("edit", "read"):
                self.grants[doc_id] = level
                self.denied.discard(doc_id)
                self.stopped.discard(doc_id)
            elif level == "all":
                self.allow_all = True
                # The document whose bar said "Allow all documents" is allowed to edit, whatever came before.
                if doc_id is not None:
                    self.grants[doc_id] = "edit"
                    self.denied.discard(doc_id)
                    self.stopped.discard(doc_id)
            elif level == "deny":
                self.grants.pop(doc_id, None)
                self.stopped.discard(doc_id)
                self.denied.add(doc_id)
            elif level == "revoke":
                self.grants.pop(doc_id, None)
                self.stopped.add(doc_id)
            event = self.waiters.pop(doc_id, None)
        if event:
            event.set()
        if level == "all":
            for waiting in list(self.waiters.values()):
                waiting.set()
            self.waiters.clear()

    def waiter(self, doc_id):
        with self.lock:
            return self.waiters.setdefault(doc_id, threading.Event())


class Documents:
    def __init__(self, ctx):
        self.ctx = ctx
        self.smgr = ctx.ServiceManager
        self.desktop = self.smgr.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
        self.entries = []
        self.counter = 0

    def _prune(self):
        alive = []
        for entry in self.entries:
            try:
                entry.model.getURL()
                if entry.model.getCurrentController() is None and entry.kind != "base":
                    continue
                alive.append(entry)
            except Exception:
                continue
        self.entries = alive

    def entry(self, model):
        for entry in self.entries:
            try:
                if entry.model == model:
                    return entry
            except Exception:
                continue
        self.counter += 1
        entry = Entry(model, self.counter)
        entry.ctx = self.ctx
        self.entries.append(entry)
        return entry

    def all(self):
        """Every open document, in window order, registered with a stable id."""
        self._prune()
        found = []
        components = self.desktop.getComponents().createEnumeration()
        while components.hasMoreElements():
            model = components.nextElement()
            if not hasattr(model, "getURL") or kind_of(model) is None:
                continue
            found.append(self.entry(model))
        return found

    def active(self):
        current = self.desktop.getCurrentComponent()
        if current is not None and kind_of(current) is not None:
            return self.entry(current)
        entries = self.all()
        return entries[-1] if entries else None

    def resolve(self, doc_id=None):
        if doc_id in (None, "", "active"):
            entry = self.active()
            if entry is None:
                raise ToolError("No document is open in Office. Use office_open to open or create one.", "no_document")
            return entry
        self.all()
        for entry in self.entries:
            if entry.id == doc_id:
                return entry
        known = ", ".join(e.id for e in self.entries) or "none"
        raise ToolError(f"No open document has id {doc_id!r} (open: {known}). Run office_status.", "no_document")


def require(entry, *kinds):
    if entry.kind not in kinds:
        wanted = " or ".join(kinds)
        raise ToolError(f"{entry.id} is a {entry.kind} document; this needs {wanted}.", "wrong_kind")


@contextmanager
def editing(entry, label, lock=True, suggest=False):
    """One undo step named 'Agent: label'; repaint once at the end; optional tracked changes."""
    model = entry.model
    try:
        if model.isReadonly():
            raise ToolError("The document is read-only in Office.", "read_only")
    except AttributeError:
        pass
    manager = model.getUndoManager()
    if manager.isLocked():
        raise ToolError("Office is in the middle of another action. Try again in a moment.", "busy")
    recording = None
    known = redline_ids(model) if suggest else None
    manager.enterUndoContext("Agent: " + label[:60])
    locked = False
    try:
        if suggest:
            try:
                recording = model.RecordChanges
                model.RecordChanges = True
            except Exception as error:
                raise ToolError("This document cannot record tracked changes.", "unsupported") from error
        if lock:
            model.lockControllers()
            locked = True
        try:
            yield
        except ToolError:
            raise
        except Exception as error:
            # UNO exceptions cannot take a __traceback__, which contextlib sets when one escapes a generator
            # context manager; re-raise as a plain error so the real message reaches the agent.
            import traceback
            from .server import log
            log("edit failed:\n" + traceback.format_exc())
            raise ToolError(f"{type(error).__name__}: {uno_message(error)}", "office_error") from None
    finally:
        if locked:
            model.unlockControllers()
        if recording is not None:
            model.RecordChanges = recording
            label_redlines(model, known, getattr(entry, "client", "Agent"))
        manager.leaveUndoContext()
        entry.invalidate()


def redline_ids(model):
    ids = set()
    try:
        items = model.getRedlines().createEnumeration()
        while items.hasMoreElements():
            ids.add(items.nextElement().RedlineIdentifier)
    except Exception:
        pass
    return ids


def label_redlines(model, known, client):
    """Office records the user's name as author; say which agent suggested each new change."""
    try:
        items = model.getRedlines().createEnumeration()
        while items.hasMoreElements():
            redline = items.nextElement()
            if redline.RedlineIdentifier not in known and not redline.RedlineComment:
                redline.setPropertyValue("RedlineComment", f"Suggested by {client}")
    except Exception:
        pass


def undo_titles(entry):
    try:
        return list(entry.model.getUndoManager().getAllUndoActionTitles())
    except Exception:
        return []


def frame_of(entry):
    controller = entry.model.getCurrentController()
    return controller.getFrame() if controller is not None else None


def system_path(url):
    if not url:
        return None
    try:
        return uno.fileUrlToSystemPath(url)
    except Exception:
        return url
