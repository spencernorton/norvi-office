"""Norvi table styles and Calc cell styles.

    import table_styles
    table_styles.install_calc_autoformats(ctx)      # profile-wide, once
    table_styles.install_cell_styles(calc_doc)      # this document
    table_styles.install_writer_table_styles(writer_doc)
    table_styles.apply_writer_table_style(table, "Norvi Banded")

How the pieces fit (verified on LibreOffice 26.2):

* Writer and Calc share one list of table autoformats, stored in the profile
  (`user/config/autotbl.fmt`). The only API that can add to it is Calc's
  `com.sun.star.sheet.TableAutoFormats`, so `install_calc_autoformats` is what
  makes "Norvi Minimal" and friends show up in *both* Format > AutoFormat
  Styles (Calc) and the Table Styles list (Writer). Writer reads the file
  when it first needs the list, so a Writer that was already running needs a
  restart to see them; `table.autoFormat(name)` then works from UNO as well.
* `apply_writer_table_style` applies the same specs as direct formatting, for
  documents that must carry the look without the profile entry (templates,
  files sent to someone else).
* Cell styles are per document: `install_cell_styles` rewrites the stock
  Calc styles and adds a few; the Calc templates carry the result.

Standard library only; `uno` is imported lazily. No side effects on import.
"""

__all__ = ["STYLES", "CELL_STYLES", "install_calc_autoformats", "install_cell_styles",
           "install_writer_table_styles", "apply_writer_table_style",
           "apply_calc_table_style"]

FONT = "Inter"
INK = "#25222F"
MUTED = "#6B6B76"
HAIR = "#E3E1EA"
RULE = "#B9B6C6"
QUIET = "#F4F2FC"
BAND = "#FAF9FD"
ACCENT = "#7460D4"
ACCENT_TEXT = "#514294"
WHITE = "#FFFFFF"

# A line is (colour, width in 1/100 mm). Widths: hairline 9, light 18, firm 35.
# Spec keys:
#   header  fill/text/bold/bottom (line)   first body row follows
#   odd/even  fill for body rows 1 and 2 (banding)
#   rows    line drawn under every body row
#   total   fill/text/bold/top (line) for the last row
#   grid    line on all cell edges (overrides rows)
#   first_col_bold  bold first column
STYLES = {
    "Norvi Minimal": dict(
        header=dict(fill=None, text=INK, bold=True, bottom=(INK, 18)),
        odd=dict(fill=None), even=dict(fill=None),
        rows=(HAIR, 9),
        total=dict(fill=None, text=INK, bold=True, top=(INK, 18))),
    "Norvi Banded": dict(
        header=dict(fill=QUIET, text=ACCENT_TEXT, bold=True, bottom=(RULE, 9)),
        odd=dict(fill=WHITE), even=dict(fill=BAND),
        rows=None,
        total=dict(fill=QUIET, text=INK, bold=True, top=(RULE, 9))),
    "Norvi Accent": dict(
        header=dict(fill=ACCENT, text=WHITE, bold=True, bottom=None),
        odd=dict(fill=None), even=dict(fill=BAND),
        rows=(HAIR, 9),
        total=dict(fill=QUIET, text=ACCENT_TEXT, bold=True, top=(ACCENT, 18))),
    "Norvi Grid": dict(
        header=dict(fill=QUIET, text=INK, bold=True, bottom=(RULE, 9)),
        odd=dict(fill=None), even=dict(fill=None),
        rows=None, grid=(RULE, 9),
        total=dict(fill=QUIET, text=INK, bold=True, top=(RULE, 9))),
    "Norvi Dark": dict(
        header=dict(fill="#2B2B36", text="#ECECF1", bold=True, bottom=("#555566", 9)),
        odd=dict(fill="#1C1C22"), even=dict(fill="#23232B"),
        rows=("#34343F", 9), body_text="#ECECF1",
        total=dict(fill="#2B2B36", text="#ECECF1", bold=True, top=("#555566", 18))),
}

