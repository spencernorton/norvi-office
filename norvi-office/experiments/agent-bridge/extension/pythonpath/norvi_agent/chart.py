"""Charts in Calc (from ranges), Writer and Impress (from data): create, change, style, list, delete."""
import re

import uno

from .docs import editing
from .util import ToolError, color, const, enum, length, set_typed, struct

CHART_CLSID = "12dcae26-281f-416f-a234-c3086127382e"
DIAGRAMS = {"column": "BarDiagram", "bar": "BarDiagram", "line": "LineDiagram", "area": "AreaDiagram",
            "pie": "PieDiagram", "donut": "DonutDiagram", "scatter": "XYDiagram", "bubble": "BubbleDiagram",
            "radar": "NetDiagram", "stock": "StockDiagram"}
TEMPLATES = {"combo": "com.sun.star.chart2.template.ColumnWithLine"}
# A calm 12-colour series palette led by the Norvi accent. design-pack/chart_styles.py refines it.
PALETTE = [0x6E5BD6, 0x1F9E89, 0xE58A2B, 0x3B7DD8, 0xD64A6B, 0x7A9A3A, 0x9C6ADE, 0x2BB3C0, 0xC9A227,
           0x5A6B7D, 0xE27D9E, 0x4A9C5B]
STYLES = {
    "clean": {"text": 0x5F5F6B, "title": 0x17171C, "grid": 0xE6E6EC, "axis": 0xC9C9D2, "background": 0xFFFFFF,
              "palette": PALETTE, "fill_transparency": 0, "line_width": 80},
    "soft": {"text": 0x6B6B78, "title": 0x22222A, "grid": 0xEEEEF3, "axis": 0xD6D6DE, "background": 0xFFFFFF,
             "palette": [0x9E92E8, 0x6CC5B5, 0xF2B577, 0x84AEEB, 0xEB8FA6, 0xAFC57E, 0xC3A6EE, 0x7FD3DB,
                         0xE3CB79, 0x96A4B3, 0xF0AFC4, 0x8CC79A], "fill_transparency": 0, "line_width": 70},
    "bold": {"text": 0x3A3A44, "title": 0x0E0E12, "grid": 0xDDDDE4, "axis": 0x9A9AA6, "background": 0xFFFFFF,
             "palette": [0x5B3FD9, 0x00897B, 0xF26B00, 0x1565C0, 0xD81B60, 0x558B2F, 0x8E24AA, 0x00ACC1,
                         0xF9A825, 0x37474F, 0xEC407A, 0x2E7D32], "fill_transparency": 0, "line_width": 110},
    "mono": {"text": 0x5F5F6B, "title": 0x17171C, "grid": 0xE6E6EC, "axis": 0xC9C9D2, "background": 0xFFFFFF,
             "palette": [0x3F2FA3, 0x5A48C4, 0x7666D6, 0x9587E0, 0xB3A9EA, 0xD1CBF4, 0x2C2275, 0x6E5BD6,
                         0xA79CE6, 0x4B3BB5, 0x8576DB, 0xC2B9EF], "fill_transparency": 0, "line_width": 80},
    "dark": {"text": 0xB9B9C6, "title": 0xF2F2F7, "grid": 0x2E2E38, "axis": 0x44444F, "background": 0x16161C,
             "palette": [0x9D8CFF, 0x3FD1B4, 0xFFAE57, 0x6AA8FF, 0xFF7A9A, 0xA8D46B, 0xC7A2FF, 0x5ED8E6,
                         0xF2CF5B, 0x8C9BAE, 0xFF9FC0, 0x79D48E], "fill_transparency": 0, "line_width": 90},
}
FONT = "Inter"
LEGEND = {"bottom": "BOTTOM", "top": "TOP", "left": "LEFT", "right": "RIGHT", "none": "NONE"}


def _font(entry):
    return FONT


# ---------------------------------------------------------------- locating charts

