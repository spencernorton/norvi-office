"""Norvi chart styles: one call restyles a LibreOffice chart.

    from chart_styles import apply_chart_style
    apply_chart_style(chart_document, "clean")            # light, default
    apply_chart_style(chart_document, "soft")
    apply_chart_style(chart_document, "bold", dark=True)

`chart_document` is the chart2 model (XChartDocument). It is the same object
wherever the chart lives:

* Calc    sheet.Charts.getByName(n).EmbeddedObject
* Writer  text_embedded_object.EmbeddedObject
* Impress ole2_shape.Model

The module is dependency free (standard library; `uno` is imported lazily, only
for two enum and struct constructors), has no side effects on import, and never
raises for a property a chart type does not have: it returns a report instead.

Presets
    clean  quiet default: validated categorical palette, hairline grid.
    soft   the same hues lightened toward the surface, thinner marks.
    bold   saturated hues, heavier marks, round markers with a surface ring.
    mono   shades of one accent (default Norvi lavender), light to dark.

Design rules applied (all presets): no wall or floor fill or border, hairline
major gridlines only, no tick marks, no 3D, no gradients, quiet axis text,
left-aligned title, legend whenever there are two or more series, a surface
gap between touching fills (stacked columns/areas, pie slices).

The series palette is the one validated in design_data.py (twelve slots,
fixed order). Colours are assigned by series position, never cycled by hue;
under twelve series the order holds, beyond that it repeats.
"""

__all__ = ["apply_chart_style", "PRESETS", "series_palette", "chart_kind"]

# --- tokens (kept in step with design_data.py by tests) ------------------------
SERIES_LIGHT = (
    "#6A4CE2", "#F47230", "#00B894", "#EC4647", "#257DE0", "#008A17",
    "#EE7FAC", "#F2A600", "#1FA3C7", "#7A9A1F", "#B34AB0", "#A8541F",
)
SERIES_DARK = (
    "#9887EF", "#E76624", "#00A888", "#EB6263", "#338CED", "#0AAC23",
    "#E24D8B", "#D28E05", "#1FA3C7", "#80A024", "#C05CC0", "#C0652B",
)
SURFACE = {False: "#FFFFFF", True: "#1C1C22"}
INK = {False: "#25222F", True: "#ECECF1"}
MUTED = {False: "#6B6B76", True: "#A5A5B3"}
HAIR = {False: "#E3E1EA", True: "#34343F"}
BASELINE = {False: "#B9B6C6", True: "#555566"}
ACCENT = {False: "#6A4CE2", True: "#9887EF"}

# Heights are points, widths 1/100 mm (LibreOffice units).
PRESETS = {
    "clean": dict(line=56, marker=0, gap=70, overlap=-8, tint=0.0, area_alpha=18,
                  title=13, text=9, grid=True),
    "soft": dict(line=44, marker=0, gap=90, overlap=-10, tint=0.28, area_alpha=30,
                 title=13, text=9, grid=True),
    "bold": dict(line=88, marker=230, gap=45, overlap=-6, tint=0.0, area_alpha=8,
                 title=14, text=9.5, grid=True),
    "mono": dict(line=56, marker=0, gap=70, overlap=-8, tint=0.0, area_alpha=18,
                 title=13, text=9, grid=True),
}

FONT = "Inter"
_BOLD = 150.0
_SEMIBOLD = 110.0


# --- colour helpers -----------------------------------------------------------
def _rgb(hexstr):
    h = hexstr.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _int(hexstr):
    r, g, b = _rgb(hexstr)
    return (r << 16) | (g << 8) | b


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(c))) for c in rgb)


def _mix(a, b, t):
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(x + (y - x) * t for x, y in zip(ra, rb)))


