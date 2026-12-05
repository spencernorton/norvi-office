"""Office Settings in the real Norvi UI.

The gear opens Office Settings over a document; a display setting changes in the open document at once;
LibreOffice's own dialogs open in Office; raising agent access asks in Office first, lowering it does not;
the gear reopens the last section; and an Office left running with no window restarts for a waiting update.
Captures, and a log of each step with the windows from bottom to top and which has focus, land in the
lab's shots folder.

Usage: scripts/visual_lab.sh scripts/lab_settings.py
LAB_GTK_CSS=/path/to/gtk.css also loads a desktop GTK 4 stylesheet (and the files it imports).
"""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import traceback

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402

import lab  # noqa: E402
from uno_utils import connect  # noqa: E402

APP = "dev.norvi.OfficeSettings"
SETTINGS = lab.STAGE / "share/norvi-office/experimental/settings"
PAGE = lab.LAB / "state/norvi-office/settings.json"
LOG = []


def windows():
    """Ordinary windows and dialogs, bottom to top."""
    return [{key: window[key] for key in ("app", "title", "type", "focus", "frame", "buffer")}
            for window in lab.windows() if window["type"] in (0, 3, 4)]


def note(step, **details):
    shown = windows()
    LOG.append({"step": step, "windows": shown, **details})
    top = shown[-1] if shown else {}
    focus = next((window for window in shown if window["focus"]), {})
    print(f"{step}: top={top.get('app')}/{top.get('title')!r} focus={focus.get('app')}/{focus.get('title')!r}",
          json.dumps(details), flush=True)


def settings_window():
    return next((window for window in lab.windows() if window["app"] == APP and window["type"] == 0), None)


def office():
    record = json.loads((lab.STATE / "running.json").read_text())
    context = connect(record["pipe"], Path(record["profile"]))
    manager = context.ServiceManager
    return (manager.createInstanceWithContext("com.sun.star.frame.Desktop", context),
            manager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", context),
            manager.createInstanceWithContext("com.sun.star.configuration.ConfigurationProvider", context))


def writer_view(desktop):
    frames = desktop.getFrames()
    for index in range(frames.getCount()):
        controller = frames.getByIndex(index).getController()
        if controller is not None and controller.getModel().supportsService("com.sun.star.text.TextDocument"):
            return controller.getViewSettings()
    return None


def accessible_app(names=(APP, "app.py")):
    desktop = Atspi.get_desktop(0)
    for index in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(index)
        if app is not None and app.get_name() in names:
            return app
    return None


def nodes(node, depth=0):
    if node is None or depth > 40:
        return
    yield node
    for index in range(min(node.get_child_count(), 400)):
        yield from nodes(node.get_child_at_index(index), depth + 1)


def control(name, roles=None, app=None):
    """The innermost showing node with this name in Office Settings (a row's own switch before the row)."""
    found = None
    for node in nodes(app or accessible_app()):
        try:
            if node.get_name() == name and node.get_state_set().contains(Atspi.StateType.SHOWING) and \
                    (roles is None or node.get_role() in roles):
                found = node
        except Exception:
            continue
    return found


def press(node, _window=None):
    """A real click at a control's centre. GTK 4 gives coordinates from the visible frame's corner; the
    frame is read now, as a window that has only just appeared has no geometry yet."""
    window = lab.wait(lambda: (lambda found: found if found and found["frame"][2] else None)(settings_window()),
                      "Office Settings has no geometry", 10)
    box = node.get_component_iface().get_extents(Atspi.CoordType.WINDOW)
    x = window["frame"][0] + box.x + box.width // 2
    y = window["frame"][1] + box.y + box.height // 2
    lab.call("Click", x, y)
    return x, y


def gear():
    node = lab.find(Atspi.Role.PUSH_BUTTON, "Settings")
    if node is not None:
        lab.click(node, settle=0.2)
    else:
        lab.call("Click", int(os.environ.get("GEAR_X", "1288")), 55)


def open_settings(page):
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(json.dumps({"page": page}))
    gear()
    window = lab.wait(settings_window, "Office Settings did not open", 30)
    lab.wait(lambda: control(page_title(page)), "Office Settings has no accessible tree", 20)
    time.sleep(1.2)
    return window


def page_title(page):
    return {"writer": "Formatting marks", "advanced": "LibreOffice options", "agents": "Agents set up on this "
            "computer", "general": "You"}[page]


def close_settings():
    window = settings_window()
    if window is None:
        return
    button = control("Close", (Atspi.Role.PUSH_BUTTON, Atspi.Role.BUTTON))
    if button is not None:
        press(button, window)
    try:
        lab.wait(lambda: settings_window() is None, "Office Settings did not close", 6)
    except AssertionError:
        LOG.append({"step": "close button", "error": "the window's Close button did not close it"})
        for process in Path("/proc").iterdir():
            try:
                if process.name.isdecimal() and b"settings/app.py" in (process / "cmdline").read_bytes():
                    os.kill(int(process.name), 15)
            except OSError:
                continue
        lab.wait(lambda: settings_window() is None, "Office Settings did not close", 10)
    time.sleep(0.6)