# Calc cell styles: name -> properties. Colours are '#RRGGBB'.
CELL_STYLES = {
    "Default": dict(CharFontName=FONT, CharHeight=10.0, CharColor=INK, VertJustify="CENTER"),
    "Heading": dict(CharFontName=FONT, CharHeight=10.0, CharWeight=150.0, CharColor=INK,
                    CellBackColor=None, bottom=(INK, 18)),
    "Heading 1": dict(CharFontName=FONT, CharHeight=16.0, CharWeight=110.0, CharColor=INK,
                      CellBackColor=None, bottom=None),
    "Heading 2": dict(CharFontName=FONT, CharHeight=12.0, CharWeight=110.0, CharColor=ACCENT_TEXT,
                      CellBackColor=None, bottom=(HAIR, 18)),
    "Accent": dict(CharFontName=FONT, CharHeight=10.0, CharWeight=150.0, CharColor=INK,
                   CellBackColor=QUIET, bottom=None),
    "Accent 1": dict(CharFontName=FONT, CharHeight=10.0, CharWeight=150.0, CharColor=WHITE,
                     CellBackColor=ACCENT, bottom=None),
    "Accent 2": dict(CharFontName=FONT, CharHeight=10.0, CharWeight=150.0, CharColor="#7A3E00",
                     CellBackColor="#FDE8D3", bottom=None),
    "Accent 3": dict(CharFontName=FONT, CharHeight=10.0, CharWeight=150.0, CharColor="#004D40",
                     CellBackColor="#D6F4EC", bottom=None),
    "Good": dict(CharFontName=FONT, CharColor="#0B5D2A", CellBackColor="#E1F5E7", bottom=None),
    "Neutral": dict(CharFontName=FONT, CharColor="#6A4A00", CellBackColor="#FFF1CC", bottom=None),
    "Bad": dict(CharFontName=FONT, CharColor="#8A1C1C", CellBackColor="#FBE0E0", bottom=None),
    "Warning": dict(CharFontName=FONT, CharColor="#8A3B00", CellBackColor="#FDE8D3", bottom=None),
    "Error": dict(CharFontName=FONT, CharColor=WHITE, CharWeight=150.0, CellBackColor="#C23030",
                  bottom=None),
    "Note": dict(CharFontName=FONT, CharHeight=9.0, CharColor=MUTED, CellBackColor="#FFF8E1",
                 bottom=("#E8D9A8", 9)),
    "Footnote": dict(CharFontName=FONT, CharHeight=9.0, CharPosture="ITALIC", CharColor=MUTED,
                     bottom=None),
    "Explanatory Text": dict(CharFontName=FONT, CharHeight=9.0, CharPosture="ITALIC",
                             CharColor=MUTED, bottom=None),
    "Result": dict(CharFontName=FONT, CharWeight=150.0, CharColor=INK, CellBackColor=None,
                   top=(INK, 18)),
    "Result2": dict(CharFontName=FONT, CharWeight=150.0, CharColor=INK, CellBackColor=QUIET,
                    top=(INK, 18)),
    "Hyperlink": dict(CharFontName=FONT, CharColor="#5B46C4", CharUnderline=1),
    # additions
    "Norvi Total": dict(CharFontName=FONT, CharWeight=150.0, CharColor=INK, CellBackColor=QUIET,
                        top=(INK, 18), bottom=None),
    "Norvi Input": dict(CharFontName=FONT, CharColor="#1E3FA8", CellBackColor="#EEF3FF",
                        bottom=("#C7D5FA", 9), top=("#C7D5FA", 9), left=("#C7D5FA", 9),
                        right=("#C7D5FA", 9)),
    "Norvi Caption": dict(CharFontName=FONT, CharHeight=8.0, CharWeight=150.0, CharColor=MUTED,
                          bottom=None),
    "Norvi Subtle": dict(CharFontName=FONT, CharColor=MUTED, CellBackColor=None, bottom=None),
    "Norvi Number": dict(CharFontName=FONT, HoriJustify="RIGHT", CharColor=INK),
}


def _int(hexstr):
    h = hexstr.lstrip("#")
    return int(h, 16)


def _uno_enum(type_name, value):
    import uno
    return uno.Enum(type_name, value)


def _line(spec):
    """BorderLine2 for (colour, width) or a zero-width line for None."""
    import uno
    line = uno.createUnoStruct("com.sun.star.table.BorderLine2")
    if spec is None:
        line.LineStyle = 32767  # NONE
        return line
    colour, width = spec
    line.Color = _int(colour)
    line.LineStyle = 0  # SOLID
    line.LineWidth = width
    line.OuterLineWidth = width
    return line