def all_charts(entry):
    """[(name, chart document, container, shape-or-None)] in the document."""
    model = entry.model
    found = []
    if entry.kind == "calc":
        for sheet_name in model.Sheets.getElementNames():
            sheet = model.Sheets.getByName(sheet_name)
            charts = sheet.getCharts()
            for name in charts.getElementNames():
                found.append((name, charts.getByName(name).getEmbeddedObject(), sheet, None))
    elif entry.kind == "writer":
        objects = model.getEmbeddedObjects()
        for name in objects.getElementNames():
            obj = objects.getByName(name)
            if str(obj.CLSID).lower() == CHART_CLSID:
                found.append((name, obj.getEmbeddedObject(), obj, None))
    elif entry.kind in ("impress", "draw"):
        pages = model.getDrawPages()
        for p in range(pages.getCount()):
            page = pages.getByIndex(p)
            for i in range(page.getCount()):
                shape = page.getByIndex(i)
                if shape.getShapeType().endswith("OLE2Shape"):
                    try:
                        if str(shape.CLSID).lower() == CHART_CLSID:
                            found.append((shape.Name or shape.PersistName, shape.Model, page, shape))
                    except Exception:
                        continue
    return found


def chart_by_name(entry, name):
    charts = all_charts(entry)
    if not charts:
        raise ToolError("This document has no charts.")
    if name is None:
        if len(charts) == 1:
            return charts[0]
        raise ToolError("Several charts exist; name one: " + ", ".join(c[0] for c in charts))
    for item in charts:
        if item[0] == name or item[0].lower() == str(name).lower():
            return item
    raise ToolError(f"No chart named {name!r}. Charts: {', '.join(c[0] for c in charts)}")


def chart_shape(entry, name):
    """The draw shape holding a chart (for rendering)."""
    model = entry.model
    if entry.kind == "calc":
        for sheet_name in model.Sheets.getElementNames():
            page = model.Sheets.getByName(sheet_name).getDrawPage()
            for i in range(page.getCount()):
                shape = page.getByIndex(i)
                try:
                    if shape.getShapeType().endswith("OLE2Shape") and shape.PersistName == name:
                        return shape
                except Exception:
                    continue
    if entry.kind in ("impress", "draw"):
        return chart_by_name(entry, name)[3]
    if entry.kind == "writer":
        return chart_by_name(entry, name)[2]
    return None


def kind_of(chart_doc):
    try:
        diagram = chart_doc.getDiagram().getDiagramType()
    except Exception:
        return "chart"
    short = diagram.rsplit(".", 1)[-1].replace("Diagram", "").lower()
    mapping = {"bar": "column", "xy": "scatter", "net": "radar"}
    kind = mapping.get(short, short)
    if kind == "column":
        try:
            if chart_doc.getFirstDiagram().getCoordinateSystems()[0].SwapXAndYAxis:
                kind = "bar"
        except Exception:
            pass
    return kind


# ---------------------------------------------------------------- configuring

def set_type(chart_doc, kind, stacked=None):
    if kind in TEMPLATES:
        manager = chart_doc.getChartTypeManager()
        template = manager.createInstance(TEMPLATES[kind])
        template.changeDiagram(chart_doc.getFirstDiagram())
        return
    if kind not in DIAGRAMS:
        raise ToolError(f"Chart type: {', '.join(list(DIAGRAMS) + list(TEMPLATES))}.")
    chart_doc.setDiagram(chart_doc.createInstance("com.sun.star.chart." + DIAGRAMS[kind]))
    if kind in ("column", "bar"):
        try:
            chart_doc.getFirstDiagram().getCoordinateSystems()[0].SwapXAndYAxis = kind == "bar"
        except Exception:
            chart_doc.getDiagram().Vertical = kind == "bar"


def series_list(chart_doc):
    out = []
    try:
        for system in chart_doc.getFirstDiagram().getCoordinateSystems():
            for chart_type in system.getChartTypes():
                out.extend(chart_type.getDataSeries())
    except Exception:
        pass
    return out