def step(name, work):
    try:
        work()
    except Exception as error:
        LOG.append({"step": name, "error": f"{type(error).__name__}: {error}"})
        print(f"{name}: FAILED", traceback.format_exc(), flush=True)


def stylesheet():
    css = os.environ.get("LAB_GTK_CSS")
    if not css:
        return
    source = Path(css)
    target = Path(os.environ["XDG_CONFIG_HOME"]) / "gtk-4.0"
    shutil.copy(source, target / "gtk.css")
    for name in re.findall(r'@import url\("([^"/]+)"\)', source.read_text()):
        shutil.copy(source.parent / name, target / name)


def main():
    stylesheet()
    documents = lab.fixtures()
    lab.launch("writer", documents["writer"])
    desktop, helper, _provider = office()
    helper.executeDispatch(desktop.getCurrentFrame(), ".uno:ControlCodes", "", 0, ())
    time.sleep(1)
    lab.capture("settings-writer-marks")

    def display_change():
        window = open_settings("writer")
        note("gear opens Office Settings")
        lab.capture("settings-over-writer")
        view = writer_view(desktop)
        before = view.getPropertyValue("ShowSpaces")
        press(control("Spaces", app=accessible_app()), window)
        time.sleep(1.2)
        after = view.getPropertyValue("ShowSpaces")
        note("Spaces switched", before=before, after=after)
        lab.capture("settings-spaces-switched")
        close_settings()
        lab.capture("settings-document-after")
        note("closed", spaces_shown=view.getPropertyValue("ShowSpaces"))
        window = open_settings("writer")
        press(control("Spaces"), window)
        time.sleep(1.2)
        note("reopened on Writer and switched back", spaces_shown=view.getPropertyValue("ShowSpaces"))
        close_settings()
    step("display change", display_change)

    def agents():
        window = open_settings("agents")
        lab.capture("settings-agents")
        note("agents page", documents=[node.get_name() for node in nodes(accessible_app())
                                       if node.get_name() and "Ember" in node.get_name()][:3])
        press(control("All documents"), window)
        time.sleep(2.5)
        note("raising access asks in Office")
        lab.capture("settings-agents-ask")
        yes = None
        for app_index in range(Atspi.get_desktop(0).get_child_count()):
            app = Atspi.get_desktop(0).get_child_at_index(app_index)
            if app is not None and app.get_name() == "soffice":
                yes = next((node for node in nodes(app) if node.get_role() == Atspi.Role.PUSH_BUTTON
                            and node.get_name() in ("Yes", "_Yes")), yes)
        if yes is not None:
            yes.get_action_iface().do_action(0)
        time.sleep(3)
        note("after Yes", answered=yes is not None)
        lab.capture("settings-agents-after")
        window = settings_window()
        if window is not None:
            press(control("Ask first"), window)
            time.sleep(2.5)
            note("lowering applies at once")
            lab.capture("settings-agents-lowered")
        close_settings()
    step("agents", agents)

    def handover():
        window = open_settings("advanced")
        press(control("All LibreOffice options"), window)
        time.sleep(4)
        note("Office's own options open in Office")
        lab.capture("settings-handover-options")
        lab.call("Escape")
        time.sleep(1.5)
        note("after the options dialog closes")
    step("hand over", handover)

    def idle_restart():
        record = json.loads((lab.STATE / "running.json").read_text())
        open_settings("general")  # left open: it must close when its Office restarts
        frames = desktop.getFrames()
        for index in reversed(range(frames.getCount())):
            frames.getByIndex(index).close(True)
        time.sleep(3)
        alive = Path(f"/proc/{record['office_group']}").exists()
        note("last window closed", office_still_running=alive)
        ready = lab.STATE / "profile-ready.json"
        marker = json.loads(ready.read_text())
        marker["presentation_revision"] = "an older presentation"
        ready.write_text(json.dumps(marker) + "\n")
        lab.launch("writer")
        after = json.loads((lab.STATE / "running.json").read_text())
        note("launch with an update waiting", restarted=after["office_group"] != record["office_group"],
             refreshed=json.loads(ready.read_text())["presentation_revision"] != "an older presentation",
             settings_closed_with_old_office=lab.wait(lambda: settings_window() is None, "Office Settings "
                                                      "stayed open on the old Office", 15))
        lab.capture("settings-relaunched")
    step("idle restart", idle_restart)

    (lab.SHOTS / "settings-steps.json").write_text(json.dumps(LOG, indent=1) + "\n")
    lab.stop()
    failed = [entry["step"] for entry in LOG if "error" in entry]
    if failed:
        sys.exit("Failed steps: " + ", ".join(failed))


if __name__ == "__main__":
    main()
