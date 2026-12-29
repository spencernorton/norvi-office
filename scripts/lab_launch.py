"""Time how long Office takes to open, in the private lab.

Each round starts the launcher the way the menu entry does (prompt included) and records, from that moment:
prompt   the startup prompt is on screen (gone: it has left again)
exec     the launcher has started the engine
window   the document window is on screen
ready    the engine's main thread is done: it stays quiet for 0.7 s from here (it also pauses during the start)
A `cold` round starts the suite; a `warm` one opens a second document in the running suite. LAB_LAUNCH_STOCK=1
adds the plain engine with a fresh profile and none of our parts, which is the floor.

Usage: scripts/visual_lab.sh scripts/lab_launch.py [rounds] [app ...]
"""
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess
import sys
import time

from gi.repository import Gio, GLib

import lab

BUS = Gio.bus_get_sync(Gio.BusType.SESSION, None)
TICKS = os.sysconf("SC_CLK_TCK")


def windows():
    reply = BUS.call_sync("org.gnome.Shell", "/dev/norvi/OfficeTest", "dev.norvi.OfficeTest", "Windows",
                          None, None, Gio.DBusCallFlags.NONE, 5000, None)
    return json.loads(reply.unpack()[0])


def engine():
    """The lab's soffice.bin, or None."""
    for process in Path("/proc").iterdir():
        if process.name.isdecimal():
            try:
                if (process / "comm").read_text().strip() == "soffice.bin" and \
                        str(lab.LAB).encode() in (process / "cmdline").read_bytes():
                    return int(process.name)
            except OSError:
                continue
    return None


def main_ticks(pid):
    fields = Path(f"/proc/{pid}/task/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def watch(command, known, env=None):
    """Run one launch and return the milliseconds to each mark."""
    marks = {}
    started = time.monotonic()
    runner = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True)

    def mark(name):
        marks.setdefault(name, round((time.monotonic() - started) * 1000))
    pid = None
    samples = []
    while True:
        rows = windows()
        if time.monotonic() - started > 20:
            lab.capture("no-window")
            raise AssertionError(f"Office did not settle: {marks}, windows {[(r['title'], r['type']) for r in rows]}")
        if any(row["title"] == "office" for row in rows):
            mark("prompt")
        elif "prompt" in marks:
            mark("gone")
        if pid is None or not Path(f"/proc/{pid}").exists():  # a fresh profile makes the engine restart once
            pid = engine()
        if pid:
            mark("exec")
        if len([row for row in rows if row["type"] == 0 and (row["app"] or "").startswith("libreoffice")]) > known:
            mark("window")
            if pid is None:
                continue
            now = time.monotonic()
            samples.append((now, main_ticks(pid)))
            # Busy: two or more ticks (20 ms) of work within 100 ms; the header's own polling stays below that.
            while samples[0][0] < now - .1:
                samples.pop(0)
            if len(samples) < 2 or samples[-1][1] - samples[0][1] >= 2:
                marks.update(ready=round((now - started) * 1000), cpu=round(samples[-1][1] / TICKS * 1000))
            elif now - started - marks["ready"] / 1000 > (.7 if "prompt" not in marks or "gone" in marks else 3):
                break  # without a "gone" mark, the prompt is still open
        time.sleep(.005)
    return marks, runner


def stock(app, document):
    profile = lab.LAB / "stock-profile"
    env = {key: value for key, value in os.environ.items() if not key.startswith("NORVI_")}
    env.update(SAL_USE_VCLPLUGIN="gtk3", GDK_BACKEND="wayland")
    marks, runner = watch(["soffice", "--nologo", "--norestore", "-env:UserInstallation=" + profile.as_uri(),
                           "--" + app, document], 0, env)
    os.killpg(runner.pid, signal.SIGTERM)
    runner.wait(20)
    lab.wait(lambda: engine() is None and not lab.office_windows(), "The plain engine did not close")
    return marks


def main(arguments):
    rounds = int(arguments.pop(0)) if arguments and arguments[0].isdecimal() else 5
    begun = time.monotonic()

    def step(name):
        print(f"{time.monotonic() - begun:6.1f} s  {name}", flush=True)
    documents = lab.fixtures()
    step("documents made")
    results = {}
    for app in arguments or ["calc", "writer"]:
        document = documents[app]
        command = [sys.executable, str(lab.LAUNCH), "--desktop", "--app", app, "--", document]
        lab.launch(app, document)  # creates the profile; not measured
        lab.stop()
        if os.environ.get("LAB_LAUNCH_STOCK") == "1":
            step(f"stock {stock(app, document)}")
        step(f"{app} profiles made")
        second = document.replace(Path(document).stem, Path(document).stem + "-second")
        Path(second).write_bytes(Path(document).read_bytes())
        for _ in range(rounds):
            marks, _runner = watch(command, 0)
            results.setdefault(f"{app} cold", []).append(marks)
            step(f"cold {marks}")
            time.sleep(1.5)
            marks, _runner = watch([*command[:-1], second], 1)
            results.setdefault(f"{app} warm", []).append(marks)
            step(f"warm {marks}")
            time.sleep(1)
            lab.stop()
            if os.environ.get("LAB_LAUNCH_STOCK") == "1":
                results.setdefault(f"{app} stock", []).append(stock(app, document))
    (lab.SHOTS / "launch.json").write_text(json.dumps(results, indent=1) + "\n")
    for name, rows in results.items():
        print(f"{name:13}", *(f"{key} {statistics.median(values)}" for key in ("prompt", "exec", "window", "gone", "ready", "cpu")
                              if (values := [row[key] for row in rows if row.get(key) is not None])), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