def configure(chart_doc, kind, args):
    diagram = chart_doc.getDiagram()
    if args.get("stacked") is not None:
        value = args["stacked"]
        try:
            diagram.Stacked = bool(value) and value != "percent" or value == "percent"
            diagram.Percent = value == "percent"
        except Exception:
            pass
    if args.get("series_in"):
        diagram.DataRowSource = enum("com.sun.star.chart.ChartDataRowSource",
                                     "ROWS" if args["series_in"] == "rows" else "COLUMNS")
    for key, has, getter in (("title", "HasMainTitle", "getTitle"), ("subtitle", "HasSubTitle", "getSubTitle")):
        if args.get(key) is not None:
            chart_doc.setPropertyValue(has, bool(args[key]))
            if args[key]:
                getattr(chart_doc, getter)().setPropertyValue("String", args[key])
    for key, has, getter in (("x_title", "HasXAxisTitle", "getXAxisTitle"),
                             ("y_title", "HasYAxisTitle", "getYAxisTitle")):
        if args.get(key) is not None:
            try:
                diagram.setPropertyValue(has, bool(args[key]))
                if args[key]:
                    getattr(diagram, getter)().setPropertyValue("String", args[key])
            except Exception:
                pass
    if args.get("legend"):
        if args["legend"] == "none":
            chart_doc.HasLegend = False
        else:
            chart_doc.HasLegend = True
            chart_doc.getLegend().Alignment = enum("com.sun.star.chart.ChartLegendPosition", LEGEND[args["legend"]])
    if kind in ("line", "scatter", "radar"):
        if args.get("smooth") is not None:
            try:
                diagram.SplineType = 1 if args["smooth"] else 0
            except Exception:
                pass
        if args.get("markers") is not None:
            try:
                diagram.SymbolType = const("com.sun.star.chart.ChartSymbolType.AUTO" if args["markers"]
                                           else "com.sun.star.chart.ChartSymbolType.NONE")
            except Exception:
                pass
    labels = args.get("labels")
    if labels:
        for series in series_list(chart_doc):
            label = struct("com.sun.star.chart2.DataPointLabel", ShowNumber=labels == "value",
                           ShowNumberInPercent=labels == "percent", ShowCategoryName=labels == "category",
                           ShowLegendSymbol=False)
            series.Label = label
    if args.get("colors"):
        colours = [color(c) for c in args["colors"]]
        paint(chart_doc, kind, colours)


def paint(chart_doc, kind, colours):
    series = series_list(chart_doc)
    if kind in ("pie", "donut"):
        for s in series:
            try:
                s.VaryColorsByPoint = True
            except Exception:
                pass
            for i in range(_point_count(s)):
                try:
                    point = s.getDataPointByIndex(i)
                except Exception:
                    break
                if point is None:
                    break
                point.setPropertyValue("Color", colours[i % len(colours)])
        return
    for i, s in enumerate(series):
        s.setPropertyValue("Color", colours[i % len(colours)])


def _point_count(series):
    try:
        sequences = series.getDataSequences()
        for sequence in sequences:
            values = sequence.getValues()
            if values is not None and values.getRole() == "values-y":
                return len(values.getData())
        return len(sequences[0].getValues().getData()) if sequences else 0
    except Exception:
        return 0


