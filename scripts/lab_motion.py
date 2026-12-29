"""Measure motion in the private visual lab.

Usage: LAB_MOTION=1 LAB_ANIMATIONS=true scripts/visual_lab.sh scripts/lab_motion.py popup [app]
       scripts/visual_lab.sh scripts/lab_motion.py scroll [app]

popup   open each ribbon dropdown and the header menu while the shell records every
        popup's opacity and offset on each frame; writes <name>-trace.json and, with
        GNOME_SHELL_SLOWDOWN_FACTOR set, a still sequence per popup.
scroll  send wheel notches over the document and record the scroll position.
"""
import json
import os
import sys
import time

import lab
import numpy
from gi.repository import GdkPixbuf

# Ribbon and header controls of a maximised 1440 px Calc window, relative to its frame.
POPUPS = (("menu", 1249, 23), ("number", 797, 110), ("font", 347, 110), ("borders", 283, 147))


def popup_windows():
    return [item for item in lab.windows() if item["type"] != 0]


def popup(name, x, y, frames):
    left, top = lab.office_windows()[0]["frame"][:2]
    lab.call("TraceStart")
    lab.call("Click", left + x, top + y)
    shots = []
    started = time.monotonic()
    for index in range(frames):
        lab.capture(f"{name}-seq-{chr(97 + index)}")
        shots.append(round(time.monotonic() - started, 2))
    time.sleep(0.4)  # the click itself lands after 75 ms: an earlier Escape would come before the popup
    kinds = [(item["type"], item["app"], item["parent"], item["frame"]) for item in popup_windows()]
    if not kinds:
        raise AssertionError(f"{name}: no popup opened; the positions are those of a maximised 1440 px window")
    lab.call("Escape")
    time.sleep(0.8)
    trace = json.loads(lab.call("TraceStop")[0])
    (lab.SHOTS / f"{name}-trace.json").write_text(json.dumps({"windows": kinds, "frames": trace}))
    return kinds, trace, shots


def gray(path, box):
    """The document area of a capture as a float grayscale array."""
    image = GdkPixbuf.Pixbuf.new_from_file(str(path))
    left, top, width, height = box
    sub = image.new_subpixbuf(left, top, width, height).copy()
    channels, stride = sub.get_n_channels(), sub.get_rowstride()
    data = numpy.frombuffer(sub.get_pixels(), dtype=numpy.uint8)[:stride * height]
    data = numpy.pad(data, (0, stride * height - data.size))  # the last row has no padding
    pixels = data.reshape(height, stride)[:, :width * channels].reshape(height, width, channels)
    return pixels[:, :, :3].astype(float).mean(axis=2)


def shift_between(before, after, limit=500):
    """Vertical pixels the content moved down (negative: up), by minimum difference."""
    best, best_error = 0, None
    for shift in range(-limit, limit + 1):
        a = before[max(0, shift):before.shape[0] + min(0, shift)]
        b = after[max(0, -shift):after.shape[0] + min(0, -shift)]
        if a.shape[0] < 80:
            continue
        error = numpy.abs(a[:, ::3] - b[:, ::3]).mean()
        if best_error is None or error < best_error:
            best, best_error = shift, error
    return best


def document_box(app):
    print("locating document", flush=True)
    window = lab.office_windows()[0]
    left, top = window["frame"][:2]
    from gi.repository import Atspi
    node = (lab.find(Atspi.Role.DOCUMENT_SPREADSHEET) or lab.find(Atspi.Role.DOCUMENT_TEXT)
            or lab.find(Atspi.Role.DOCUMENT_PRESENTATION))
    box = node.get_component_iface().get_extents(Atspi.CoordType.WINDOW)
    print("document at", box.x, box.y, box.width, box.height, flush=True)
    return box.x, box.y, box.width, box.height, left, top


