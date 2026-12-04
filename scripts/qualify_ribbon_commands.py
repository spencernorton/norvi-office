#!/usr/bin/env python3
"""Writer's style buttons against real Writer, from the extracted candidate.

Installs the candidate's design pack in a disposable profile, then sends the commands the ribbon's style
buttons send and reads the state they report: a click applies the style as one undo step, the button for
the cursor's style reports pressed, and a second click on a character style removes it. (A URL no handler
takes still gets the frame's generic document loader, so unknown names are covered by tests/test_ribbon.py.)
"""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import uno
import unohelper
from com.sun.star.beans import PropertyValue
from com.sun.star.frame import XStatusListener
from com.sun.star.text.ControlCharacter import PARAGRAPH_BREAK

PROTOCOL = "dev.norvi.ribbon:"


def expect(condition, message):
    if not condition:
        raise SystemExit("FAIL: " + str(message))


def pv(name, value):
    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


class Listener(unohelper.Base, XStatusListener):
    def __init__(self):
        self.state = {}

    def statusChanged(self, event):
        self.state[event.FeatureURL.Complete] = (event.IsEnabled, event.State)

    def disposing(self, _source):
        pass


def wait_for(check, message, seconds=8):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if check():
            return
        time.sleep(0.1)
    expect(check(), message)


def main():
    payload = Path(sys.argv[1]).resolve()
    design = payload / "usr/share/norvi-office/extensions/NorviDesign.oxt"
    work = Path(tempfile.mkdtemp(prefix="office-ribbon-"))
    profile = work / "profile"
    office = None
    # Headless Office draws nothing; a VCL plugin forced for the desktop checks would need a display.
    environment = {key: value for key, value in os.environ.items() if key not in ("SAL_USE_VCLPLUGIN", "GDK_BACKEND")}
    try:
        subprocess.run(["unopkg", "add", "-env:UserInstallation=" + profile.as_uri(), str(design)],
                       check=True, stdout=subprocess.DEVNULL, timeout=180, env=environment)
        pipe = "norvi_ribbon_" + work.name.replace("-", "_").replace(".", "_")
        office = subprocess.Popen(["soffice", "--headless", "--norestore", "--nologo",
                                   "-env:UserInstallation=" + profile.as_uri(), f"--accept=pipe,name={pipe};urp;"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                  env=environment)
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        context = None
        for _ in range(480):
            try:
                context = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
                break
            except Exception:
                expect(office.poll() is None, f"Office exited ({office.returncode})")
                time.sleep(0.25)
        expect(context is not None, "Office did not start")
        manager = context.ServiceManager
        desktop = manager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        doc = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, (pv("Hidden", False),))
        text = doc.Text
        cursor = text.createTextCursor()
        for index, (style, line) in enumerate((("Heading 1", "A heading"), ("Text body", "Body text with a word"))):
            if index:
                text.insertControlCharacter(cursor, PARAGRAPH_BREAK, False)
            text.insertString(cursor, line, False)
            cursor.setPropertyValue("ParaStyleName", style)
        paragraphs = []
        items = text.createEnumeration()
        while items.hasMoreElements():
            paragraphs.append(items.nextElement())
        controller = doc.getCurrentController()
        frame = controller.getFrame()
        transformer = manager.createInstanceWithContext("com.sun.star.util.URLTransformer", context)
        helper = manager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", context)

        def parsed(command):
            url = uno.createUnoStruct("com.sun.star.util.URL")
            url.Complete = command
            return transformer.parseStrict(url)[1]

        listener = Listener()
        bound = []
        for path in ("Heading1", "Heading2", "BodyText", "Emphasis", "GetExtensions"):
            url = parsed(PROTOCOL + path)
            dispatch = frame.queryDispatch(url, "", 0)
            expect(dispatch is not None, f"{path} has a handler")
            dispatch.addStatusListener(listener, url)
            bound.append((dispatch, url))

        def state(path):
            return listener.state.get(PROTOCOL + path, (None, None))

        expect(state("GetExtensions")[0] is True, "Get more is available")
        controller.select(paragraphs[0].getStart())
        wait_for(lambda: state("Heading1") == (True, True) and state("Heading2") == (True, False),
                 f"the heading's button is pressed: {listener.state}")
        controller.select(paragraphs[1].getStart())
        wait_for(lambda: state("BodyText") == (True, True) and state("Heading1") == (True, False),
                 f"the body text button is pressed: {listener.state}")
        helper.executeDispatch(frame, PROTOCOL + "Heading2", "", 0, ())
        expect(paragraphs[1].getPropertyValue("ParaStyleName") == "Heading 2", "a click applies the style")
        wait_for(lambda: state("Heading2") == (True, True), f"the applied style's button is pressed: {listener.state}")
        doc.getUndoManager().undo()
        expect(paragraphs[1].getPropertyValue("ParaStyleName") == "Text body", "one undo step removes it")
        search = doc.createSearchDescriptor()
        search.SearchString = "word"
        word = doc.findFirst(search)
        controller.select(word)
        helper.executeDispatch(frame, PROTOCOL + "Emphasis", "", 0, ())
        expect(word.getPropertyValue("CharStyleName") == "Emphasis", "a click applies the character style")
        wait_for(lambda: state("Emphasis") == (True, True), f"the character style's button is pressed: {listener.state}")
        helper.executeDispatch(frame, PROTOCOL + "Emphasis", "", 0, ())
        expect(word.getPropertyValue("CharStyleName") != "Emphasis", "a second click removes the character style")
        wait_for(lambda: state("Emphasis") == (True, False), f"the button is released: {listener.state}")
        for dispatch, url in bound:
            dispatch.removeStatusListener(listener, url)
        doc.setModified(False)
        doc.close(True)
        try:
            desktop.terminate()
        except Exception:
            pass
        print("Ribbon style commands passed", flush=True)
    finally:
        if office is not None:
            try:
                office.wait(20)
            except subprocess.TimeoutExpired:
                # soffice starts soffice.bin as its child; killing only the wrapper would leave Office running.
                os.killpg(office.pid, signal.SIGKILL)
                office.wait(10)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