def style(entry, chart_doc, kind, preset="clean"):
    """The Norvi look: no wall or frame, hairline grid, quiet axes, clear title, palette, tuned bars/lines."""
    if preset in (None, "none"):
        return
    try:
        from . import chart_styles as design  # vendored from design-pack at build time
    except ImportError:
        design = None
    if design is not None:
        name = "clean" if preset == "dark" else preset
        if name not in design.PRESETS:
            raise ToolError(f"Chart style presets: {', '.join(design.PRESETS)}, dark, none.")
        design.apply_chart_style(chart_doc, name, dark=preset == "dark")
        return
    spec = STYLES.get(preset)
    if spec is None:
        raise ToolError(f"Chart style presets: {', '.join(STYLES)}, none.")
    font = _font(entry)
    area = chart_doc.getArea()
    area.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
    area.FillColor = spec["background"]
    area.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
    diagram = chart_doc.getDiagram()
    for part in ("Wall", "Floor"):
        try:
            surface = getattr(diagram, "get" + part)()
            surface.FillStyle = enum("com.sun.star.drawing.FillStyle", "NONE")
            surface.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
        except Exception:
            pass
    texts = []
    if chart_doc.HasMainTitle:
        title = chart_doc.getTitle()
        for prop, value in (("CharFontName", font), ("CharHeight", 13.0), ("CharWeight", 150.0),
                            ("CharColor", spec["title"])):
            try:
                set_typed(title, prop, value)
            except Exception:
                pass
    if chart_doc.HasSubTitle:
        texts.append(chart_doc.getSubTitle())
    if chart_doc.HasLegend:
        legend = chart_doc.getLegend()
        legend.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
        legend.FillStyle = enum("com.sun.star.drawing.FillStyle", "NONE")
        texts.append(legend)
    if kind not in ("pie", "donut"):
        for axis_name, grid_name, has_grid in (("XAxis", "XMainGrid", "HasXAxisGrid"),
                                               ("YAxis", "YMainGrid", "HasYAxisGrid")):
            try:
                axis = getattr(diagram, "get" + axis_name)()
                texts.append(axis)
                value_axis = (axis_name == "YAxis") != (kind == "bar")
                axis.LineColor = spec["axis"]
                set_typed(axis, "LineWidth", 0)
                if value_axis:
                    axis.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
                    axis.Marks = 0
                diagram.setPropertyValue(has_grid, value_axis)
                if value_axis:
                    grid = getattr(diagram, "get" + grid_name)()
                    grid.LineColor = spec["grid"]
                    set_typed(grid, "LineWidth", 0)
                    grid.LineStyle = enum("com.sun.star.drawing.LineStyle", "SOLID")
            except Exception:
                continue
        for title_name, getter in (("XAxisTitle", "getXAxisTitle"), ("YAxisTitle", "getYAxisTitle")):
            try:
                if diagram.getPropertyValue("Has" + title_name):
                    texts.append(getattr(diagram, getter)())
            except Exception:
                pass
    for text in texts:
        for prop, value in (("CharFontName", font), ("CharHeight", 9.0), ("CharColor", spec["text"])):
            try:
                set_typed(text, prop, value)
            except Exception:
                pass
    paint(chart_doc, kind, spec["palette"])
    for s in series_list(chart_doc):
        try:
            if kind in ("line", "scatter", "radar"):
                set_typed(s, "LineWidth", spec["line_width"])
            elif kind in ("pie", "donut"):
                s.BorderColor = spec["background"]
                set_typed(s, "BorderWidth", 50)
                s.BorderStyle = enum("com.sun.star.drawing.LineStyle", "SOLID")
            else:
                s.BorderStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
        except Exception:
            pass
    if kind in ("column", "bar", "combo"):
        try:
            for chart_type in chart_doc.getFirstDiagram().getCoordinateSystems()[0].getChartTypes():
                if "Column" in chart_type.getChartType() or "Bar" in chart_type.getChartType():
                    uno.invoke(chart_type, "setPropertyValue", ("GapWidthSequence", uno.Any("[]long", (60,))))
                    uno.invoke(chart_type, "setPropertyValue", ("OverlapSequence", uno.Any("[]long", (0,))))
        except Exception:
            pass


# ---------------------------------------------------------------- creation

def _rect(entry, args, anchor_position=None):
    x = length(args.get("x")) if args.get("x") is not None else (anchor_position.X if anchor_position else 1000)
    y = length(args.get("y")) if args.get("y") is not None else (anchor_position.Y if anchor_position else 1000)
    width = length(args.get("width")) if args.get("width") is not None else 16000
    height = length(args.get("height")) if args.get("height") is not None else 9000
    return struct("com.sun.star.awt.Rectangle", X=x, Y=y, Width=width, Height=height)