def touchpad(app):
    """Does LibreOffice scroll for continuous (touchpad) events at all, and in what steps?"""
    x, y, w, h, left, top = document_box(app)
    area = (x + 10, y + 10, min(w - 40, 700), h - 30)
    base = gray(lab.capture("pad-first"), (area[0] + left, area[1] + top, area[2], area[3]))
    lab.call("Touchpad", left + x + w // 2, top + y + h // 2, 3.0, 20, 40)
    series = []
    started = time.monotonic()
    while time.monotonic() - started < 2.5:
        shot = lab.capture("pad-frame")
        series.append((round(time.monotonic() - started, 2),
                       shift_between(base, gray(shot, (area[0] + left, area[1] + top, area[2], area[3])))))
    print("touchpad", app, series, flush=True)


def wheel(app, count, interval, observe, direction="down"):
    """Send wheel clicks over the document and sample the picture for observe seconds."""
    x, y, w, h, left, top = document_box(app)
    area = (x + 10, y + 10, min(w - 40, 700), h - 30)
    first = lab.capture("scroll-first")
    base = gray(first, (area[0] + left, area[1] + top, area[2], area[3]))
    lab.call("Wheel", left + x + w // 2, top + y + h // 2, f"'{direction}'", count, interval)
    started = time.monotonic()
    series = []
    while time.monotonic() - started < observe:
        shot = lab.capture("scroll-frame")
        at = time.monotonic() - started
        series.append((round(at, 2), shift_between(base, gray(shot, (area[0] + left, area[1] + top, area[2], area[3])))))
    return series


def scroll(app):
    mode = os.environ.get("NORVI_OFFICE_SMOOTH_SCROLL", "1")
    duration = int(os.environ.get("NORVI_OFFICE_SCROLL_MS", "180"))
    results = {"app": app, "smooth": mode, "duration_ms": duration}
    results["one_click"] = wheel(app, 1, 200, duration / 1000 + 1.2)
    time.sleep(1)
    results["five_clicks"] = wheel(app, 5, 120, duration / 1000 + 1.8)
    (lab.SHOTS / f"scroll-{app}-{mode}.json").write_text(json.dumps(results))
    print(json.dumps(results))


def stitch(app="writer", notches=4):
    """Capture a tall strip of a real document by scrolling with smoothing off."""
    x, y, w, h, left, top = document_box(app)
    area = (left + x, top + y, min(w, 1100), h)
    first = lab.capture("page-a")
    strip = gray(first, area)
    pages = [GdkPixbuf.Pixbuf.new_from_file(str(first)).new_subpixbuf(*area)]
    shifts = []
    previous = strip
    for index in range(notches):
        lab.call("Wheel", left + x + w // 2, top + y + h // 2, "'down'", 1, 200)
        time.sleep(1.5)
        shot = lab.capture(f"page-{chr(98 + index)}")
        current = gray(shot, area)
        shifts.append(shift_between(previous, current, 400))
        pages.append(GdkPixbuf.Pixbuf.new_from_file(str(shot)).new_subpixbuf(*area))
        previous = current
    (lab.SHOTS / "page-shifts.json").write_text(json.dumps({"area": area, "shifts": shifts}))
    print("notch shifts (px, negative = content moved up):", shifts)


def prompt():
    """Run the startup prompt against a throwaway profile and sample it until Office is up."""
    import subprocess
    profile = lab.LAB / "prompt-profile"
    command = [sys.executable, str(lab.STAGE / "share/norvi-office/startup/launch.py"),
               "--profile", str(profile), "--app", "writer"]
    runner = subprocess.Popen(command, start_new_session=True)
    started = time.monotonic()
    rows, index, done_at = [], 0, None
    try:
        while time.monotonic() - started < 120:
            shot = lab.capture(f"prompt-{chr(97 + index % 26)}{chr(97 + index // 26)}")
            kinds = [(item["type"], item["app"]) for item in lab.windows()]
            office = any(item["type"] == 0 and (item["app"] or "").startswith("libreoffice") for item in lab.windows())
            card = gray(shot, (520, 390, 400, 120))
            rows.append((round(time.monotonic() - started, 2), round(float((card > 200).mean()), 4), kinds))
            index += 1
            if office and done_at is None:
                done_at = time.monotonic()
            if done_at and time.monotonic() - done_at > 2.0:
                break
    finally:
        subprocess.run(["pkill", "-f", f"UserInstallation=.*{profile.name}"], check=False)
        runner.terminate()
    (lab.SHOTS / "prompt-series.json").write_text(json.dumps(rows))
    for row in rows:
        print(row)


def pixel(path, x, y, width=1, height=1):
    """Mean colour of a small rectangle of a capture."""
    area = gray_rgb(path, (x, y, width, height))
    return tuple(round(float(value), 1) for value in area.reshape(-1, 3).mean(axis=0))


def gray_rgb(path, box):
    image = GdkPixbuf.Pixbuf.new_from_file(str(path))
    left, top, width, height = box
    sub = image.new_subpixbuf(left, top, width, height).copy()
    channels, stride = sub.get_n_channels(), sub.get_rowstride()
    data = numpy.frombuffer(sub.get_pixels(), dtype=numpy.uint8)[:stride * height]
    data = numpy.pad(data, (0, stride * height - data.size))
    return data.reshape(height, stride)[:, :width * channels].reshape(height, width, channels)[:, :, :3].astype(float)


def dialog_button(name):
    """Screen rectangle of a push button in the dialog LibreOffice has open."""
    from gi.repository import Atspi
    desktop = Atspi.get_desktop(0)
    for index in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(index)
        if app is None or app.get_name() != "soffice":
            continue
        for child in range(app.get_child_count()):
            node = app.get_child_at_index(child)
            if node is not None and node.get_role() == Atspi.Role.DIALOG:
                for item in lab.walk(node):
                    if item.get_role() == Atspi.Role.PUSH_BUTTON and item.get_name() == name:
                        box = item.get_component_iface().get_extents(Atspi.CoordType.SCREEN)
                        return box.x, box.y, box.width, box.height
    return None


def hover(app="calc"):
    """Open a dialog, then hover and leave one of its buttons, sampling its fill on every capture."""
    import lab_states
    lab.call("TraceStart")
    lab_states.dispatch(".uno:FormatCellDialog", settle=0.1)
    series = []
    started = time.monotonic()
    while time.monotonic() - started < 1.6:
        lab.capture("dialog-open")
        series.append(round(time.monotonic() - started, 2))
    trace = json.loads(lab.call("TraceStop")[0])
    shown = [(t, [(r[0], r[1], r[2], r[4], r[6]) for r in rows]) for t, rows in trace if rows]
    print("dialog windows per frame", shown[:14], flush=True)
    # Accessibility reports window-relative extents under Wayland, so use the capture's own
    # coordinates for the Cancel button of Format Cells in a maximised 1440 x 900 lab screen.
    x, y, w, h = 1005, 716, 85, 34
    box = (x, y, w, h)
    print("cancel button", box, flush=True)
    spot = (x + 4, y + 4, w - 8, 6)
    lab.call("Move", 5, 5)
    time.sleep(0.8)
    rest = pixel(lab.capture("hover-rest"), *spot)
    for label, target in (("enter", (x + w // 2, y + h // 2)), ("leave", (5, 5))):
        lab.call("Move", *target)
        started = time.monotonic()
        values = []
        while time.monotonic() - started < 0.7:
            shot = lab.capture(f"hover-{label}-{chr(97 + len(values))}")
            values.append((round(time.monotonic() - started, 3), pixel(shot, *spot)))
        print("hover", label, "rest", rest, values, flush=True)
        (lab.SHOTS / f"hover-{label}.json").write_text(json.dumps(values))
    lab.call("Escape")


def decks(app="calc"):
    """Each sidebar deck in turn, for the mock-up's deck switch."""
    import lab_states
    for name in ("Property", "StyleList", "Navigator", "Gallery"):
        lab_states.dispatch(f".uno:SidebarDeck.{name}Deck", settle=2.5)
        lab.capture(f"deck-{name.lower()}")


def main(arguments):
    mode = arguments[0]
    apps = arguments[1:] or ["calc"]
    if mode == "popup":
        apps = apps[:1]
    if mode == "prompt":
        prompt()
        return
    if mode == "assets":
        # Real captures for the Motion lab mock-up: every module, its ribbon tabs, the popups,
        # a dialog, the side panel, a tall document strip and the startup prompt.
        import lab_states
        import lab_tour
        lab_tour.main(["calc", "writer", "--tabs"])
        lab_states.main()
        os.environ["NORVI_OFFICE_SMOOTH_SCROLL"] = "0"
        lab.launch("writer", lab.fixtures()["writer"])
        try:
            stitch("writer", 5)
        finally:
            lab.stop()
        prompt()
        return
    for app in apps:
        if app.isdigit():
            continue
        document = lab.fixtures()[app]
        try:
            lab.launch(app, document)
            print("launched", app, flush=True)
            if mode == "popup":
                frames = int(arguments[2]) if len(arguments) > 2 else 0
                for name, x, y in POPUPS:
                    kinds, trace, shots = popup(name, x, y, frames)
                    moving = [(t, row) for t, row in trace if row]
                    print(name, "windows", kinds)
                    print(name, "frames with popups", len(moving), "span ms",
                          (moving[-1][0] - moving[0][0]) if moving else None)
            elif mode == "decks":
                decks(app)
            elif mode == "hover":
                hover(app)
            elif mode == "pad":
                touchpad(app)
            elif mode == "scroll":
                scroll(app)
            elif mode == "stitch":
                stitch(app)
        finally:
            lab.stop()


if __name__ == "__main__":
    main(sys.argv[1:])
