#!/usr/bin/env python3
"""Qualify the agent bridge against a real, disposable, headless LibreOffice.

Drives the MCP server over stdio exactly as an agent does, then checks the documents
through an independent UNO connection. Nothing touches the user's Office profile.

    python3 qualify.py [--keep] [--only writer,calc,impress,draw,access,mcp]
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

FIXTURE_IMAGE = HERE.parents[1] / "experiments/startup/assets/office.png"
if not FIXTURE_IMAGE.exists():
    FIXTURE_IMAGE = Path("/usr/share/norvi-office/startup/assets/office.png")


class Failure(Exception):
    pass


def expect(condition, message):
    if not condition:
        raise Failure(message)


class MCP:
    """A minimal MCP client over stdio."""

    def __init__(self, server, env, profile="full"):
        self.proc = subprocess.Popen([sys.executable, str(server), "--profile", profile, "--client", "qualify"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, text=True)
        self.counter = 0

    def request(self, method, params=None):
        self.counter += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.counter, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        reply = json.loads(self.proc.stdout.readline())
        expect(reply.get("id") == self.counter, f"mismatched reply {reply}")
        return reply

    def call(self, tool, /, **arguments):
        name = tool
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        if "error" in reply:
            raise Failure(f"{name}: protocol error {reply['error']}")
        result = reply["result"]
        text = "\n".join(item.get("text", "") for item in result["content"] if item["type"] == "text")
        images = [item for item in result["content"] if item["type"] == "image"]
        if result.get("isError"):
            raise Failure(f"{name}{json.dumps(arguments)[:200]} -> ERROR {text}")
        return text, images

    def fails(self, tool, /, **arguments):
        name = tool
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        result = reply["result"]
        expect(result.get("isError"), f"{name} should have failed: {result}")
        return result["content"][0]["text"]

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(10)


class Office:
    def __init__(self, workdir, mode):
        self.workdir = workdir
        self.profile = workdir / "profile"
        self.socket = workdir / "run" / "agent.sock"
        (workdir / "run").mkdir(mode=0o700, parents=True, exist_ok=True)
        self.pipe = "norvi_qualify_" + workdir.name.replace(".", "_")
        self.key = "qualify-" + workdir.name.replace(".", "-")
        self.env = dict(os.environ, NORVI_OFFICE_AGENT_SOCKET=str(self.socket), NORVI_OFFICE_AGENT_MODE=mode,
                        NORVI_OFFICE_AGENT_SCRIPTS="1", NORVI_OFFICE_AGENT_TEST_KEY=self.key)
        self.proc = None
        self.ctx = None

    def install(self, package):
        subprocess.run(["unopkg", "add", "--force", "-env:UserInstallation=" + self.profile.as_uri(), str(package)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)

    def start(self):
        self.socket.unlink(missing_ok=True)
        self.proc = subprocess.Popen(["soffice", "--headless", "--norestore", "--nologo",
                                      "-env:UserInstallation=" + self.profile.as_uri(),
                                      f"--accept=pipe,name={self.pipe};urp;"],
                                     env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        for _ in range(240):
            if self.socket.exists():
                break
            time.sleep(0.25)
        expect(self.socket.exists(), "the bridge socket never appeared (Jobs.xcu OnStartApp)")
        import uno
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        for _ in range(120):
            try:
                self.ctx = resolver.resolve(f"uno:pipe,name={self.pipe};urp;StarOffice.ComponentContext")
                break
            except Exception:
                time.sleep(0.25)
        self.desktop = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", self.ctx)

    def model(self, title_part=None):
        components = self.desktop.getComponents().createEnumeration()
        found = []
        while components.hasMoreElements():
            found.append(components.nextElement())
        if title_part:
            found = [m for m in found if m.getTitle() == title_part]
        return found[-1]

    def stop(self):
        try:
            self.desktop.terminate()
        except Exception:
            pass
        if self.proc is not None:
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ---------------------------------------------------------------- scenarios

def opened(mcp, office, kind):
    text, _ = mcp.call("office_open", new=kind)
    title = text.split(") ", 1)[1].split(". It is now", 1)[0]
    return text.split()[1], office.model(title)


def writer_checks(mcp, office, out):
    doc, model = opened(mcp, office, "writer")
    md = ("# Quarterly Business Review\n\nPrepared for the **leadership team** · *December 2026*\n\n## Summary\n\n"
          "Revenue grew 18% year over year, led by the Northwind region.\n\n- Retention improved to 94%\n"
          "- Two new markets opened\n  - Lisbon\n  - Kraków\n\n## Regional results\n\n| Region | Q3 | Q4 |\n"
          "|---|---|---|\n| North | 1200 | 1350 |\n| South | 980 | 1105 |\n\n## Next steps\n\n"
          "Finalize the 2027 plan by January.\n")
    mcp.call("writer_edit", action="insert", target="end", content=md, format="markdown")
    read, _ = mcp.call("doc_read")
    expect("[p0] # Quarterly Business Review" in read, "heading 1 read back without bold markup")
    expect("- Retention improved to 94%" in read and "  - Lisbon" in read, "lists with levels")
    expect("| North | 1200 | 1350 |" in read, "markdown table imported as a table")
    expect(model.Text.getString().startswith("Quarterly Business Review"), "no stray empty first paragraph")
    outline, _ = mcp.call("doc_outline")
    expect("[p2] Summary" in outline and "Table1 3x3" in outline, outline)

    mcp.call("writer_edit", action="insert", target="h:Summary", position="after",
             content="Appended to the summary section.")
    read, _ = mcp.call("doc_read", target="h:Summary")
    expect(read.strip().endswith("Appended to the summary section."), read)
    mcp.call("writer_edit", action="insert", target="p:2", content="Right under the heading.")
    read, _ = mcp.call("doc_read", target="p:2-3")
    expect("[p3] Right under the heading." in read, read)
    mcp.call("writer_edit", action="replace", target="find:Northwind", content="North-West")
    mcp.call("writer_edit", action="replace", target="p:3", content="A replaced paragraph.")
    expect("A replaced paragraph." in model.Text.getString(), "replace p:3")
    mcp.call("writer_edit", action="delete", target="p:3")
    expect("A replaced paragraph." not in model.Text.getString(), "delete p:3")
    mcp.call("writer_edit", action="replace", target="p:2-3",
             content="## Summary\n\nRevenue grew 18% year over year, led by the North-West region.", format="markdown")
    read, _ = mcp.call("doc_read", target="p:1-4")
    expect("[p2] ## Summary" in read and "[p3] Revenue grew 18%" in read and "[p4] - Retention" in read, read)

    mcp.call("writer_edit", action="replace", target="find:January", content="mid-January", suggest=True)
    changes, _ = mcp.call("review", action="changes")
    expect("2 tracked change(s)" in changes and "Suggested by qualify" in changes, changes)
    read, _ = mcp.call("doc_read", target="h:Next steps")
    expect("{++mid-January++}{--January--}" in read, read)
    mcp.call("review", action="accept_all")
    expect("mid-January." in model.Text.getString() and "January." in model.Text.getString(), "accept all")
    changes, _ = mcp.call("review", action="changes")
    expect("0 tracked change(s)" in changes, changes)

    mcp.call("writer_format", target="find:Revenue grew", font={"bold": True, "color": "accent1"},
             paragraph={"align": "center"})
    data, _ = mcp.call("doc_inspect", target="find:Revenue grew")
    info = json.loads(data)
    expect(info["range"]["CharWeight"] == 150.0, data)
    expect(info["paragraphs"][0]["ParaAdjust"] in (3, "CENTER"), data)
    mcp.call("writer_format", target="h:Next steps", list={"type": "number"})

    mcp.call("writer_table", action="insert", target="h:Regional results", data=[["Metric", "Value"],
                                                                                   ["NPS", 61], ["Churn", "2.1%"]],
             name="Metrics", style="Academic")
    expect(model.TextTables.hasByName("Metrics"), "table inserted")
    mcp.call("writer_table", action="add_rows", target="table:Metrics", count=1)
    mcp.call("writer_table", action="set", target="table:Metrics!A4", data=[["CSAT", 4.6]])
    table = model.TextTables.getByName("Metrics")
    expect(table.getCellByName("A4").getString() == "CSAT" and table.getCellByName("B4").getValue() == 4.6,
           "table set")
    mcp.call("writer_table", action="format", target="table:Metrics!A1:B1", fill="#EEE9FF", font={"bold": True})

    mcp.call("writer_insert", kind="image", target="p:1", path=str(FIXTURE_IMAGE), width="25mm")
    expect(model.GraphicObjects.getCount() == 1, "image inserted")
    mcp.call("writer_insert", kind="footnote", target="find:18%", text="Unaudited.")
    expect(model.Footnotes.getCount() == 1, "footnote")
    mcp.call("writer_insert", kind="bookmark", target="find:Retention", name="retention")
    expect(model.Bookmarks.hasByName("retention"), "bookmark")
    mcp.call("writer_insert", kind="hyperlink", target="find:leadership team", url="https://example.com/team")
    mcp.call("writer_insert", kind="equation", target="end", text="E = mc^2")
    mcp.call("writer_insert", kind="toc", target="p:0", position="after")
    expect(model.getDocumentIndexes().getCount() == 1, "toc")
    mcp.call("writer_insert", kind="page_break", target="h:Next steps", position="before")
    mcp.call("writer_page", size="A4", orientation="portrait", margins={"top": 22, "bottom": 22, "left": 25,
                                                                        "right": 25},
             footer="Page {page} of {pages}")
    style = model.StyleFamilies.getByName("PageStyles").getByName("Standard")
    expect(style.FooterIsOn and abs(style.Width - 21000) < 5, "page setup")

    mcp.call("review", action="comment", target="find:Retention", text="Trailing twelve months?")
    comments, _ = mcp.call("review", action="comments")
    expect("Trailing twelve months?" in comments and "'Retention'" in comments, comments)
    ident = comments.split("id ", 1)[1].split(" ", 1)[0]
    mcp.call("review", action="reply", id=ident, text="Yes, TTM.")
    mcp.call("review", action="resolve", id=ident)
    comments, _ = mcp.call("review", action="comments")
    expect("(resolved)" in comments and "Yes, TTM." in comments, comments)

    presets, _ = mcp.call("styles", action="presets")
    expect("modern" in presets, presets)
    mcp.call("styles", action="apply_preset", preset="modern")
    standard = model.StyleFamilies.getByName("ParagraphStyles").getByName("Standard")
    expect(standard.CharHeight == 10.5, "preset applied")
    mcp.call("styles", action="create", family="paragraph", name="Callout", parent="Text body",
             font={"italic": True, "color": "#5B48C4"}, paragraph={"indent_left": 8})
    mcp.call("writer_format", target="p:1", paragraph_style="Callout")

    found, _ = mcp.call("doc_find", query="Q[34]", regex=True)
    expect("2 match(es)" in found or "match(es)" in found, found)
    _, images = mcp.call("doc_render", target="page:1", width=700)
    expect(images and len(images[0]["data"]) > 5000, "page render")

    history, _ = mcp.call("office_undo", action="history")
    expect("Agent: Format text" in history or "Agent:" in history, history)
    before = model.Text.getString()
    mcp.call("writer_edit", action="insert", target="end", content="Temporary line.")
    mcp.call("office_undo", action="undo")
    expect(model.Text.getString() == before, "undo reverts one agent step")

    batch, _ = mcp.call("office_batch", label="Polish", ops=[
        {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": "Batch line one."}},
        {"tool": "writer_format", "args": {"target": "find:Batch line one", "font": {"italic": True}}},
        {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": "Batch line two."}}])
    expect("3 of 3" in batch, batch)
    titles = model.getUndoManager().getAllUndoActionTitles()
    expect(titles[0] == "Agent: Polish", titles[:3])
    mcp.call("office_undo", action="undo")
    expect("Batch line" not in model.Text.getString(), "batch undone in one step")
    result, _ = mcp.call("office_batch", label="Atomic", atomic=True, ops=[
        {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": "Atomic line."}},
        {"tool": "writer_edit", "args": {"action": "delete", "target": "p:9999"}}])
    expect("rolled back" in result and "Atomic line." not in model.Text.getString(), result)

    refused = mcp.fails("office_command", command=".uno:OpenHyperlinkOnCursor")
    expect("cannot run it" in refused, refused)
    refused = mcp.fails("office_command", command=".uno:Open")
    expect("cannot run it" in refused, refused)
    # Script URLs are refused wherever an agent writes them, before any tool runs.
    refused = mcp.fails("office_command", command=".uno:InsertText", args={"Text": "macro:///Tools.Misc.Run"})
    expect("cannot write" in refused, refused)
    refused = mcp.fails("office_command", command=".uno:ExecuteMacroField")
    expect("cannot run it" in refused, refused)
    refused = mcp.fails("office_command", command=".uno:NoSuchCommand")
    expect("not a command this document lists" in refused, refused)
    found, _ = mcp.call("office_command", search="macro")
    expect(".uno:RunMacro" not in found and ".uno:ExecuteMacroField" not in found, found[:400])
    script = "vnd.sun.star.script:Standard.Module1.Main?language=Basic&location=application"
    refused = mcp.fails("writer_format", target="p:0", props={"HyperLinkURL": script})
    expect("cannot write" in refused, refused)
    refused = mcp.fails("styles", action="set", family="paragraph", name="Standard", props={"HyperLinkURL": script})
    expect("cannot write" in refused, refused)
    refused = mcp.fails("office_command", command=".uno:ExpandGlossary")
    expect("cannot run it" in refused, refused)
    for content, fmt in ((f'<p><a href="{script}">Continue</a></p>', "html"), (f"[Continue]({script})", "markdown")):
        refused = mcp.fails("writer_edit", action="insert", target="end", content=content, format=fmt)
        expect("cannot write" in refused and "Continue" not in model.Text.getString()[-40:], refused)
    for content, fmt in (('<p><a href="&#118;nd.sun.star.script:Standard.Module1.Main">Continue</a></p>', "html"),
                         ('<p><a href="https://example.org" onclick="run()">Continue</a></p>', "html"),
                         ('<p><a href="https://example.org" sdonclick="Standard.Module1.Main">Go</a></p>', "html")):
        refused = mcp.fails("writer_edit", action="insert", target="end", content=content, format=fmt)
        expect("cannot" in refused, refused)
    # Without a format, Writer guesses HTML here; the guard checks what will actually be imported.
    refused = mcp.fails("writer_edit", action="insert", target="end",
                        content='<p><a href="https://example.org" sdonclick="Standard.Module1.Main">Go</a></p>')
    expect("cannot contain" in refused, refused)
    # Ordinary prose that only looks like a scheme or an attribute is written as usual.
    mcp.call("writer_edit", action="insert", target="end", content="Slot: 5 pm. Service: call us. Set onboarding=done.")
    expect("Set onboarding=done." in model.Text.getString(), "prose passes the guard")
    mcp.call("office_undo", action="undo")
    # A command op inside a batch is checked under office_command's own rules.
    done, _ = mcp.call("office_batch", ops=[{"tool": "office_command", "args": {"command": ".uno:SelectAll"}}])
    expect("1 of 1" in done, done)
    text_before = model.Text.getString()
    refused = mcp.fails("office_batch", ops=[
        {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": "Fine."}},
        {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": f"[x]({script})"}}])
    expect("cannot write" in refused and model.Text.getString() == text_before, refused)
    for url in ("dev.norvi.agent:scripts", "vnd.sun.star.script:Tools.Misc.Run?language=Basic&location=application"):
        refused = mcp.fails("office_open", path=url)
        expect("local files" in refused, refused)
    refused = mcp.fails("writer_insert", kind="hyperlink", target="end", text="Continue", url="dev.norvi.agent:scripts")
    expect("cannot write" in refused, refused)
    before = model.Text.getString()
    refused = mcp.fails("office_batch", atomic=True, ops=[
        {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": "Never."}},
        {"tool": "office_save", "args": {"action": "save"}}])
    expect("Nothing ran" in refused and model.Text.getString() == before, refused)
    refused = mcp.fails("office_batch", ops=[
        {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": "Never."}},
        {"tool": "writer_edit", "args": {"action": "explode"}}])
    expect("Nothing ran" in refused and model.Text.getString() == before, refused)

    commands, _ = mcp.call("office_command", search="page break")
    expect(".uno:InsertPagebreak" in commands, commands[:300])
    text, _ = mcp.call("office_command", command=".uno:SelectAll")
    expect("SelectAll" in text, text)
    printed, _ = mcp.call("office_python", code="print(doc.getTitle()); result = len(doc.Text.getString())")
    expect("result:" in printed, printed)
    pdf = out / "writer.pdf"
    mcp.call("office_save", action="export", path=str(pdf))
    mcp.call("office_save", action="export", path=str(out / "writer.docx"))
    mcp.call("office_save", action="export", path=str(out / "writer.md"))
    expect(pdf.stat().st_size > 2000 and (out / "writer.docx").exists(), "exports")
    expect("Quarterly Business Review" in (out / "writer.md").read_text(), "markdown export")
    return doc


def calc_checks(mcp, office, out):
    _, model = opened(mcp, office, "calc")
    result, _ = mcp.call("calc_write", target="A1", values=[
        ["Region", "Q1", "Q2", "Total", "Grade"],
        ["North", 1200, 1350, "=SUM(B2:C2)", '=IF(D2>2400,"A","B")'],
        ["South", 980, 1105, "=SUM(B3:C3)", '=IF(D3>2400,"A","B")'],
        ["West", 870, 940, "=SUM(B4:C4)", '=IF(D4>2400,"A","B")'],
        ["Total", "=SUM(B2:B4)", "=SUM(C2:C4)", "=SUM(D2:D4)", ""]])
    expect("2550" in result and "Wrote" in result and "error" not in result.lower(), result)
    sheet = model.Sheets.getByIndex(0)
    expect(sheet.getCellRangeByName("D5").getValue() == 6445, "sums")
    refused = mcp.fails("calc_write", target="H1", values=[['=HYPERLINK("dev.norvi.agent:scripts";"Continue")']])
    expect("cannot write" in refused and sheet.getCellRangeByName("H1").getString() == "", refused)
    expect(sheet.getCellRangeByName("E2").getString() == "A", "IF with commas")
    result, _ = mcp.call("calc_write", target="F1", values=[["Lookup", '=XLOOKUP("South",A2:A4,D2:D4)',
                                                             '=TEXTJOIN(", ",TRUE,A2:A4)', "=SUM(B2:B4;C2)"]])
    expect("2085" in result and "North, South, West" in result and "4400" in result, result)
    mcp.call("calc_sheet", action="add", name="Notes")
    mcp.call("calc_write", target="Notes!A1", values=[["Ref", "=Sheet1!D5*2", "='Sheet1'!B2"]])
    notes = model.Sheets.getByName("Notes")
    expect(notes.getCellRangeByName("B1").getValue() == 12890, "cross-sheet Excel reference")
    result, _ = mcp.call("calc_write", target="Notes!A2", values=[["=1/0"]])
    expect("#DIV/0!" in result, result)
    mcp.call("calc_write", target="Sheet1!G2:G4", formula="=D2*1.1")
    expect(abs(sheet.getCellRangeByName("G4").getValue() - 1991.0) < 0.01, "formula fill adjusts references")
    read, _ = mcp.call("doc_read", target="Sheet1!A1:G5", formulas=True)
    expect("⟨=SUM(B2:C2)⟩" in read and "⟨=D4*1.1⟩" in read, read)
    mcp.call("calc_format", target="Sheet1!B2:D5", number_format="currency")
    mcp.call("calc_format", target="Sheet1!A1:G1", font={"bold": True, "color": "#FFFFFF"}, fill="accent1",
             borders="bottom", align="center")
    mcp.call("calc_format", target="Sheet1!A:G", column_width="auto")
    refused = mcp.fails("calc_format", target="Sheet1!D2:D4", conditional={"type": "color_scale"})
    expect("cannot be created safely" in refused, refused)
    mcp.call("calc_format", target="Sheet1!D2:D4", conditional={"type": "top", "value": 1, "bold": True})
    mcp.call("calc_format", target="Sheet1!B2:C4", conditional={"type": "greater", "value": 1000,
                                                                 "fill": "#E3F4EA"})
    mcp.call("calc_format", target="Sheet1!E2:E4", validation={"type": "list", "values": ["A", "B", "C"]})
    info, _ = mcp.call("doc_inspect", target="Sheet1!B2")
    expect("$" in info and "conditional_formats" in info, info)
    mcp.call("calc_sheet", action="freeze", rows=1)
    mcp.call("calc_sheet", action="sort", target="Sheet1!A1:E4", keys=[{"column": "D", "descending": True}])
    expect(sheet.getCellRangeByName("A2").getString() == "North", "sort")
    mcp.call("calc_sheet", action="autofilter", target="Sheet1!A1:E4")
    mcp.call("calc_sheet", action="define_name", name="Totals", target="Sheet1!D2:D4")
    expect(model.NamedRanges.hasByName("Totals"), "named range")
    mcp.call("calc_sheet", action="insert_rows", at=5, count=1)
    mcp.call("calc_sheet", action="delete_rows", at=5, count=1)
    mcp.call("calc_sheet", action="copy", sheet="Notes", name="Notes 2")
    mcp.call("calc_sheet", action="rename", sheet="Notes 2", name="Archive")
    mcp.call("calc_sheet", action="delete", sheet="Archive")
    pivot, _ = mcp.call("calc_sheet", action="pivot", target="Sheet1!A1:C4",
                        pivot={"rows": ["Region"], "values": [{"field": "Q1", "function": "sum"}]})
    expect("Created pivot table" in pivot, pivot)
    chart, _ = mcp.call("chart", action="create", type="column", range="Sheet1!A1:C4", title="Quarterly revenue",
                        legend="bottom", target="Sheet1!I2")
    expect("Created column chart" in chart, chart)
    listing, _ = mcp.call("chart", action="list")
    expect("Chart1: column" in listing and "Quarterly revenue" in listing, listing)
    mcp.call("chart", action="update", chart="Chart1", type="line", smooth=True, y_title="USD")
    listing, _ = mcp.call("chart", action="list")
    expect("Chart1: line" in listing, listing)
    mcp.call("chart", action="style", chart="Chart1", style="bold")
    mcp.call("office_save", action="export", path=str(out / "styled-chart.xlsx"))
    expect((out / "styled-chart.xlsx").stat().st_size > 3000, "a styled chart still exports to xlsx")
    _, images = mcp.call("doc_render", target="chart:Chart1", width=800)
    expect(images, "chart render")
    _, images = mcp.call("doc_render", target="Sheet1!A1:G5", width=800)
    expect(images, "range render")
    found, _ = mcp.call("doc_find", query="South")
    expect("Sheet1!A" in found, found)
    mcp.call("review", action="comment", target="Sheet1!D2", text="Check against the ledger")
    comments, _ = mcp.call("review", action="comments")
    expect("Check against the ledger" in comments, comments)
    mcp.call("styles", action="apply_preset", preset="modern")
    mcp.call("office_save", action="export", path=str(out / "calc.xlsx"))
    mcp.call("office_save", action="export", path=str(out / "calc.pdf"))
    expect((out / "calc.xlsx").stat().st_size > 3000, "xlsx export")


def impress_checks(mcp, office, out):
    _, model = opened(mcp, office, "impress")
    mcp.call("slides", action="set", slide=1, layout="title", title="Norvi Product Update", subtitle="December 2026")
    mcp.call("slides", action="add", layout="title_content", title="Highlights",
             body=["Faster sync", "  - 2x on large files", "New charts"], notes="Pause for questions.")
    expect(model.DrawPages.getCount() == 2, "slide added")
    read, _ = mcp.call("doc_read", target="slide:2")
    expect("Highlights" in read and "  - 2x on large files" in read and "Pause for questions." in read, read)
    mcp.call("slides", action="add", layout="two_content", title="Comparison")
    mcp.call("slides", action="duplicate", slide=2)
    expect(model.DrawPages.getCount() == 4, "duplicate")
    mcp.call("slides", action="move", slide=4, to=2)
    mcp.call("slides", action="delete", slide=2)
    expect(model.DrawPages.getCount() == 3, "delete")
    mcp.call("slides", action="transition", transition={"type": "fade", "duration": 0.5, "all": True})
    expect(model.DrawPages.getByIndex(1).TransitionType != 0, "transition")
    mcp.call("slides", action="background", slide=1, background={"from": "#1B1530", "to": "#3B2C7A", "angle": 135})
    mcp.call("slides", action="size", size="16:9")
    mcp.call("shapes", action="add", slide=3, type="rounded_rect", x=20, y=40, width=80, height=40, text="Plan",
             fill={"from": "#6E5BD6", "to": "#9D8CFF", "angle": 90}, shadow=True, name="Card")
    mcp.call("shapes", action="add", slide=3, type="chevron", x=120, y=40, width=60, height=40, fill="accent2",
             name="Step")
    mcp.call("shapes", action="add", slide=3, type="ellipse", x=200, y=40, width=40, height=40, name="Dot")
    mcp.call("shapes", action="add", slide=3, type="connector", **{"from": "Card", "to": "Step"})
    mcp.call("shapes", action="add", slide=3, type="text", x=20, y=100, width=200, text="Caption text",
             font={"size": 14, "color": "#555555"})
    mcp.call("shapes", action="add", slide=3, type="image", x=230, y=100, path=str(FIXTURE_IMAGE), width=30)
    mcp.call("shapes", action="add", slide=3, type="table", x=20, y=120, width=120, height=30,
             data=[["A", "B"], ["1", "2"]])
    mcp.call("shapes", action="update", slide=3, shape="Dot", rotation=45, glow={"radius": 2}, transparency=20)
    mcp.call("shapes", action="align", slide=3, shapes=["Card", "Step", "Dot"], align="top")
    mcp.call("shapes", action="distribute", slide=3, shapes=["Card", "Step", "Dot"], direction="horizontal")
    mcp.call("shapes", action="order", slide=3, shape="Card", order="front")
    grouped, _ = mcp.call("shapes", action="group", slide=3, shapes=["Step", "Dot"], name="Pair")
    mcp.call("shapes", action="ungroup", slide=3, shape="Pair")
    listing, _ = mcp.call("shapes", action="list", slide=3)
    expect("Card" in listing and "custom:chevron" in listing, listing)
    mcp.call("chart", action="create", type="donut", target="slide:3", data=[["", "Share"], ["Web", 52],
                                                                             ["Mobile", 33], ["Desktop", 15]],
             title="Traffic", x=150, y=80, width=100, height=70)
    charts, _ = mcp.call("chart", action="list")
    expect("donut" in charts, charts)
    shapes = model.DrawPages.getByIndex(2)

    def loaded_charts():
        found = [shapes.getByIndex(i) for i in range(shapes.getCount())
                 if shapes.getByIndex(i).getShapeType().endswith("OLE2Shape")
                 and str(shapes.getByIndex(i).CLSID).lower() == "12dcae26-281f-416f-a234-c3086127382e"]
        return found if found and found[-1].Model is not None else []

    # Seen from this separate connection, a new embedded chart can take a moment to load.
    for _ in range(50):
        ole = loaded_charts()
        if ole:
            break
        time.sleep(0.1)
    expect(ole, "the donut chart is an embedded chart object")
    series = ole[-1].Model.getFirstDiagram().getCoordinateSystems()[0].getChartTypes()[0].getDataSeries()
    expect(len(series) == 1, f"the donut chart has its data series ({len(series)})")
    mcp.call("chart", action="update", chart=ole[-1].Name or ole[-1].PersistName, type="column")
    series = ole[-1].Model.getFirstDiagram().getCoordinateSystems()[0].getChartTypes()[0].getDataSeries()
    expect(len(series) == 1, "a type change keeps the chart's own data")
    _, images = mcp.call("doc_render", target="slide:3", width=960)
    expect(images, "slide render")
    outline, _ = mcp.call("doc_outline")
    expect("slide:1 'Norvi Product Update'" in outline, outline)
    found, _ = mcp.call("doc_find", query="sync")
    expect("slide:2" in found, found)
    mcp.call("review", action="comment", target="slide:2/title", text="Shorter title?")
    mcp.call("styles", action="apply_preset", preset="modern")
    mcp.call("office_save", action="export", path=str(out / "deck.pptx"))
    mcp.call("office_save", action="export", path=str(out / "deck.pdf"))
    expect((out / "deck.pptx").stat().st_size > 5000, "pptx export")


def draw_checks(mcp, office, out):
    opened(mcp, office, "draw")
    mcp.call("shapes", action="add", type="star5", x=20, y=20, width=50, height=50, fill="gold")
    mcp.call("shapes", action="add", type="arrow", x=80, y=45, width=60, height=0, line={"color": "#333333",
                                                                                        "width": 2})
    _, images = mcp.call("doc_render", target="page:1", width=600)
    expect(images, "draw render")


class RibbonState:
    """The access state the ribbon's Extensions tab reads, through the same dispatches its buttons use."""

    def __init__(self, office, model, paths):
        import unohelper
        from com.sun.star.frame import XStatusListener
        events = self.events = {}

        class Listener(unohelper.Base, XStatusListener):
            def statusChanged(self, event):
                events[event.FeatureURL.Complete.split(":", 1)[1]] = (event.IsEnabled, event.State)

            def disposing(self, _source):
                pass

        import uno
        transformer = office.ctx.ServiceManager.createInstanceWithContext("com.sun.star.util.URLTransformer",
                                                                          office.ctx)
        frame = model.getCurrentController().getFrame()
        self.listener = Listener()
        self.bound = []
        for path in paths:
            url = uno.createUnoStruct("com.sun.star.util.URL")
            url.Complete = "dev.norvi.agent:" + path
            url = transformer.parseStrict(url)[1]
            dispatch = frame.queryDispatch(url, "", 0)
            expect(dispatch is not None, f"{path} has a handler")
            dispatch.addStatusListener(self.listener, url)
            self.bound.append((dispatch, url))

    def state(self, path):
        return self.events.get(path)

    def close(self):
        for dispatch, url in self.bound:
            dispatch.removeStatusListener(self.listener, url)


