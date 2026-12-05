"""Measure how smoothly an Office window follows a drag-resize, in the private lab.

A burst of resizes at 60 Hz walks the window's width up and down, as dragging its edge does. After each step
the scene records the width Office has actually presented, so it can count how many sizes Office managed to
show, how far it lagged behind the edge, and how long it took to catch up once the edge stopped. It also
records the Office main thread's CPU time, the header's geometry receipts written, and the geometry calls
made to the Shell. Configurations: Norvi Office as launched, the same without the geometry relay, and stock
LibreOffice without the Norvi header (LAB_RESIZE_STOCK=1).

Usage: scripts/visual_lab.sh scripts/lab_resize.py
Accessibility starts off, as on a desktop without a screen reader; LAB_RESIZE_A11Y=1 keeps it on.
"""
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess
import time

from gi.repository import Gio, GLib

import lab

BUS = Gio.bus_get_sync(Gio.BusType.SESSION, None)
STEPS = int(os.environ.get("LAB_RESIZE_STEPS", "120"))
INTERVAL = 1 / float(os.environ.get("LAB_RESIZE_HZ", "60"))
# Width walk and height, in pixels; LAB_MONITOR sets the lab's monitor (scripts/visual_lab.sh).
LOW, HIGH = (int(value) for value in os.environ.get("LAB_RESIZE_WIDTHS", "900,1340").split(","))
HEIGHT = int(os.environ.get("LAB_RESIZE_HEIGHT", "700"))
COUNT = os.environ.get("LAB_RESIZE_STRACE") == "1"
PROFILE = os.environ.get("LAB_RESIZE_PERF") == "1"  # needs sudo: perf is root-only on Ubuntu


def shell(method, signature=None, *arguments):
    reply = BUS.call_sync("org.gnome.Shell", "/dev/norvi/OfficeTest", "dev.norvi.OfficeTest", method,
                          GLib.Variant(signature, arguments) if signature else None, None,
                          Gio.DBusCallFlags.NONE, 5000, None)
    return reply.unpack() if reply else ()


def office_frame():
    for window in json.loads(shell("Windows")[0]):
        if window["type"] == 0 and (window["app"] or "").startswith("libreoffice"):
            return window["frame"]
    return None