def series_palette(preset="clean", dark=False, count=12, accent=None):
    """Return `count` '#RRGGBB' colours for a preset (pure function)."""
    cfg = PRESETS[preset]
    surface = SURFACE[dark]
    if preset == "mono":
        base = accent or ACCENT[dark]
        # Light surface: dark -> light. Dark surface: light -> dark. Never
        # reach the surface colour, so the last mark stays visible.
        ends = (_mix(base, "#000000", 0.35), _mix(base, surface, 0.62)) if not dark else \
               (_mix(base, "#FFFFFF", 0.45), _mix(base, surface, 0.55))
        n = max(count, 1)
        return [_mix(ends[0], ends[1], i / (n - 1) if n > 1 else 0.0) for i in range(n)]
    src = SERIES_DARK if dark else SERIES_LIGHT
    cols = [src[i % len(src)] for i in range(count)]
    if cfg["tint"]:
        cols = [_mix(c, surface, cfg["tint"]) for c in cols]
    return cols


# --- tolerant property access ---------------------------------------------------
_NUMERIC = {"float", "double", "byte", "short", "unsigned short", "long", "unsigned long", "hyper"}


def _typed(obj, name, value):
    """`value` as a UNO Any of the property's declared numeric type, or None to pass it as is.

    Chart2 objects store values without converting them. A Python float arrives as a double, so
    CharHeight or CharWeight (declared float) then makes the xlsx and pptx export fail with
    IOException 0xc10 in LibreOffice 26.2.7; ODF saves are unaffected.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        info = obj.getPropertySetInfo()
        if not info.hasPropertyByName(name):
            return None
        type_name = info.getPropertyByName(name).Type.typeName
    except Exception:
        return None
    if type_name not in _NUMERIC:
        return None
    import uno
    return uno.Any(type_name, float(value) if type_name in ("float", "double") else int(round(value)))


def _set(obj, report, **props):
    """Set properties one by one; remember the ones the object refused."""
    if obj is None:
        return False
    ok = True
    for name, value in props.items():
        try:
            if hasattr(obj, "setPropertyValue"):
                typed = _typed(obj, name, value)
                if typed is not None:
                    import uno
                    uno.invoke(obj, "setPropertyValue", (name, typed))
                else:
                    obj.setPropertyValue(name, value)
            else:  # chart2 data points are introspected objects, not XPropertySet
                setattr(obj, name, value)
        except Exception:  # unknown property or wrong type for this chart type
            report.setdefault("skipped", set()).add(name)
            ok = False
    return ok


def _get(obj, name, default=None):
    try:
        if hasattr(obj, "getPropertyValue"):
            return obj.getPropertyValue(name)
        return getattr(obj, name)
    except Exception:
        return default


def _call(obj, method, *args):
    try:
        return getattr(obj, method)(*args)
    except Exception:
        return None


# --- chart introspection ---------------------------------------------------------
def _chart_types(diagram):
    out = []
    for cs in (_call(diagram, "getCoordinateSystems") or ()):
        for ct in (_call(cs, "getChartTypes") or ()):
            out.append((cs, ct))
    return out


def chart_kind(chart_document):
    """A short description: 'column', 'bar', 'line', 'area', 'pie', 'donut',
    'scatter', 'combo', ... Useful for galleries and tests."""
    diagram = _call(chart_document, "getFirstDiagram")
    pairs = _chart_types(diagram) if diagram else []
    kinds = []
    for cs, ct in pairs:
        name = (_call(ct, "getChartType") or "").rsplit(".", 1)[-1].replace("ChartType", "")
        if name == "Column":
            name = "bar" if _get(cs, "SwapXAndYAxis", False) else "column"
        elif name == "Pie":
            name = "donut" if _get(ct, "UseRings", False) else "pie"
        kinds.append(name.lower())
    if len(set(kinds)) > 1:
        return "combo"
    return kinds[0] if kinds else "unknown"


def _enum(type_name, value):
    import uno  # lazy: keeps import side-effect free
    return uno.Enum(type_name, value)


def _struct(type_name, **fields):
    import uno
    s = uno.createUnoStruct(type_name)
    for k, v in fields.items():
        setattr(s, k, v)
    return s


def _point_count(series):
    for seq in (_call(series, "getDataSequences") or ()):
        values = _call(seq, "getValues")
        data = _call(values, "getData") if values is not None else None
        if data:
            return len(data)
    return 12


# --- the style -------------------------------------------------------------------
def apply_chart_style(chart_document, preset="clean", *, dark=False, accent=None,
                      font=FONT, title_text=None, background="auto", text_scale=1.0):
    """Restyle `chart_document` in place. Returns a report dict:
    {'preset', 'dark', 'kind', 'series', 'skipped': [...]}.

    `accent` (e.g. '#2F6FEB') only affects the 'mono' preset. `title_text`
    sets the chart title when given; an existing title is restyled either way.
    `background`: 'auto' paints the dark surface only for dark charts, 'none'
    leaves the chart transparent (use on slides whose own background shows
    through), or a '#RRGGBB' colour. `text_scale` multiplies every type size
    (1.6 suits a slide).
    """
    if preset not in PRESETS:
        raise ValueError("unknown chart preset %r (use one of %s)" % (preset, ", ".join(PRESETS)))
    cfg = dict(PRESETS[preset])
    cfg["title"] *= text_scale
    cfg["text"] *= text_scale
    report = {"preset": preset, "dark": dark, "series": 0}
    surface, ink, muted = SURFACE[dark], INK[dark], MUTED[dark]
    diagram = _call(chart_document, "getFirstDiagram")
    if diagram is None:
        report["skipped"] = ["no diagram"]
        return report
    report["kind"] = chart_kind(chart_document)

    # Page, wall, floor: nothing painted except the dark surface.
    page = _call(chart_document, "getPageBackground")
    paint = None if background == "none" else (background if background != "auto" else
                                               (surface if dark else None))
    if paint:
        _set(page, report, FillStyle=_enum("com.sun.star.drawing.FillStyle", "SOLID"),
             FillColor=_int(paint), FillTransparence=0,
             LineStyle=_enum("com.sun.star.drawing.LineStyle", "NONE"))
    else:
        _set(page, report, FillStyle=_enum("com.sun.star.drawing.FillStyle", "NONE"),
             LineStyle=_enum("com.sun.star.drawing.LineStyle", "NONE"))
    for part in ("getWall", "getFloor"):
        _set(_call(diagram, part), report,
             FillStyle=_enum("com.sun.star.drawing.FillStyle", "NONE"),
             LineStyle=_enum("com.sun.star.drawing.LineStyle", "NONE"))
    _set(diagram, report, RightAngledAxes=True, Perspective=0)

    pairs = _chart_types(diagram)
    total_series = sum(len(_call(ct, "getDataSeries") or ()) for _, ct in pairs)
    report["series"] = total_series
    colors = series_palette(preset, dark, max(total_series, 1), accent)
    LS = "com.sun.star.drawing.LineStyle"
    FS = "com.sun.star.drawing.FillStyle"

    index = 0
    for cs, ct in pairs:
        kind = (_call(ct, "getChartType") or "").rsplit(".", 1)[-1]
        series_list = list(_call(ct, "getDataSeries") or ())
        is_pie = kind == "PieChartType"
        stacked_hint = False
        if kind == "ColumnChartType":
            _set(ct, report, GapwidthSequence=(cfg["gap"], cfg["gap"]),
                 OverlapSequence=(cfg["overlap"], cfg["overlap"]))
        for series in series_list:
            col = colors[index % len(colors)]
            index += 1
            if is_pie:
                _style_pie_series(series, cfg, dark, preset, accent, report)
                continue
            if kind in ("LineChartType", "ScatterChartType", "NetChartType"):
                _set(series, report, Color=_int(col), LineStyle=_enum(LS, "SOLID"),
                     LineWidth=cfg["line"], FillStyle=_enum(FS, "NONE"))
                _style_symbols(series, kind, cfg, col, surface, report)
            elif kind == "AreaChartType":
                _set(series, report, Color=_int(col), FillStyle=_enum(FS, "SOLID"),
                     FillColor=_int(col), Transparency=cfg["area_alpha"],
                     LineStyle=_enum(LS, "SOLID"), BorderColor=_int(col),
                     BorderWidth=cfg["line"], LineWidth=cfg["line"])
            else:  # columns, bars, candlesticks, bubbles: solid, surface edge
                _set(series, report, Color=_int(col), FillStyle=_enum(FS, "SOLID"),
                     FillColor=_int(col), Transparency=0,
                     BorderStyle=_enum(LS, "NONE"), LineStyle=_enum(LS, "NONE"))
                if kind == "BubbleChartType":
                    _set(series, report, Transparency=18, BorderStyle=_enum(LS, "SOLID"),
                         BorderColor=_int(surface), BorderWidth=0)
        # Stacked / percent stacked touching fills get a surface gap.
        if series_list and kind in ("ColumnChartType", "AreaChartType") and total_series > 1:
            if _get(series_list[0], "StackingDirection") is not None:
                direction = str(_get(series_list[0], "StackingDirection"))
                stacked_hint = "Y_STACKING" in direction
            if stacked_hint:
                for series in series_list:
                    _set(series, report, BorderStyle=_enum(LS, "SOLID"),
                         BorderColor=_int(surface), BorderWidth=35,
                         LineStyle=_enum(LS, "SOLID"), LineColor=_int(surface))
        if is_pie:
            _set(ct, report, UseRings=_get(ct, "UseRings", False))

    _style_axes(cs if pairs else None, diagram, cfg, dark, font, report)
    _style_title(chart_document, cfg, ink, font, title_text, report)
    _style_legend(chart_document, diagram, cfg, muted, total_series, pairs, font, report)
    _style_data_labels(pairs, cfg, muted, font, report)
    if "skipped" in report:
        report["skipped"] = sorted(report["skipped"])
    return report


def _style_symbols(series, kind, cfg, col, surface, report):
    SY = "com.sun.star.chart2.SymbolStyle"
    size = cfg["marker"] or (180 if kind == "ScatterChartType" else 0)
    if kind == "ScatterChartType":
        # Scatter reads as points: no connecting line, round marker with a ring.
        _set(series, report, LineStyle=_enum("com.sun.star.drawing.LineStyle", "NONE"))
        size = size or 190
    if size:
        sym = _struct("com.sun.star.chart2.Symbol",
                      Style=_enum(SY, "STANDARD"), StandardSymbol=8,
                      Size=_struct("com.sun.star.awt.Size", Width=size, Height=size),
                      BorderColor=_int(surface), FillColor=_int(col))
    else:
        sym = _struct("com.sun.star.chart2.Symbol", Style=_enum(SY, "NONE"))
    _set(series, report, Symbol=sym)


def _style_pie_series(series, cfg, dark, preset, accent, report):
    LS = "com.sun.star.drawing.LineStyle"
    FS = "com.sun.star.drawing.FillStyle"
    n = _point_count(series)
    cols = series_palette(preset, dark, n, accent)
    surface = SURFACE[dark]
    _set(series, report, VaryColorsByPoint=True)
    for i in range(n):
        point = _call(series, "getDataPointByIndex", i)
        _set(point, report, Color=_int(cols[i]), FillStyle=_enum(FS, "SOLID"),
             FillColor=_int(cols[i]), BorderStyle=_enum(LS, "SOLID"),
             BorderColor=_int(surface), BorderWidth=60, LineStyle=_enum(LS, "SOLID"),
             LineColor=_int(surface), LineWidth=60, Offset=0.0)


def _style_axes(cs, diagram, cfg, dark, font, report):
    if cs is None:
        return
    LS = "com.sun.star.drawing.LineStyle"
    muted, hair, base = MUTED[dark], HAIR[dark], BASELINE[dark]
    dims = _get(cs, "DimensionCount", 2) or 2
    for dim in range(min(dims, 2)):
        for idx in (0, 1):
            axis = _call(cs, "getAxisByDimension", dim, idx)
            if axis is None:
                continue
            is_value = (dim == 1) if not _get(cs, "SwapXAndYAxis", False) else (dim == 1)
            # Scatter and bubble charts have value axes on both dimensions.
            kind = _call(cs.getChartTypes()[0], "getChartType") or ""
            both_values = kind.endswith("ScatterChartType") or kind.endswith("BubbleChartType")
            _set(axis, report, CharFontName=font, CharHeight=float(cfg["text"]),
                 CharColor=_int(muted), CharWeight=100.0,
                 MajorTickmarks=0, MinorTickmarks=0)
            if is_value or both_values:
                # Hide the axis line; the hairline gridlines carry the scale.
                _set(axis, report, LineStyle=_enum(LS, "NONE"))
            else:
                _set(axis, report, LineStyle=_enum(LS, "SOLID"), LineColor=_int(base),
                     LineWidth=0)
            grid = _call(axis, "getGridProperties")
            if grid is not None and idx == 0:
                if (is_value or both_values) and cfg["grid"]:
                    _set(grid, report, LineStyle=_enum(LS, "SOLID"),
                         LineColor=_int(hair), LineWidth=0, LineTransparence=0)
                else:
                    _set(grid, report, LineStyle=_enum(LS, "NONE"))
            elif grid is not None:
                _set(grid, report, LineStyle=_enum(LS, "NONE"))
            minor = _call(axis, "getSubGridProperties")
            if minor is not None:
                _set(minor, report, LineStyle=_enum(LS, "NONE"))
            title = _call(axis, "getTitleObject") if hasattr(axis, "getTitleObject") else None
            _style_formatted(title, float(cfg["text"]), muted, font, 100.0, report)


def _style_formatted(title, height, color, font, weight, report):
    """Restyle every formatted string of an XTitle."""
    if title is None:
        return
    for fs in (_call(title, "getText") or ()):
        _set(fs, report, CharFontName=font, CharHeight=float(height),
             CharColor=_int(color), CharWeight=float(weight))


def _style_title(chart_document, cfg, ink, font, title_text, report):
    title = _call(chart_document, "getTitleObject")
    if title is None and title_text:
        return  # creating a title needs a service manager; the caller owns that
    if title is None:
        return
    if title_text:
        fs = _call(title, "getText")
        if fs:
            _call(fs[0], "setString", title_text)
    _style_formatted(title, float(cfg["title"]), ink, font, _SEMIBOLD, report)
    pos = _struct("com.sun.star.chart2.RelativePosition", Primary=0.0, Secondary=0.0,
                  Anchor=_enum("com.sun.star.drawing.Alignment", "TOP_LEFT"))
    _set(title, report, RelativePosition=pos)


def _style_legend(chart_document, diagram, cfg, muted, total_series, pairs, font, report):
    pie = any((_call(ct, "getChartType") or "").endswith("PieChartType") for _, ct in pairs)
    show = total_series >= 2 or pie
    legend = _call(diagram, "getLegend")
    if legend is None and show:
        # No legend object yet: the legacy switch creates one.
        _set(chart_document, report, HasLegend=True)
        legend = _call(diagram, "getLegend")
    if legend is None:
        return
    _set(legend, report, Show=show, CharFontName=font, CharHeight=float(cfg["text"]),
         CharColor=_int(muted), CharWeight=100.0,
         FillStyle=_enum("com.sun.star.drawing.FillStyle", "NONE"),
         LineStyle=_enum("com.sun.star.drawing.LineStyle", "NONE"))
    # Legend below the plot keeps the plot wide; at the right for pies.
    _set(legend, report,
         AnchorPosition=_enum("com.sun.star.chart2.LegendPosition", "LINE_END" if pie else "PAGE_END"),
         Expansion=_enum("com.sun.star.chart.ChartLegendExpansion", "HIGH" if pie else "WIDE"))


def _style_data_labels(pairs, cfg, muted, font, report):
    """Restyle labels the chart already shows; never switches labels on."""
    for _, ct in pairs:
        for series in (_call(ct, "getDataSeries") or ()):
            label = _get(series, "Label")
            if label is not None and getattr(label, "ShowNumber", False):
                _set(series, report, CharFontName=font, CharHeight=float(cfg["text"]),
                     CharColor=_int(muted))
