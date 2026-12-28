"""Check in the private visual lab that sheet text is readable and that Save As names the file.

Opens a workbook with a web link and unformatted text, then uses Save As with the
mouse, clicks into the file list and types. The letters must reach the Name field.

Usage: scripts/visual_lab.sh scripts/lab_save.py
"""
import json
from pathlib import Path
import time

import lab  # selects the library versions the next import uses

from gi.repository import Atspi, GdkPixbuf

FILE_TAB, SAVE_ARROW, SAVE_AS = (52, 66), (301, 128), (330, 175)  # relative to a maximised 1440 px window


def office():
    record = json.loads((lab.STATE / "running.json").read_text())
    return lab.connect(record["pipe"], Path(record["profile"]))


def workbook(path):
    """An Excel workbook as another program writes it: no text colour, one web link."""
    import uno
    from com.sun.star.beans import PropertyValue
    context = office()
    desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
    document = desktop.CurrentComponent
    sheet = document.Sheets.getByIndex(0)
    link = document.createInstance("com.sun.star.text.TextField.URL")
    link.URL, link.Representation = "https://example.com/item", "Example link"
    cell = sheet.getCellRangeByName("B3")
    cell.insertTextContent(cell.createTextCursor(), link, False)
    sheet.getCellRangeByName("B5").String = "Automatic text"
    sheet.getCellRangeByName("B5").CharColor = -1
    sheet.getCellRangeByName("B7").CharColor = -1
    kind = PropertyValue()
    kind.Name, kind.Value = "FilterName", "Calc MS Excel 2007 XML"
    document.storeToURL(uno.systemPathToFileUrl(str(path)), (kind,))
    document.setModified(False)


def contrast(path, box):
    """The strongest contrast of any pixel in a box of the sheet against the sheet's white."""
    image = GdkPixbuf.Pixbuf.new_from_file(str(path))
    pixels, stride, channels = image.get_pixels(), image.get_rowstride(), image.get_n_channels()
    darkest = 1.0
    for y in range(box[1], box[1] + box[3]):
        for x in range(box[0], box[0] + box[2]):
            channel = [value / 255 for value in pixels[y * stride + x * channels:][:3]]
            linear = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in channel]
            darkest = min(darkest, 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2])
    return round(1.05 / (darkest + 0.05), 1)


def type_text(text):
    for letter in text:
        lab.call("Key", letter)
        time.sleep(0.1)


def chooser():
    desktop = Atspi.get_desktop(0)
    for index in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(index)
        if app is None or app.get_name() != "soffice":
            continue
        for child in range(app.get_child_count()):
            node = app.get_child_at_index(child)
            if node is not None and node.get_role() == Atspi.Role.FILE_CHOOSER:
                return node
    return None


def fields():
    """The dialog's visible text fields, as (name, text, focused)."""
    found = []
    for node in lab.walk(chooser(), limit=24):
        if node.get_role() in (Atspi.Role.TEXT, Atspi.Role.ENTRY):
            states = node.get_state_set()
            if states.contains(Atspi.StateType.SHOWING):
                found.append((node.get_name(), Atspi.Text.get_text(node.get_text_iface(), 0, -1),
                              states.contains(Atspi.StateType.FOCUSED)))
    return found


def main():
    sample = lab.LAB / "sample.xlsx"
    try:
        lab.launch("calc")
        workbook(sample)
    finally:
        lab.stop()
    try:
        lab.launch("calc", str(sample))
        left, top = lab.office_windows()[0]["frame"][:2]
        # Type into B7, which has the automatic colour, and look at it while the cell is still open.
        lab.click(left + 160, top + 346)
        type_text("typed")
        picture = lab.capture("sheet-text")
        rows = {"link": 278, "automatic": 310, "typing": 342}
        found = {name: contrast(picture, (left + 122, top + y, 70, 11)) for name, y in rows.items()}
        print("contrast with the sheet:", found)
        lab.call("Escape")
        for x, y in (FILE_TAB, SAVE_ARROW, SAVE_AS):
            lab.click(left + x, top + y, settle=1.2)
        lab.wait(chooser, "Save As did not open", 10)
        time.sleep(1)
        print("opened:", fields())
        lab.click(700, 700)  # the empty part of the file list
        type_text("report")
        time.sleep(0.6)
        lab.capture("save-typed")
        after = fields()
        print("typed after a click in the list:", after)
        lab.call("Escape")
        time.sleep(0.6)
        lab.call("Escape")
        time.sleep(0.6)
    finally:
        lab.stop()
    if min(found.values()) < 4.5:
        raise AssertionError(f"Text on the sheet is hard to read: {found}")
    if not any(text.startswith("report") and focused for _name, text, focused in after) or \
            any(name == "Search" for name, _text, _focused in after):
        raise AssertionError(f"Typing did not reach the Name field: {after}")


if __name__ == "__main__":
    main()