def cpu_ticks(pid):
    """utime + stime of a process's main thread, in clock ticks."""
    fields = Path(f"/proc/{pid}/task/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def office_pid():
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            if (process / "comm").read_text().strip() == "soffice.bin" and \
                    str(lab.LAB) in (process / "environ").read_bytes().decode(errors="replace") + \
                    (process / "cmdline").read_bytes().decode(errors="replace"):
                return int(process.name)
        except OSError:
            continue
    return None


def receipts():
    return {path: path.stat().st_mtime_ns for path in lab.STATE.glob("geometry-*.json")}


def burst(name, pid):
    """Walk the width up and down in 8 px steps, as dragging an edge does, and watch what Office presents."""
    widths = list(range(LOW, HIGH + 1, 8))
    plan = (widths + widths[::-1]) * max(1, STEPS // (2 * len(widths)))
    shell("Resize", "(ii)", LOW, HEIGHT)
    time.sleep(1.5)
    tracer = subprocess.Popen(["strace", "-f", "-c", "-o", str(lab.SHOTS / f"strace-{len(name)}.txt"),
                               "-e", "trace=fsync,fdatasync,rename,renameat,renameat2,sendmsg,recvmsg",
                               "-p", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) \
        if COUNT else None
    profiler = subprocess.Popen(["sudo", "-n", "perf", "record", "-q", "-F", "1999", "-g", "-t", str(pid),
                                 "-o", str(lab.SHOTS / f"perf-{len(name)}.data")],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) if PROFILE else None
    time.sleep(1 if COUNT or PROFILE else 0)
    monitor = subprocess.Popen(["dbus-monitor", "--session", "type='method_call',member='ReportNative'"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    time.sleep(0.5)
    before_receipts, before_cpu = receipts(), cpu_ticks(pid)
    presented, lags = [], []
    started = time.monotonic()
    for index, width in enumerate(plan):
        due = started + index * INTERVAL
        time.sleep(max(0, due - time.monotonic()))
        frame = office_frame()
        if frame:
            presented.append(frame[2])
            lags.append(abs(plan[index - 1] - frame[2]) if index else 0)
        shell("Resize", "(ii)", width, HEIGHT)
    last = plan[-1]
    stopped = time.monotonic()
    caught_up = None
    while time.monotonic() - stopped < 3:
        frame = office_frame()
        if frame and frame[2] == last:
            caught_up = time.monotonic() - stopped
            break
        time.sleep(0.005)
    elapsed = time.monotonic() - started
    cpu = (cpu_ticks(pid) - before_cpu) / os.sysconf("SC_CLK_TCK")
    after = receipts()
    written = sum(1 for path, stamp in after.items() if before_receipts.get(path) != stamp)
    monitor.send_signal(signal.SIGINT)
    if profiler:
        subprocess.run(["sudo", "-n", "kill", "-INT", str(profiler.pid)], check=False)
        subprocess.run(["sudo", "-n", "pkill", "-INT", "-P", str(profiler.pid)], check=False)
        profiler.wait(30)
    syscalls = {}
    if tracer:
        tracer.send_signal(signal.SIGINT)
        tracer.wait(10)
        for line in (lab.SHOTS / f"strace-{len(name)}.txt").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[-1] in ("fsync", "fdatasync", "rename", "renameat", "renameat2",
                                                  "sendmsg", "recvmsg"):
                syscalls[parts[-1]] = int(parts[3])
    calls = sum(1 for line in monitor.communicate(timeout=5)[0].splitlines() if "member=ReportNative" in line)
    result = {"configuration": name, "steps": len(plan), "seconds": round(elapsed, 2),
              "sizes_presented": sum(1 for a, b in zip(presented, presented[1:]) if a != b),
              "lag_px_median": statistics.median(lags) if lags else None,
              "lag_px_p95": sorted(lags)[int(len(lags) * 0.95)] if lags else None,
              "catch_up_ms": round(caught_up * 1000) if caught_up is not None else None,
              "office_main_cpu_s": round(cpu, 2), "receipt_files_changed": written, "shell_geometry_calls": calls,
              **({"syscalls": syscalls} if syscalls else {})}
    print(json.dumps(result), flush=True)
    return result


def main():
    if os.environ.get("LAB_RESIZE_A11Y") != "1":
        subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "toolkit-accessibility", "false"],
                       check=True)
    results = []
    documents = lab.fixtures()
    if os.environ.get("LAB_RESIZE_STOCK") == "1":
        profile = lab.LAB / "stock-profile"
        env = {key: value for key, value in os.environ.items()
               if key not in ("GTK3_MODULES", "NORVI_OFFICE_SESSION_DIR")}
        env.update(SAL_USE_VCLPLUGIN="gtk3", GDK_BACKEND="wayland")
        stock = subprocess.Popen(["soffice", "--nologo", "--norestore", "-env:UserInstallation=" + profile.as_uri(),
                                  "--writer", str(documents["writer"])], env=env, start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        lab.wait(lambda: office_frame(), "stock Writer did not map", 120)
        time.sleep(6)
        shell("DismissOverview")
        shell("Place")
        time.sleep(2)
        results.append(burst("stock LibreOffice", office_pid()))
        os.killpg(stock.pid, signal.SIGTERM)
    else:
        lab.launch("writer", documents["writer"], state=(900, 700))
        pid = office_pid()
        results.append(burst("Norvi Office as launched", pid))
        record = json.loads((lab.STATE / "running.json").read_text())
        if record.get("geometry"):
            try:
                os.kill(record["geometry"], signal.SIGTERM)
            except ProcessLookupError:
                pass
            time.sleep(1)
            results.append(burst("without the geometry relay", pid))
        lab.stop()
    (lab.SHOTS / "resize.json").write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