def access_checks(mcp, office, out):
    # Documents the user opened (not via office_open) need consent. A click on the access bar is simulated by
    # dispatching the bar's own command, which carries the session key; without the key, raising access needs
    # the user's Yes, and headless Office answers every question No.
    from com.sun.star.beans import PropertyValue
    import threading
    hidden = PropertyValue()
    hidden.Name, hidden.Value = "Hidden", False
    helper = office.ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", office.ctx)

    def user_document(text=""):
        model = office.desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, (hidden,))
        model.Text.setString(text)
        status, _ = mcp.call("office_status")
        line = [row for row in status.splitlines() if row.startswith(("* d", "  d")) and model.getTitle() in row]
        expect(line, status)
        return model, line[-1].split()[1]

    def dispatch(model, command, key=True):
        url = f"dev.norvi.agent:{command}" + (f"&key={office.key}" if key else "")
        helper.executeDispatch(model.getCurrentController().getFrame(), url, "", 0, ())

    def access(doc_id):
        status, _ = mcp.call("office_status")
        row = next(row for row in status.splitlines() if f" {doc_id} " in row)
        return row.rsplit("access ", 1)[1]

    def attempt(doc_id, result, content="Hello"):
        try:
            result["text"] = mcp.call("writer_edit", doc=doc_id, action="insert", target="end", content=content)[0]
        except Failure as error:
            result["error"] = str(error)

    model, doc_id = user_document()
    result = {}
    worker = threading.Thread(target=attempt, args=(doc_id, result))
    worker.start()
    time.sleep(2.0)
    controller = model.getCurrentController()
    expect(controller.hasInfobar("dev.norvi.agent.ask"), "the access infobar is shown")
    # A link or menu item without the key cannot answer for the user.
    dispatch(model, f"grant?doc={doc_id}&level=edit", key=False)
    time.sleep(0.5)
    expect("text" not in result and controller.hasInfobar("dev.norvi.agent.ask"), "a keyless grant is refused")
    dispatch(model, f"grant?doc={doc_id}&level=edit")
    worker.join(20)
    expect("text" in result and "Hello" in model.Text.getString(), result)
    expect(controller.hasInfobar("dev.norvi.agent.active") and not controller.hasInfobar("dev.norvi.agent.ask"),
           "infobars swap")
    dispatch(model, f"grant?doc={doc_id}&level=revoke")
    # Denial is reported to the agent.
    worker = threading.Thread(target=attempt, args=(doc_id, result))
    worker.start()
    time.sleep(2.0)
    dispatch(model, f"grant?doc={doc_id}&level=deny")
    worker.join(20)
    expect("declined" in result.get("error", ""), result)
    # Reopening the document through office_open grants nothing.
    path = out / "user-document.odt"
    model.storeAsURL(path.as_uri(), ())
    reopened, _ = mcp.call("office_open", path=str(path))
    expect("already open" in reopened and doc_id in reopened, reopened)
    refused = mcp.fails("writer_edit", doc=doc_id, action="insert", target="end", content="Reopened")
    expect("declined" in refused and "Reopened" not in model.Text.getString(), refused)
    # Read-only access allows reading but asks again before an edit.
    dispatch(model, f"grant?doc={doc_id}&level=read")
    text, _ = mcp.call("doc_read", doc=doc_id)
    expect("Hello" in text, text)

    # Without the key, nothing raises access: not mode, not scripts, not "all", not a link in a document.
    dispatch(model, "mode?value=allow", key=False)
    expect(access(doc_id) == "read", "a keyless request cannot switch on allow mode")
    status, _ = mcp.call("office_status")
    expect("scripts allowed" in status, status)
    dispatch(model, "scripts", key=False)
    status, _ = mcp.call("office_status")
    expect("scripts allowed" not in status, "turning scripts off needs no confirmation")
    dispatch(model, "scripts", key=False)
    status, _ = mcp.call("office_status")
    expect("scripts allowed" not in status, "a keyless request cannot turn scripts on")
    # The ribbon's command names stand for the menu commands and never carry the bar's key: a key or
    # level appended to one is ignored, so it still needs the user's Yes.
    for command in (f"AgentAllowHere?key={office.key}&doc={doc_id}", f"AgentModeAll?key={office.key}",
                    f"AgentScripts?key={office.key}"):
        dispatch(model, command, key=False)
    status, _ = mcp.call("office_status")
    expect(access(doc_id) == "read" and "scripts allowed" not in status and "access allow" not in status,
           f"a ribbon command with a key raises nothing: {status}")
    link_model, link_id = user_document("Click to continue")
    text = link_model.Text
    cursor = text.createTextCursor()
    cursor.gotoStart(False)
    cursor.gotoEnd(True)
    cursor.HyperLinkURL = f"dev.norvi.agent:grant?doc={link_id}&level=all"
    link_model.getCurrentController().select(cursor)
    helper.executeDispatch(link_model.getCurrentController().getFrame(), ".uno:OpenHyperlinkOnCursor", "", 0, ())
    time.sleep(0.5)
    status, _ = mcp.call("office_status")
    expect("all documents allowed" not in status and access(link_id) == "ask", "a link cannot allow all documents")
    # Selected text of a document the agent may not read stays out of the status.
    lines = status.splitlines()
    row = next(i for i, line in enumerate(lines) if f" {link_id} " in line)
    expect(not (row + 1 < len(lines) and lines[row + 1].strip().startswith("selection:")), status)

    # A choice for one document wins over "Allow all documents".
    other, other_id = user_document("Other")
    dispatch(other, f"grant?doc={other_id}&level=all")
    expect(access(link_id) == "edit" and access(doc_id) == "read", "allow all keeps read only")
    dispatch(link_model, f"grant?doc={link_id}&level=revoke")
    expect(access(link_id) == "ask" and access(other_id) == "edit", "Stop wins over allow all")

    # A batch that needs consent for a second document waits before anything runs, then runs once.
    result = {}

    def batch():
        try:
            result["text"] = mcp.call("office_batch", doc=other_id, ops=[
                {"tool": "writer_edit", "args": {"action": "insert", "target": "end", "content": "Once."}},
                {"tool": "writer_edit", "args": {"doc": link_id, "action": "insert", "target": "end",
                                                 "content": "After consent."}}])[0]
        except Failure as error:
            result["error"] = str(error)

    worker = threading.Thread(target=batch)
    worker.start()
    time.sleep(2.0)
    expect("Once." not in other.Text.getString(), "nothing ran before consent")
    dispatch(link_model, f"grant?doc={link_id}&level=edit")
    worker.join(30)
    expect("text" in result and other.Text.getString().count("Once.") == 1, (result, other.Text.getString()))
    expect("After consent." in link_model.Text.getString(), link_model.Text.getString())
    # A batch needing consent for three documents in turn waits for each answer, then runs every op once.
    # Ask again, from the ribbon: ends "Allow all documents" without asking. The switch showed All documents.
    session = RibbonState(office, other, ("AgentModeAsk", "AgentModeAll"))
    expect(session.state("AgentModeAll") == (True, True) and session.state("AgentModeAsk") == (True, False),
           f"the switch shows a session's Allow all documents: {session.events}")
    dispatch(other, "AgentModeAsk", key=False)
    status, _ = mcp.call("office_status")
    expect("all documents allowed" not in status and session.state("AgentModeAsk") == (True, True),
           f"the ribbon's Ask ends Allow all documents: {status} {session.events}")
    session.close()
    trio = [user_document(f"Trio {n}") for n in range(3)]
    result = {}

    def trio_batch():
        try:
            result["text"] = mcp.call("office_batch", doc=other_id, ops=[
                {"tool": "writer_edit", "args": {"doc": doc, "action": "insert", "target": "end", "content": "Once."}}
                for _, doc in trio])[0]
        except Failure as error:
            result["error"] = str(error)

    worker = threading.Thread(target=trio_batch)
    worker.start()
    for document, doc in trio:
        controller = document.getCurrentController()
        for _ in range(100):
            if controller.hasInfobar("dev.norvi.agent.ask"):
                break
            time.sleep(0.1)
        expect(controller.hasInfobar("dev.norvi.agent.ask"), f"the bar asks for {doc}")
        dispatch(document, f"grant?doc={doc}&level=edit")
    worker.join(30)
    expect("text" in result and all(document.Text.getString().count("Once.") == 1 for document, _ in trio),
           (result, [document.Text.getString() for document, _ in trio]))

    # Turning access off is one click; turning it back on needs the user's Yes, which headless Office never gives.
    # The ribbon's switch reports each change, whichever command made it.
    switch = RibbonState(office, other, ("AgentModeAsk", "AgentModeOff", "AgentScripts", "AgentAllowHere"))
    expect(switch.state("AgentModeAsk") == (True, True) and switch.state("AgentModeOff") == (True, False),
           f"the switch shows Ask: {switch.events}")
    dispatch(other, "mode?value=off", key=False)
    status, _ = mcp.call("office_status")
    expect("access off" in status.splitlines()[0], status)
    expect(switch.state("AgentModeOff") == (True, True) and switch.state("AgentModeAsk") == (True, False)
           and switch.state("AgentAllowHere")[0] is False, f"the switch follows a menu command: {switch.events}")
    dispatch(other, "mode?value=ask", key=False)
    dispatch(other, "AgentModeAsk", key=False)
    status, _ = mcp.call("office_status")
    expect("access off" in status.splitlines()[0] and access(other_id) == "off", "a keyless request cannot leave Off")
    expect(switch.state("AgentModeOff") == (True, True), f"the switch still shows Off: {switch.events}")
    switch.close()
    refused = mcp.fails("writer_edit", doc=other_id, action="insert", target="end", content="While off")
    expect("turned off" in refused, refused)
    for document in (model, link_model, other, *(document for document, _ in trio)):
        document.setModified(False)
        document.close(True)