def _border2(top=None, bottom=None, left=None, right=None):
    """TableBorder2 with only the given edges valid (None = not touched)."""
    import uno
    b = uno.createUnoStruct("com.sun.star.table.TableBorder2")
    for name, spec in (("Top", top), ("Bottom", bottom), ("Left", left), ("Right", right)):
        if spec is not None:
            setattr(b, name + "Line", _line(None if spec == "none" else spec))
            setattr(b, "Is%sLineValid" % name, True)
    return b


def _row_kind(row, rows):
    if row == 0:
        return "header"
    if row == rows - 1:
        return "total"
    return "odd" if row % 2 == 1 else "even"


def _field_format(spec, kind, col, cols):
    """Properties for the autoformat field of a (row kind, column) cell."""
    part = spec[kind]
    props = {"CharFontName": FONT}
    bold = part.get("bold", False)
    if kind == "header" or kind == "total":
        props["CharColor"] = _int(part["text"])
    else:
        props["CharColor"] = _int(spec.get("body_text", INK))
    props["CharWeight"] = 150.0 if bold else 100.0
    fill = part.get("fill")
    if fill:
        props["CellBackColor"] = _int(fill)
        props["IsCellBackgroundTransparent"] = False
    else:
        props["IsCellBackgroundTransparent"] = True
    props["VertJustify"] = 2  # CENTER (com.sun.star.table.CellVertJustify)
    top = bottom = left = right = None
    grid = spec.get("grid")
    if grid:
        top = bottom = left = right = grid
    elif kind == "header":
        top, bottom = "none", part.get("bottom") or "none"
    elif kind == "total":
        top, bottom = part.get("top") or "none", "none"
    elif spec.get("rows"):
        top, bottom = "none", spec["rows"]
    else:
        top = bottom = "none"
    if not grid:
        left = right = "none"
    return props, _border2(top, bottom, left, right)


def install_calc_autoformats(ctx, names=None, doc=None):
    """Add the Norvi autoformats to the profile list. Returns the names added
    (empty when they were already there). `ctx` is the component context;
    `doc` may be an open Calc document, used only to create the format
    objects (a hidden one is opened and closed when omitted)."""
    import uno
    smgr = ctx.ServiceManager
    owns = doc is None
    if owns:
        desktop = smgr.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
        hidden = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        hidden.Name, hidden.Value = "Hidden", True
        doc = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, (hidden,))
    try:
        formats = smgr.createInstanceWithContext("com.sun.star.sheet.TableAutoFormats", ctx)
        added = []
        for name in (names or STYLES):
            if formats.hasByName(name):
                continue
            formats.insertByName(name, doc.createInstance("com.sun.star.sheet.TableAutoFormat"))
            fmt = formats.getByName(name)
            spec = STYLES[name]
            for index in range(16):
                row, col = divmod(index, 4)
                props, border = _field_format(spec, ("header", "odd", "even", "total")[row], col, 4)
                field = fmt.getByIndex(index)
                for key, value in props.items():
                    try:
                        setattr(field, key, value)
                    except Exception:
                        pass
                try:
                    field.TableBorder2 = border
                except Exception:
                    pass
            for flag, value in (("IncludeFont", True), ("IncludeBackground", True),
                                ("IncludeBorder", True), ("IncludeJustify", False),
                                ("IncludeNumberFormat", False), ("IncludeWidthAndHeight", False)):
                try:
                    setattr(fmt, flag, value)
                except Exception:
                    pass
            added.append(name)
        return added
    finally:
        if owns:
            doc.close(True)


def apply_calc_table_style(cell_range, name):
    """Apply a Norvi autoformat to a Calc range (needs install_calc_autoformats)."""
    cell_range.autoFormat(name)


