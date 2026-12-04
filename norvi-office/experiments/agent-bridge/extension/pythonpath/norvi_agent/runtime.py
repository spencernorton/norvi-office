"""Process-wide bridge lifecycle and the menu/infobar commands (dev.norvi.agent:…)."""
import hmac
import threading
import traceback
from urllib.parse import parse_qs, urlsplit

from . import schemas

bridge = None
failure = None
_lock = threading.Lock()


def start(ctx):
    global bridge, failure
    with _lock:
        if bridge is None and failure is None:
            try:
                from .server import Bridge
                bridge = Bridge(ctx)
            except Exception as error:
                failure = str(error) or type(error).__name__
                try:
                    from .server import log
                    log("bridge did not start: " + traceback.format_exc())
                except Exception:
                    pass
    return bridge


def message(frame, text, title="Agent Access"):
    try:
        window = frame.getContainerWindow()
        box = window.getToolkit().createMessageBox(window, uno_enum_info(), 1, title, text)
        box.execute()
        box.dispose()
    except Exception:
        pass


def uno_enum_info():
    import uno
    return uno.Enum("com.sun.star.awt.MessageBoxType", "INFOBOX")


def status_text(active):
    if active is None:
        return f"The agent bridge is not running: {failure or 'unknown reason'}."
    access = active.access
    lines = [f"Norvi Office agent bridge {schemas.VERSION}",
             f"Access: {access.mode}" + (" (all documents allowed this session)" if access.allow_all else ""),
             f"Agent scripts: {'allowed' if access.allow_scripts else 'off'}",
             f"Socket: {active.path}", ""]
    for entry in active.docs.all():
        level = "edit (opened by an agent)" if entry.opened_by_agent else (access.level(entry.id) or "ask")
        lines.append(f"{entry.id} {entry.model.getTitle()}: {level}")
    if active.recent:
        lines.append("")
        lines.append("Recent agent edits:")
        for when, client, doc, name, action in active.recent[-8:]:
            lines.append(f"  {client} · {doc} · {name}" + (f" {action}" if action else ""))
    lines += ["", "Connect an agent with the MCP server: norvi-office-mcp (see norvi-office-mcp --help)."]
    return "\n".join(lines)


LEVELS = ("edit", "read", "all", "deny", "revoke")
YES = 2  # com.sun.star.awt.MessageBoxResults.YES


def confirm(frame, text, title="Agent Access"):
    """The user's Yes. Defaults to No, and anything that cannot ask (no window, headless) counts as No."""
    import uno
    try:
        window = frame.getContainerWindow()
        # BUTTONS_YES_NO with DEFAULT_BUTTON_NO.
        box = window.getToolkit().createMessageBox(
            window, uno.Enum("com.sun.star.awt.MessageBoxType", "QUERYBOX"), 3 | 0x50000, title, text)
        answer = box.execute()
        box.dispose()
        return answer == YES
    except Exception:
        return False


def command(ctx, frame, url, quiet=False):
    """Run a dev.norvi.agent: command from a menu, the ribbon or an access bar.

    Anything that can dispatch a URL can reach this handler: a menu item, but also a hyperlink or form
    button in a document, or an agent following a link. So nothing here raises access on its own. The
    access bar's buttons carry the session key; any other request to raise access needs the user's Yes.
    Lowering access (deny, stop, ask, off, scripts off) always works at once. `quiet` skips the notes that
    follow a change (the ribbon shows the new state itself), never a question.
    """
    active = start(ctx)
    parts = urlsplit(url)
    action = parts.path
    query = {key: values[0] for key, values in parse_qs(parts.query).items()}
    if active is None:
        message(frame, status_text(None))
        return
    from_bar = hmac.compare_digest(query.get("key", ""), active.key)
    entry = None
    if query.get("doc"):
        for candidate in active.docs.all():
            if candidate.id == query["doc"]:
                entry = candidate
    elif frame is not None:
        try:
            entry = active.docs.entry(frame.getController().getModel())
        except Exception:
            entry = None
    if action == "grant":
        level = query.get("level", "edit")
        if level not in LEVELS or (entry is None and level != "all"):
            return
        if level in ("edit", "read", "all") and not from_bar:
            title = entry.model.getTitle() if entry else ""
            question = {"edit": f"Let agents edit \u201c{title}\u201d? Their edits appear as they make them, and "
                                "Ctrl+Z undoes each step.",
                        "read": f"Let agents read \u201c{title}\u201d?",
                        "all": "Let agents edit every open document until Office closes?"}[level]
            if not confirm(frame, question):
                return
        active.access.decide(entry.id if entry else None, level)
        active.consent.decided(entry, level)
    elif action == "mode":
        value = query.get("value", "ask")
        if value not in ("ask", "allow", "off"):
            return
        if value == "allow" and active.access.mode != "allow" and not confirm(
                frame, "Let agents work on every open document without asking? They will not ask again, "
                       "even after Office restarts. Ctrl+Z still undoes each step."):
            return
        # Leaving Off restores what was allowed before it, so it is a raise too.
        if value == "ask" and active.access.mode == "off" and not confirm(
                frame, "Turn agent access back on? Agents will ask before working on a document, and documents "
                       "you allowed earlier in this session are allowed again."):
            return
        active.access.mode = value
        if value != "allow":
            active.access.allow_all = False
        active.save_config()
        if value != "allow" and not quiet:
            message(frame, {"ask": "Agents will ask before working on each document.",
                            "off": "Agent access is off."}[value])
    elif action == "scripts":
        if not active.access.allow_scripts and not confirm(
                frame, "Let agents run Python inside Office? A script can do anything you can: read and change "
                       "your files and run programs. Turn this on only for agents you trust."):
            return
        active.access.allow_scripts = not active.access.allow_scripts
        active.save_config()
        if not active.access.allow_scripts and not quiet:
            message(frame, "Agent scripts are off.")
    elif action == "status":
        message(frame, status_text(active))