def _data_grid(args):
    data = args.get("data")
    if not isinstance(data, list) or len(data) < 2 or not all(isinstance(r, list) for r in data):
        raise ToolError("data must be a grid: first row series names (first cell blank), then one row per "
                        "category: [label, value, value…].")
    series = [str(v) for v in data[0][1:]]
    categories = [str(r[0]) for r in data[1:]]
    rows = tuple(tuple(float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
                       for v in r[1:len(series) + 1]) for r in data[1:])
    return series, categories, rows


def _snapshot(chart_doc):
    try:
        data = chart_doc.getData()
        return data.getData(), data.getRowDescriptions(), data.getColumnDescriptions()
    except Exception:
        return None


def _restore(chart_doc, snapshot):
    rows, categories, series = snapshot
    data = chart_doc.getData()
    data.setData(rows)
    data.setRowDescriptions(categories)
    data.setColumnDescriptions(series)


def _fill_internal(chart_doc, args):
    series, categories, rows = _data_grid(args)
    data = chart_doc.getData()
    data.setData(rows)
    data.setRowDescriptions(tuple(categories))
    data.setColumnDescriptions(tuple(series))


def create(entry, args):
    model = entry.model
    kind = args.get("type") or "column"
    name = args.get("chart") or None
    with editing(entry, f"Insert {kind} chart", lock=False):
        if entry.kind == "calc":
            from .calc import resolve
            sheet, rng, text = resolve(entry, args.get("range") or args.get("target_range") or "used", "used")
            address = rng.getRangeAddress()
            anchor = None
            if args.get("target"):
                _, anchor_cell, _ = resolve(entry, args["target"])
                anchor = anchor_cell.getCellByPosition(0, 0).Position
            else:
                after = sheet.getCellByPosition(address.EndColumn + 2, address.StartRow)
                anchor = after.Position
            charts = sheet.getCharts()
            name = name or _unique(charts, "Chart")
            charts.addNewByName(name, _rect(entry, args, anchor), (address,), True, True)
            chart_doc = charts.getByName(name).getEmbeddedObject()
        elif entry.kind == "writer":
            from .writer import resolve as wresolve, _block_boundary
            obj = model.createInstance("com.sun.star.text.TextEmbeddedObject")
            obj.CLSID = CHART_CLSID
            obj.AnchorType = enum("com.sun.star.text.TextContentAnchorType", "AT_PARAGRAPH")
            t = wresolve(entry, args.get("target"), "end")
            if t.kind == "point" and t.label == "end":
                cursor = model.Text.createTextCursorByRange(model.Text.getEnd())
                model.Text.insertControlCharacter(cursor, 0, False)
            else:
                cursor, marker, _ = _block_boundary(entry, t, "after")
                if marker is not None:
                    model.Text.removeTextContent(marker)
            model.Text.insertTextContent(cursor, obj, False)
            rect = _rect(entry, args)
            obj.Width, obj.Height = rect.Width, rect.Height
            obj.HoriOrient = const("com.sun.star.text.HoriOrientation.CENTER")
            if name:
                obj.setName(name)
            name = obj.getName()
            chart_doc = obj.getEmbeddedObject()
            # The type must come first: replacing the diagram after setData leaves a chart with no series.
            set_type(chart_doc, kind)
            _fill_internal(chart_doc, args)
        elif entry.kind in ("impress", "draw"):
            from .draw import page_at
            number = None
            if args.get("target"):
                match = re.search(r"(\d+)", args["target"])
                number = int(match.group(1)) if match else None
            _, page = page_at(entry, number)
            shape = model.createInstance("com.sun.star.drawing.OLE2Shape")
            page.add(shape)
            shape.CLSID = CHART_CLSID
            rect = _rect(entry, args)
            if args.get("x") is None and args.get("width") is None:
                rect.Width = int(page.Width * 0.8)
                rect.Height = int(page.Height * 0.62)
                rect.X = (page.Width - rect.Width) // 2
                rect.Y = int(page.Height * 0.25)
            shape.setPosition(struct("com.sun.star.awt.Point", X=rect.X, Y=rect.Y))
            shape.setSize(struct("com.sun.star.awt.Size", Width=rect.Width, Height=rect.Height))
            if name:
                shape.Name = name
            chart_doc = shape.Model
            set_type(chart_doc, kind)
            _fill_internal(chart_doc, args)
            name = shape.Name or shape.PersistName
        else:
            raise ToolError("Charts need a Calc, Writer or Impress document.")
        if entry.kind == "calc":
            set_type(chart_doc, kind)
        configure(chart_doc, kind, args)
        style(entry, chart_doc, kind, args.get("style") or "clean")
        if args.get("colors"):
            paint(chart_doc, kind, [color(c) for c in args["colors"]])
    return {"text": f"Created {kind} chart {name!r}. Check it with doc_render target=chart:{name}"
                    if entry.kind == "calc" else f"Created {kind} chart {name!r}."}