# --- Calc cell styles ----------------------------------------------------------
def install_cell_styles(doc):
    """Restyle the stock cell styles of a Calc document and add the Norvi
    ones. Returns {'changed': [...], 'added': [...]}."""
    styles = doc.getStyleFamilies().getByName("CellStyles")
    changed, added = [], []
    for name, props in CELL_STYLES.items():
        if styles.hasByName(name):
            style = styles.getByName(name)
            bucket = changed
        else:
            style = doc.createInstance("com.sun.star.style.CellStyle")
            styles.insertByName(name, style)
            style = styles.getByName(name)
            if name.startswith("Norvi"):
                style.ParentStyle = "Default"
            bucket = added
        has_border = False
        for key, value in props.items():
            if key in ("top", "bottom", "left", "right"):
                has_border = True
                continue
            try:
                if key == "CharPosture":
                    value = _uno_enum("com.sun.star.awt.FontSlant", value)
                elif key in ("HoriJustify",):
                    value = _uno_enum("com.sun.star.table.CellHoriJustify", value)
                elif key == "VertJustify":
                    value = _uno_enum("com.sun.star.table.CellVertJustify", value)
                elif key in ("CharColor", "CellBackColor"):
                    if value is None:
                        style.IsCellBackgroundTransparent = True
                        continue
                    value = _int(value)
                    if key == "CellBackColor":
                        style.IsCellBackgroundTransparent = False
                setattr(style, key, value)
            except Exception:
                pass
        if has_border:
            for side in ("top", "bottom", "left", "right"):
                spec = props.get(side)
                style.setPropertyValue(side.capitalize() + "Border",
                                       _line(None if spec in (None, "none") else spec))
        bucket.append(name)
    return {"changed": changed, "added": added}


# --- Writer -------------------------------------------------------------------------
def install_writer_table_styles(doc):
    """Make a Writer document ready for Norvi tables: quiet table paragraph
    styles. Returns the names of the table styles `apply_writer_table_style`
    understands. (The profile-wide autoformats come from
    install_calc_autoformats.)"""
    para = doc.getStyleFamilies().getByName("ParagraphStyles")
    for name, props in (
            ("Table Contents", dict(CharHeight=10.0, ParaTopMargin=60, ParaBottomMargin=60,
                                    ParaLineSpacing=None)),
            ("Table Heading", dict(CharHeight=10.0, CharWeight=150.0, ParaTopMargin=60,
                                   ParaBottomMargin=60))):
        if not para.hasByName(name):
            continue
        style = para.getByName(name)
        for key, value in props.items():
            if value is None:
                continue
            try:
                setattr(style, key, value)
            except Exception:
                pass
    return list(STYLES)


def apply_writer_table_style(table, name, numeric_columns=(), total_row=False):
    """Apply a Norvi style to a Writer text table as direct formatting.
    Row 0 is the header; with `total_row` the last row is styled as a total
    row, otherwise it is an ordinary body row. `numeric_columns` are right
    aligned."""
    spec = STYLES[name]
    rows = table.getRows().getCount()
    cols = table.getColumns().getCount()
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    grid = spec.get("grid")
    for r in range(rows):
        kind = _row_kind(r, rows)
        if kind == "total" and not total_row:
            kind = "odd" if r % 2 == 1 else "even"
        part = spec[kind]
        for c in range(cols):
            cell = table.getCellByName("%s%d" % (letters[c], r + 1))
            fill = part.get("fill")
            if fill:
                cell.BackColor = _int(fill)
                cell.BackTransparent = False
            else:
                cell.BackTransparent = True
            top = bottom = left = right = "none"
            if grid:
                top = bottom = left = right = grid
            elif kind == "header":
                bottom = part.get("bottom") or "none"
            elif kind == "total":
                top = part.get("top") or "none"
            elif spec.get("rows"):
                bottom = spec["rows"]
            for side, edge in (("Top", top), ("Bottom", bottom), ("Left", left), ("Right", right)):
                line = _line(None if edge == "none" else edge)
                cell.setPropertyValue(side + "Border", line)
            cell.setPropertyValue("TopBorderDistance", 120)
            cell.setPropertyValue("BottomBorderDistance", 120)
            cell.setPropertyValue("LeftBorderDistance", 160)
            cell.setPropertyValue("RightBorderDistance", 160)
            text = cell.getText()
            cursor = text.createTextCursor()
            cursor.gotoStart(False)
            cursor.gotoEnd(True)
            color = part["text"] if kind in ("header", "total") else spec.get("body_text", INK)
            cursor.CharColor = _int(color)
            cursor.CharWeight = 150.0 if part.get("bold") else 100.0
            cursor.CharFontName = FONT
            cursor.ParaAdjust = 2 if c in numeric_columns else 0  # RIGHT / LEFT
