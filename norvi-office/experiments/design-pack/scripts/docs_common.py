"""Shared building blocks for the template and sample generators.

Everything here drives a running LibreOffice over UNO (see lab.Session) and
uses fictional content only.
"""
import sys
from pathlib import Path

import uno
from com.sun.star.awt import Point, Size

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "extension"))
sys.path.insert(0, str(HERE.parent))
import chart_styles  # noqa: E402
import lab  # noqa: E402

SANS = "Inter"
DISPLAY = "Inter Display"
SERIF = "Source Serif 4"
MONO = "JetBrains Mono"
CHART_CLSID = "12dcae26-281f-416f-a234-c3086127382e"


def rgb(hexstr):
    return int(hexstr.lstrip("#"), 16)


def enum(t, v):
    return uno.Enum(t, v)


def border(color, width):
    b = uno.createUnoStruct("com.sun.star.table.BorderLine2")
    b.Color = rgb(color)
    b.LineStyle = 0
    b.LineWidth = width
    b.OuterLineWidth = width
    return b


def no_border():
    b = uno.createUnoStruct("com.sun.star.table.BorderLine2")
    b.LineStyle = 32767
    return b


def apply(obj, **props):
    for key, value in props.items():
        setattr(obj, key, value)


def fixed_line(pct):
    ls = uno.createUnoStruct("com.sun.star.style.LineSpacing")
    ls.Mode = 0  # PROP
    ls.Height = pct
    return ls


# --- charts embedded in Writer / Impress --------------------------------------------
def set_chart_data(cdoc, categories, series):
    """series: [(name, [values...])]. Internal data provider only."""
    if cdoc.getFirstDiagram() is None:  # a chart created from its CLSID starts empty
        cdoc.setDiagram(cdoc.createInstance("com.sun.star.chart.BarDiagram"))
    table = cdoc.Data
    table.setData(tuple(tuple(float(s[1][i]) for s in series) for i in range(len(categories))))
    table.setRowDescriptions(tuple(categories))
    table.setColumnDescriptions(tuple(s[0] for s in series))


def convert_chart(cdoc, kind):
    """Switch a chart2 model to `kind` (column, stacked, bar, line, area, pie,
    donut, scatter, combo). Mirrors lab.make_chart for already-created charts."""
    smgr = lab._SMGR
    cs = cdoc.getFirstDiagram().getCoordinateSystems()[0]
    ct = cs.getChartTypes()[0]
    series = list(ct.getDataSeries())
    if kind in ("stacked", "area"):
        for s in series:
            s.setPropertyValue("StackingDirection", enum("com.sun.star.chart2.StackingDirection", "Y_STACKING"))
    if kind == "bar":
        cs.setPropertyValue("SwapXAndYAxis", True)
    elif kind in ("line", "area", "pie", "donut", "combo"):
        service = {"line": "LineChartType", "area": "AreaChartType", "pie": "PieChartType",
                   "donut": "PieChartType", "combo": "LineChartType"}[kind]
        new = smgr.createInstance("com.sun.star.chart2." + service)
        if kind == "combo":
            moved = series[-1]
            ct.removeDataSeries(moved)
            new.addDataSeries(moved)
            cs.addChartType(new)
        else:
            if kind in ("pie", "donut"):
                series = series[:1]
            for s in series:
                new.addDataSeries(s)
            ct.setDataSeries(())
            cs.removeChartType(ct)
            cs.addChartType(new)
            if kind == "donut":
                new.setPropertyValue("UseRings", True)


def writer_chart(doc, cursor, kind, categories, series, width_mm, height_mm, title=None,
                 preset="clean", name="Chart1", dark=False):
    obj = doc.createInstance("com.sun.star.text.TextEmbeddedObject")
    obj.CLSID = CHART_CLSID
    obj.Name = name
    obj.AnchorType = enum("com.sun.star.text.TextContentAnchorType", "AS_CHARACTER")
    obj.Width = width_mm * 100
    obj.Height = height_mm * 100
    doc.Text.insertTextContent(cursor, obj, False)
    cdoc = obj.Model
    set_chart_data(cdoc, categories, series)
    convert_chart(cdoc, kind)
    if title:
        lab.set_title(cdoc, title)
    if preset:
        chart_styles.apply_chart_style(cdoc, preset, dark=dark)
    else:
        cdoc.HasLegend = True  # what a stock chart would show
    return obj, cdoc


def impress_chart(doc, page, kind, rect_mm, categories, series, title=None, preset="clean",
                  dark=False, text_scale=1.0):
    shape = doc.createInstance("com.sun.star.drawing.OLE2Shape")
    shape.CLSID = CHART_CLSID
    page.add(shape)
    x, y, w, h = rect_mm
    shape.Position = Point(x * 100, y * 100)
    shape.Size = Size(w * 100, h * 100)
    cdoc = shape.Model
    set_chart_data(cdoc, categories, series)
    convert_chart(cdoc, kind)
    if title:
        lab.set_title(cdoc, title)
    if preset:
        chart_styles.apply_chart_style(cdoc, preset, dark=dark, background="none",
                                       text_scale=text_scale)
    else:
        cdoc.HasLegend = True
    return shape, cdoc


# --- fictional data -------------------------------------------------------------------
QUARTERS = ["Q1", "Q2", "Q3", "Q4"]
REVENUE = [("Retail", [3.9, 4.4, 4.8, 5.6]), ("Wholesale", [2.6, 2.9, 3.3, 3.5]),
           ("Subscriptions", [1.1, 1.5, 2.0, 2.6])]
