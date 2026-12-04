"""The bridge: a private Unix socket served inside Office; every call runs on Office's main thread."""
import fcntl
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import struct as cstruct
import threading
import time
import traceback

import unohelper
from com.sun.star.awt import XCallback

from . import schemas, tools
from .docs import Access, Documents
from .util import ToolError, private_dir, pv, uno_message

REQUEST_LIMIT = 8 * 1024 * 1024
SLOW = {"doc_render": 120, "office_save": 180, "office_python": 130, "office_open": 120, "office_batch": 180,
        "office_command": 60, "chart": 60, "styles": 60}
CONSENT_WAIT = 120
CONSENT_LIMIT = 15 * 60  # seconds one request may spend collecting consent for its documents
CONFIG = "/dev.norvi.office.AgentBridge/Settings"


def socket_path():
    override = os.environ.get("NORVI_OFFICE_AGENT_SOCKET")
    if override:
        return Path(override)
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "norvi-office" / "agent.sock"


class MainCall(unohelper.Base, XCallback):
    def __init__(self, function):
        self.function = function
        self.lock = threading.Lock()  # guards started/cancelled only, never the run itself
        self.done = threading.Event()
        self.started = False
        self.cancelled = False
        self.outcome = None

    def notify(self, _data):
        with self.lock:
            if self.cancelled:
                return
            self.started = True
        try:
            self.outcome = ("ok", self.function())
        except tools.NeedConsent as need:
            self.outcome = ("consent", need)
        except ToolError as error:
            self.outcome = ("error", {"code": error.code, "message": str(error)})
        except Exception as error:
            log("tool failure:\n" + traceback.format_exc())
            self.outcome = ("error", {"code": "office_error",
                                      "message": f"{type(error).__name__}: {uno_message(error)}"})
        finally:
            self.done.set()


_log_lock = threading.Lock()


def log(message):
    try:
        path = socket_path().parent / "agent-bridge.log"
        with _log_lock:
            if path.exists() and path.stat().st_size > 1_000_000:
                path.replace(path.with_suffix(".log.1"))
            with path.open("a") as stream:
                stream.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message.rstrip() + "\n")
    except OSError:
        pass