def _unique(container, base):
    n = 1
    while container.hasByName(f"{base}{n}"):
        n += 1
    return f"{base}{n}"


def tool(entry, args):
    action = args["action"]
    if action == "list":
        charts = all_charts(entry)
        lines = []
        for name, chart_doc, container, _ in charts:
            detail = ""
            if entry.kind == "calc":
                try:
                    from .calc import label
                    sheet = container
                    ranges = sheet.getCharts().getByName(name).getRanges()
                    detail = " · data " + ", ".join(
                        label(entry.model, sheet.getCellRangeByPosition(r.StartColumn, r.StartRow, r.EndColumn, r.EndRow))
                        for r in ranges)
                except Exception:
                    pass
            title = chart_doc.getTitle().getPropertyValue("String") if chart_doc.HasMainTitle else ""
            lines.append(f"- {name}: {kind_of(chart_doc)}" + (f" {title!r}" if title else "") + detail)
        return {"text": f"{len(charts)} chart(s)\n" + "\n".join(lines)}
    if action == "create":
        return create(entry, args)
    name, chart_doc, container, shape = chart_by_name(entry, args.get("chart"))
    with editing(entry, f"Chart {action}", lock=False):
        if action == "delete":
            if entry.kind == "calc":
                container.getCharts().removeByName(name)
            elif entry.kind == "writer":
                container.getAnchor().getText().removeTextContent(container)
            else:
                container.remove(shape)
            return {"text": f"Deleted chart {name}."}
        kind = args.get("type") or kind_of(chart_doc)
        if action == "update":
            if args.get("type"):
                internal = _snapshot(chart_doc) if entry.kind != "calc" else None
                set_type(chart_doc, kind)
                if internal is not None and args.get("data") is None:
                    _restore(chart_doc, internal)
            if entry.kind == "calc" and args.get("range"):
                from .calc import resolve
                _, rng, _ = resolve(entry, args["range"])
                container.getCharts().getByName(name).setRanges((rng.getRangeAddress(),))
            elif args.get("data") is not None:
                _fill_internal(chart_doc, args)
            configure(chart_doc, kind, args)
            if args.get("style") or args.get("type"):
                style(entry, chart_doc, kind, args.get("style") or "clean")
            if any(args.get(k) is not None for k in ("x", "y", "width", "height")):
                target = shape or (container if entry.kind == "writer" else chart_shape(entry, name))
                if target is not None:
                    from .draw import apply_geometry
                    apply_geometry(target, args)
            return {"text": f"Updated chart {name} ({kind})."}
        if action == "style":
            style(entry, chart_doc, kind, args.get("style") or "clean")
            if args.get("colors"):
                paint(chart_doc, kind, [color(c) for c in args["colors"]])
            return {"text": f"Styled chart {name} with {args.get('style') or 'clean'}."}
    raise ToolError(f"Unknown chart action {action!r}.")