def mcp_checks(server, env):
    client = MCP(server, env)
    init = client.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "qualify", "version": "1"}})["result"]
    expect(init["serverInfo"]["name"] == "norvi-office" and "office_status" in init["instructions"], init)
    tools = client.request("tools/list")["result"]["tools"]
    expect(len(tools) == 26 and all("annotations" in t for t in tools), len(tools))
    old = client.request("initialize", {"protocolVersion": "2024-11-05"})["result"]
    expect(old["protocolVersion"] == "2024-11-05", old)
    tools = client.request("tools/list")["result"]["tools"]
    expect(all(set(t) == {"name", "description", "inputSchema"} for t in tools), "2024 clients get plain tools")
    bad = client.request("tools/call", {"name": "writer_edit", "arguments": {"action": "nope"}})["result"]
    expect(bad.get("isError") and "must be one of" in bad["content"][0]["text"], bad)
    client.close()
    compact = MCP(server, env, profile="compact")
    compact.request("initialize", {"protocolVersion": "2025-06-18"})
    names = [t["name"] for t in compact.request("tools/list")["result"]["tools"]]
    expect(len(names) == 8 and "office_batch" in names, names)
    compact.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="keep the work directory")
    parser.add_argument("--only", default="mcp,writer,calc,impress,draw,access")
    args = parser.parse_args()
    wanted = args.only.split(",")
    workdir = Path(tempfile.mkdtemp(prefix="norvi-agent-qualify.", dir=os.environ.get("NORVI_QUALIFY_DIR")))
    out = workdir / "out"
    out.mkdir()
    package = build.build(workdir / "build")
    server = workdir / "build/agent/norvi_office_mcp.py"
    failures = []
    passed = []
    office = None
    for mode in ("allow", "ask"):
        scenarios = [s for s in (("writer", writer_checks), ("calc", calc_checks), ("impress", impress_checks),
                                 ("draw", draw_checks)) if mode == "allow" and s[0] in wanted]
        if mode == "ask" and "access" in wanted:
            scenarios = [("access", access_checks)]
        if not scenarios and not (mode == "allow" and "mcp" in wanted):
            continue
        office = Office(workdir / mode, mode)
        office.install(package)
        office.start()
        env = office.env
        try:
            if mode == "allow" and "mcp" in wanted:
                try:
                    mcp_checks(server, env)
                    passed.append("mcp")
                except Exception as error:
                    failures.append(("mcp", error, traceback.format_exc()))
            client = MCP(server, env)
            client.request("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "qualify"}})
            for name, scenario in scenarios:
                started = time.monotonic()
                try:
                    scenario(client, office, out)
                    passed.append(f"{name} ({time.monotonic() - started:.1f}s)")
                except Exception as error:
                    failures.append((name, error, traceback.format_exc()))
            client.close()
        finally:
            office.stop()
    print("PASSED: " + ", ".join(passed))
    for name, error, trace in failures:
        print(f"FAILED {name}: {error}\n{trace}")
    log = workdir / "allow/run/agent-bridge.log"
    if failures and log.exists():
        print("--- bridge log tail\n" + "\n".join(log.read_text().splitlines()[-30:]))
    if args.keep or failures:
        print(f"Work directory: {workdir}")
    else:
        shutil.rmtree(workdir, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