class Bridge:
    def __init__(self, ctx):
        from .consent import Consent
        self.ctx = ctx
        self.docs = Documents(ctx)
        self.access = Access(*self.read_config())
        self.consent = Consent(self)
        # The access bar's buttons carry this key. Without it, a dev.norvi.agent: URL (a menu item, or a link
        # planted in a document or by an agent) cannot raise access without the user's Yes. Tests may fix it.
        self.key = os.environ.get("NORVI_OFFICE_AGENT_TEST_KEY") or secrets.token_urlsafe(24)
        self.callback = ctx.ServiceManager.createInstanceWithContext("com.sun.star.awt.AsyncCallback", ctx)
        self.recent = []
        self.clients = {}
        self.path = socket_path()
        self.lock_fd = None
        self.server = None
        self.listen()

    # ------------------------------------------------------------ configuration

    def read_config(self):
        mode = os.environ.get("NORVI_OFFICE_AGENT_MODE")
        scripts = os.environ.get("NORVI_OFFICE_AGENT_SCRIPTS")
        try:
            node = self._config(False)
            mode = mode or node.Mode
            scripts = scripts if scripts is not None else node.AllowScripts
        except Exception:
            pass
        mode = mode if mode in ("ask", "allow", "off") else "ask"
        if isinstance(scripts, str):
            scripts = scripts.lower() in ("1", "true", "yes")
        return mode, bool(scripts)

    def _config(self, update):
        provider = self.ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.configuration.ConfigurationProvider", self.ctx)
        service = "com.sun.star.configuration.ConfigurationUpdateAccess" if update else \
            "com.sun.star.configuration.ConfigurationAccess"
        return provider.createInstanceWithArguments(service, (pv("nodepath", CONFIG),))

    def save_config(self):
        try:
            node = self._config(True)
            node.Mode = self.access.mode
            node.AllowScripts = self.access.allow_scripts
            node.commitChanges()
        except Exception:
            log("could not store settings:\n" + traceback.format_exc())

    # ------------------------------------------------------------ socket

    def listen(self):
        folder = private_dir(self.path.parent)
        self.lock_fd = os.open(folder / (self.path.name + ".lock"), os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.lock_fd)
            self.lock_fd = None
            raise RuntimeError("Another Office process already serves the agent bridge")
        try:
            existing = self.path.lstat()
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if not stat.S_ISSOCK(existing.st_mode) or existing.st_uid != os.getuid():
                raise RuntimeError(f"{self.path} is in use by something else")
            self.path.unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.path))
        os.chmod(self.path, 0o600)
        server.listen(16)
        self.server = server
        threading.Thread(target=self.accept, name="norvi-agent-accept", daemon=True).start()
        log(f"listening on {self.path} (mode {self.access.mode})")

    def accept(self):
        while True:
            try:
                connection, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(connection,), name="norvi-agent-client", daemon=True).start()

    def serve(self, connection):
        with connection:
            try:
                pid, uid, _ = cstruct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            except OSError:
                return
            if uid != os.getuid():
                return
            stream = connection.makefile("rb")
            while True:
                try:
                    line = stream.readline(REQUEST_LIMIT + 1)
                except OSError:
                    return
                if not line:
                    return
                if len(line) > REQUEST_LIMIT or not line.endswith(b"\n"):
                    self.send(connection, {"id": None, "ok": False,
                                           "error": {"code": "too_large", "message": "Request too large."}})
                    return
                try:
                    request = json.loads(line)
                except ValueError:
                    self.send(connection, {"id": None, "ok": False,
                                           "error": {"code": "bad_json", "message": "Malformed request."}})
                    continue
                response = self.handle(request, pid)
                if not self.send(connection, response):
                    return

    @staticmethod
    def send(connection, payload):
        try:
            connection.sendall(json.dumps(payload, ensure_ascii=False).encode() + b"\n")
            return True
        except OSError:
            return False

    # ------------------------------------------------------------ requests

    def handle(self, request, pid):
        rid = request.get("id") if isinstance(request, dict) else None
        if not isinstance(request, dict):
            return {"id": rid, "ok": False, "error": {"code": "bad_request", "message": "Request must be an object."}}
        name = request.get("tool")
        args = request.get("args") or {}
        client = str(request.get("client") or "agent")[:60]
        self.clients[pid] = (client, time.time())
        if name == "_hello":
            return {"id": rid, "ok": True, "result": {"bridge": schemas.VERSION, "tools": schemas.TOOL_NAMES,
                                                       "mode": self.access.mode}}
        if name not in schemas.BY_NAME:
            return {"id": rid, "ok": False, "error": {"code": "unknown_tool", "message": f"Unknown tool {name!r}."}}
        timeout = SLOW.get(name, 30)
        # A batch may need consent for several documents in turn; every round waits for a new answer.
        deadline = time.monotonic() + CONSENT_LIMIT
        while time.monotonic() < deadline:
            kind, value = self.on_main(lambda: tools.call(self, name, args, client), timeout)
            if kind == "consent":
                if not value.waiter.wait(CONSENT_WAIT):
                    return {"id": rid, "ok": False, "error": {
                        "code": "consent_pending",
                        "message": "Office is asking the user to allow access to this document (a bar at the top "
                                   "of its window). Tell the user, then retry once they have answered."}}
                continue
            if kind == "ok":
                return {"id": rid, "ok": True, "result": value}
            return {"id": rid, "ok": False, "error": value}
        return {"id": rid, "ok": False, "error": {"code": "consent_pending", "message": "Access is still pending."}}

    def on_main(self, function, timeout):
        call = MainCall(function)
        self.callback.addCallback(call, None)
        if not call.done.wait(timeout):
            with call.lock:
                if not call.started:
                    call.cancelled = True
                    return "error", {"code": "timeout", "message": "Office did not start the request in time (it "
                                                                    "may be showing a dialog). Nothing changed; try "
                                                                    "again."}
            if not call.done.is_set():
                # It is running on Office's main thread and cannot be interrupted; never report it as not done.
                return "error", {"code": "still_running", "message": "Office is still working on this request "
                                                                      "(a long script or render). Its outcome is "
                                                                      "unknown: check the document before retrying."}
        return call.outcome

    def activity(self, entry, name, args, client, seconds, edit):
        if edit:
            self.recent.append((time.time(), client, entry.id, name, args.get("action")))
            del self.recent[:-50]
        if edit and not entry.opened_by_agent:
            self.consent.working(entry, client)

    def close(self):
        try:
            if self.server is not None:
                self.server.close()
            self.path.unlink(missing_ok=True)
        except OSError:
            pass
