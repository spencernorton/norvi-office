"""Capture the agent bridge in the real Norvi UI: the access bar, live edits, a chart, tracked suggestions
and a deck built from scratch.

Usage: AGENT_DOCS=/dir/with/fixtures scripts/visual_lab.sh scripts/lab_agent.py
The fixtures directory holds 'Budget 2027.ods' and 'Launch brief.odt' (fictional content).
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Atspi", "2.0")

import lab  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CLIENT = "Helios (Claude Code)"
# The access bar's buttons carry a session key. The lab fixes it, so a scripted click can press Allow.
KEY = "lab-agent-key"
server = None


def mcp(tool, **arguments):
    result = subprocess.run([sys.executable, str(server), "--client", CLIENT, "call", tool, json.dumps(arguments)],
                            capture_output=True, text=True, timeout=240)
    print(f"{tool}: {result.stdout.strip()[:160]}", flush=True)
    return result.stdout


def allow(title):
    """Press Allow: dispatch the access bar's own command to that document's window."""
    sys.path.insert(0, str(ROOT / "norvi-office/experiments/native-header"))
    from uno_utils import connect
    record = json.loads((lab.STATE / "running.json").read_text())
    context = connect(record["pipe"], Path(record["profile"]))
    desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
    status = mcp("office_status")
    doc = next(line.split()[1] for line in status.splitlines() if f" · {title} · " in line)
    components = desktop.getComponents().createEnumeration()
    while components.hasMoreElements():
        model = components.nextElement()
        if model.getTitle() == title:
            frame = model.getCurrentController().getFrame()
            helper = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", context)
            helper.executeDispatch(frame, f"dev.norvi.agent:grant?doc={doc}&level=edit&key={KEY}", "", 0, ())
            time.sleep(1.0)
            return
    raise AssertionError(f"no window for {title}")


def consented(title, tool, shot, **arguments):
    """Call a tool that needs consent, capture the bar while it waits, then allow."""
    done = {}
    worker = threading.Thread(target=lambda: done.update(text=mcp(tool, **arguments)))
    worker.start()
    time.sleep(3.0)
    lab.capture(shot)
    allow(title)
    worker.join(60)
    return done.get("text", "")


def main():
    global server
    # The staged runtime is the package's layout: the launcher merges the bridge into the profile's
    # managed package, and the MCP server is the one /usr/bin/norvi-office-mcp runs.
    server = lab.STAGE / "share/norvi-office/agent/norvi_office_mcp.py"
    source = Path(os.environ["AGENT_DOCS"])
    docs = lab.LAB / "docs"
    docs.mkdir(exist_ok=True)
    for name in ("Budget 2027.ods", "Launch brief.odt"):
        shutil.copy(source / name, docs / name)
    budget, brief = docs / "Budget 2027.ods", docs / "Launch brief.odt"
    os.environ["NORVI_OFFICE_AGENT_MODE"] = "ask"
    os.environ["NORVI_OFFICE_AGENT_TEST_KEY"] = KEY

    lab.launch("calc", str(budget))
    socket = Path(os.environ["XDG_RUNTIME_DIR"]) / "norvi-office/agent.sock"
    lab.wait(socket.exists, "the agent bridge did not start", 30)
    lab.capture("agent-calc-before")

    consented("Budget 2027.ods", "calc_write", "agent-calc-consent", target="Budget!H1", values=[["Total"]])
    time.sleep(1.0)
    lab.capture("agent-calc-allowed")
    mcp("office_batch", label="Totals, formatting and chart", ops=[
        {"tool": "calc_write", "args": {"target": "Budget!H2:H7", "formula": "=SUM(B2:G2)"}},
        {"tool": "calc_write", "args": {"target": "Budget!A8", "values": [["Total", "=SUM(B2:B7)", "=SUM(C2:C7)",
                                                                            "=SUM(D2:D7)", "=SUM(E2:E7)",
                                                                            "=SUM(F2:F7)", "=SUM(G2:G7)",
                                                                            "=SUM(H2:H7)"]]}},
        {"tool": "calc_format", "args": {"target": "Budget!B2:H8", "number_format": "[$$-409]#,##0"}},
        {"tool": "calc_format", "args": {"target": "Budget!A1:H1", "font": {"bold": True}, "fill": "#E9E4FF"}},
        {"tool": "calc_format", "args": {"target": "Budget!A8:H8", "font": {"bold": True}, "borders": "top"}},
        {"tool": "calc_format", "args": {"target": "Budget!A:H", "column_width": "auto"}},
        {"tool": "calc_sheet", "args": {"action": "freeze", "rows": 1}},
        {"tool": "chart", "args": {"action": "create", "type": "column", "range": "Budget!A1:G7", "stacked": True,
                                   "series_in": "rows", "title": "Monthly spend by category", "legend": "right",
                                   "target": "Budget!J2", "width": 150, "height": 90}},
    ])
    time.sleep(2.0)
    lab.capture("agent-calc-after")

    lab.launch("writer", str(brief))
    consented("Launch brief.odt", "writer_format", "agent-writer-consent", target="p:0",
              paragraph_style="Heading 1")
    mcp("office_batch", label="Copy-edit suggestions", ops=[
        {"tool": "writer_format", "args": {"target": "p:2", "paragraph_style": "Heading 2"}},
        {"tool": "writer_format", "args": {"target": "p:4", "paragraph_style": "Heading 2"}},
        {"tool": "writer_edit", "args": {"action": "replace", "target": "find:aurora sync lets", "suggest": True,
                                         "content": "Aurora Sync lets"}},
        {"tool": "writer_edit", "args": {"action": "replace", "target": "find:febuary", "suggest": True,
                                         "content": "February"}},
        {"tool": "writer_edit", "args": {"action": "replace", "target": "find:avarage", "suggest": True,
                                         "content": "average"}},
        {"tool": "writer_edit", "args": {"action": "replace", "target": "find:it ships", "suggest": True,
                                         "content": "It ships"}},
        {"tool": "writer_edit", "args": {"action": "replace", "target": "find:the delta engine", "suggest": True,
                                         "content": "The delta engine"}},
    ])
    mcp("review", action="comment", target="find:pricing is still undecided",
        text="Should pricing be settled before the beta? Suggest a decision date.")
    time.sleep(2.0)
    lab.capture("agent-writer-suggestions")

    mcp("office_open", new="impress")
    time.sleep(3.0)
    lab.call("WindowState", "maximized")
    mcp("office_batch", label="Build launch deck", ops=[
        {"tool": "slides", "args": {"action": "size", "size": "16:9"}},
        {"tool": "styles", "args": {"action": "apply_preset", "preset": "modern"}},
        {"tool": "slides", "args": {"action": "set", "slide": 1, "layout": "title", "title": "Aurora Sync",
                                    "subtitle": "Beta launch plan, February 2027"}},
        {"tool": "slides", "args": {"action": "background", "slide": 1,
                                    "background": {"from": "#17132B", "to": "#3A2C7A", "angle": 135}}},
        {"tool": "shapes", "args": {"action": "update", "slide": 1, "shape": 1,
                                    "font": {"color": "#FFFFFF", "bold": True, "size": 44}}},
        {"tool": "shapes", "args": {"action": "update", "slide": 1, "shape": 2, "font": {"color": "#CFC8F5"}}},
        {"tool": "slides", "args": {"action": "add", "layout": "title_content", "title": "Goals",
                                    "body": ["Halve sync time for files over 2 GB", "40 beta teams by end of Q1",
                                             "Crash rate under 0.1%"], "notes": "Lead with the sync-time goal."}},
        {"tool": "slides", "args": {"action": "add", "layout": "title_only", "title": "Sync time, files over 2 GB"}},
        {"tool": "chart", "args": {"action": "create", "type": "bar", "target": "slide:3",
                                   "data": [["", "Minutes"], ["Today", 18], ["Beta target", 9]], "legend": "none",
                                   "labels": "value"}},
        {"tool": "slides", "args": {"action": "transition", "transition": {"type": "fade", "all": True}}},
    ])
    for number, shot in ((1, "agent-impress-deck"), (2, "agent-impress-goals"), (3, "agent-impress-chart")):
        mcp("slides", action="go", slide=number)
        time.sleep(2.0)
        lab.capture(shot)
    lab.stop()


if __name__ == "__main__":
    main()
