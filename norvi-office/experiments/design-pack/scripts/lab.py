"""Headless LibreOffice helpers shared by the template generator, the tests
and the gallery. Private profile only: nothing here touches a user profile
or opens a window."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import uno
from com.sun.star.beans import PropertyValue


_SMGR = None


def pv(**kw):
    out = []
    for k, v in kw.items():
        p = PropertyValue()
        p.Name, p.Value = k, v
        out.append(p)
    return tuple(out)


def url(path):
    return Path(path).resolve().as_uri()


class Session:
    """soffice --headless on a private profile, driven over a local socket."""

    def __init__(self, profile, port, env=None, fresh=True, extensions=()):
        self.profile = Path(profile)
        if fresh:
            shutil.rmtree(self.profile, ignore_errors=True)
        self.profile.parent.mkdir(parents=True, exist_ok=True)
        environment = dict(os.environ)
        environment.update(env or {})
        environment.setdefault("SAL_USE_VCLPLUGIN", "svp")
        for oxt in extensions:  # install before the office starts
            subprocess.run(["unopkg", "add", "--suppress-license",
                            "-env:UserInstallation=" + self.profile.as_uri(), str(oxt)],
                           check=True, env=environment, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        self.proc = subprocess.Popen(
            ["soffice", "--headless", "--norestore", "--nologo", "--nodefault",
             "-env:UserInstallation=" + self.profile.as_uri(),
             "--accept=socket,host=127.0.0.1,port=%d;urp;" % port],
            env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", local)
        for _ in range(240):
            try:
                self.ctx = resolver.resolve(
                    "uno:socket,host=127.0.0.1,port=%d;urp;StarOffice.ComponentContext" % port)
                break
            except Exception:
                time.sleep(0.25)
        else:
            self.proc.kill()
            raise RuntimeError("LibreOffice did not start")
        self.smgr = self.ctx.ServiceManager
        global _SMGR
        _SMGR = self.smgr
        self.desktop = self.smgr.createInstanceWithContext("com.sun.star.frame.Desktop", self.ctx)

    def open(self, path_or_factory, hidden=True):
        global _SMGR
        _SMGR = self.smgr  # chart helpers create services through the session that owns the document
        target = path_or_factory if path_or_factory.startswith("private:") else url(path_or_factory)
        return self.desktop.loadComponentFromURL(target, "_blank", 0, pv(Hidden=hidden))

    def new(self, kind):
        return self.open({"writer": "private:factory/swriter", "calc": "private:factory/scalc",
                          "impress": "private:factory/simpress"}[kind])

    def from_template(self, path):
        global _SMGR
        _SMGR = self.smgr
        return self.desktop.loadComponentFromURL(url(path), "_blank", 0,
                                                 pv(Hidden=True, AsTemplate=True))

    def save(self, doc, path, filter_name):
        doc.storeToURL(url(path), pv(FilterName=filter_name))

    def pdf(self, doc, path, **opts):
        doc.storeToURL(url(path), pv(FilterName=doc_filter(doc), **opts))

    def fonts(self):
        tk = self.smgr.createInstanceWithContext("com.sun.star.awt.Toolkit", self.ctx)
        dev = tk.createScreenCompatibleDevice(1, 1)
        return sorted({f.Name for f in dev.FontDescriptors})

    def close(self):
        try:
            self.desktop.terminate()
        except Exception:
            pass
        try:
            self.proc.wait(15)
        except Exception:
            self.proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def doc_filter(doc):
    if doc.supportsService("com.sun.star.text.TextDocument"):
        return "writer_pdf_Export"
    if doc.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
        return "calc_pdf_Export"
    return "impress_pdf_Export"


def pdf_to_png(pdf, prefix, dpi=110, first=None, last=None):
    cmd = ["pdftoppm", "-png", "-r", str(dpi)]
    if first:
        cmd += ["-f", str(first)]
    if last:
        cmd += ["-l", str(last)]
    subprocess.run(cmd + [str(pdf), str(prefix)], check=True)


# --- chart construction (used by gallery, templates, tests) ----------------------
def _enum(t, v):
    return uno.Enum(t, v)


def fill_table(sheet, origin_col, origin_row, rows):
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            cell = sheet.getCellByPosition(origin_col + c, origin_row + r)
            if isinstance(v, (int, float)):
                cell.Value = v
            else:
                cell.String = str(v)


def make_chart(doc, sheet, name, kind, range_name, x_mm, y_mm, w_mm, h_mm, title=None,
               data_sheet=None):
    """Create chart `kind` over `range_name` (first row = series names, first
    column = categories). kinds: column, stacked, bar, line, area, pie, donut,
    scatter, combo. Returns the chart2 document model."""
    from com.sun.star.awt import Rectangle
    rng = (data_sheet or sheet).getCellRangeByName(range_name).getRangeAddress()
    rect = Rectangle(x_mm * 100, y_mm * 100, w_mm * 100, h_mm * 100)
    charts = sheet.Charts
    charts.addNewByName(name, rect, (rng,), True, True)
    cdoc = charts.getByName(name).EmbeddedObject
    diagram = cdoc.getFirstDiagram()
    cs = diagram.getCoordinateSystems()[0]
    ct = cs.getChartTypes()[0]
    series = list(ct.getDataSeries())
    def swap():
        cs.setPropertyValue("SwapXAndYAxis", True)

    if kind in ("stacked", "area"):
        for s in series:
            s.setPropertyValue("StackingDirection", _enum("com.sun.star.chart2.StackingDirection", "Y_STACKING"))
    if kind == "bar":
        swap()
    elif kind in ("line", "area", "scatter", "pie", "donut", "combo"):
        service = {"line": "LineChartType", "area": "AreaChartType", "scatter": "ScatterChartType",
                   "pie": "PieChartType", "donut": "PieChartType", "combo": "LineChartType"}[kind]
        if kind == "combo":
            new = _SMGR.createInstance("com.sun.star.chart2." + service)
            moved = series[-1]
            ct.removeDataSeries(moved)
            new.addDataSeries(moved)
            cs.addChartType(new)
        else:
            if kind in ("pie", "donut"):
                series = series[:1]
            new = _SMGR.createInstance("com.sun.star.chart2." + service)
            for s in series:
                new.addDataSeries(s)
            ct.setDataSeries(())
            cs.removeChartType(ct)
            cs.addChartType(new)
            if kind == "donut":
                new.setPropertyValue("UseRings", True)
    if title:
        set_title(cdoc, title)
    return cdoc


def set_title(cdoc, text):
    title = _SMGR.createInstance("com.sun.star.chart2.Title")
    fs = _SMGR.createInstance("com.sun.star.chart2.FormattedString")
    fs.String = text
    title.setText((fs,))
    cdoc.setTitleObject(title)


def list_templates(session):
    """{group title: [template titles]} as the template manager sees them."""
    from com.sun.star.beans import Property
    from com.sun.star.ucb import Command, OpenCommandArgument2
    tpl = session.smgr.createInstanceWithContext("com.sun.star.frame.DocumentTemplates", session.ctx)
    tpl.update()

    def children(content, mode):
        arg = OpenCommandArgument2()
        arg.Mode = mode
        arg.Priority = 0
        arg.Properties = (Property("Title", -1, uno.getTypeByName("string"), 0),)
        result = content.execute(Command("open", -1, uno.Any("com.sun.star.ucb.OpenCommandArgument2", arg)), 0, None)
        rs = result.getStaticResultSet()
        titles = []
        rs.first()
        if rs.isAfterLast() or rs.isBeforeFirst() and not rs.first():
            return []
        while True:
            row = rs
            titles.append((row.getString(1), row.queryContentIdentifier() if False else rs.getContentIdentifier()
                           if False else None))
            if not rs.next():
                break
        return titles
    groups = {}
    ucb = session.smgr.createInstanceWithContext("com.sun.star.ucb.UniversalContentBroker", session.ctx)
    root = tpl.Content
    arg = OpenCommandArgument2()
    arg.Mode = 1  # FOLDERS
    arg.Priority = 0
    arg.Properties = (Property("Title", -1, uno.getTypeByName("string"), 0),)
    res = root.execute(Command("open", -1, uno.Any("com.sun.star.ucb.OpenCommandArgument2", arg)), 0, None)
    rs = res.getStaticResultSet()
    ids = []
    if rs.first():
        while True:
            ids.append((rs.getString(1), rs.queryContentIdentifier()))
            if not rs.next():
                break
    for title, ident in ids:
        content = ucb.queryContent(ident)
        arg2 = OpenCommandArgument2()
        arg2.Mode = 2  # DOCUMENTS
        arg2.Priority = 0
        arg2.Properties = (Property("Title", -1, uno.getTypeByName("string"), 0),)
        r2 = content.execute(Command("open", -1, uno.Any("com.sun.star.ucb.OpenCommandArgument2", arg2)), 0, None)
        rs2 = r2.getStaticResultSet()
        names = []
        if rs2.first():
            while True:
                names.append(rs2.getString(1))
                if not rs2.next():
                    break
        groups[title] = names
    return groups
