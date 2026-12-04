"""Calc: ranges, Excel-syntax formulas, reading, writing, formatting and sheet operations."""
import csv
from hashlib import sha256
import io
import json
import re

import uno

from .docs import editing, require
from .util import (ToolError, bool_arg, color, column_index, column_name, const, enum, hex_color, int_arg, length,
                   mm, plain, props, struct, uno_message, clip)

REF = r"\$?[A-Za-z]{1,3}\$?\d{1,7}"
RANGE_RE = re.compile(rf"^({REF})(?::({REF}))?$")
COLS_RE = re.compile(r"^\$?([A-Za-z]{1,3}):\$?([A-Za-z]{1,3})$")
ROWS_RE = re.compile(r"^\$?(\d{1,7}):\$?(\d{1,7})$")
SYNTAX_ERRORS = {501, 502, 504, 507, 508, 509, 510, 511, 516, 517, 518, 520, 521, 525, 526}
ERROR_NAMES = {501: "Invalid character", 502: "#NUM! (invalid argument)", 503: "#NUM!", 504: "parameter list error",
               507: "missing pair", 508: "missing bracket", 509: "missing operator", 510: "missing variable",
               511: "missing variable", 519: "#VALUE!", 522: "circular reference", 523: "does not converge",
               524: "#REF!", 525: "#NAME?", 532: "#DIV/0!", 538: "array size", 539: "unsupported inline array",
               540: "external content disabled"}
PRESETS = {
    "integer": "#,##0", "decimal": "#,##0.00", "number": "#,##0.00",
    "currency": "[$$-409]#,##0.00;[RED]-[$$-409]#,##0.00",
    "accounting": '_-[$$-409]* #,##0.00_-;-[$$-409]* #,##0.00_-;_-[$$-409]* "-"??_-;_-@_-',
    "percent": "0.0%", "percent0": "0%", "date": "YYYY-MM-DD", "datetime": "YYYY-MM-DD HH:MM",
    "time": "HH:MM", "text": "@", "general": "General", "thousands": '#,##0,"K"', "millions": '#,##0.0,,"M"',
}


# ---------------------------------------------------------------- addressing

def quote_sheet(name):
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else "'" + name.replace("'", "''") + "'"


def label(model, rng):
    a = rng.getRangeAddress()
    sheet = model.Sheets.getByIndex(a.Sheet).getName()
    start = f"{column_name(a.StartColumn)}{a.StartRow + 1}"
    end = f"{column_name(a.EndColumn)}{a.EndRow + 1}"
    return f"{quote_sheet(sheet)}!{start}" + ("" if start == end else f":{end}")


def active_sheet(model):
    controller = model.getCurrentController()
    try:
        if controller is not None:
            return controller.getActiveSheet()
    except Exception:
        pass
    return model.Sheets.getByIndex(0)


def used_area(sheet):
    cursor = sheet.createCursor()
    cursor.gotoStartOfUsedArea(False)
    cursor.gotoEndOfUsedArea(True)
    return cursor


def split_sheet(target):
    """('Sheet', 'A1:B2') from "'My Sheet'!A1:B2" or "Sheet1!A1"; (None, target) without a sheet."""
    if target.startswith("'"):
        end = target.find("'!")
        while end != -1 and target[end + 1:end + 2] != "!":
            end = target.find("'!", end + 1)
        if end > 0:
            return target[1:end].replace("''", "'"), target[end + 2:]
    if "!" in target:
        sheet, _, ref = target.rpartition("!")
        return sheet, ref
    if "." in target and RANGE_RE.match(target.split(".", 1)[1].replace("$", "")):
        sheet, ref = target.split(".", 1)
        return sheet.lstrip("$").strip("'"), ref
    return None, target


def sheet_named(model, name):
    sheets = model.Sheets
    if sheets.hasByName(name):
        return sheets.getByName(name)
    for candidate in sheets.getElementNames():
        if candidate.lower() == name.lower():
            return sheets.getByName(candidate)
    raise ToolError(f"No sheet named {name!r} (sheets: {', '.join(sheets.getElementNames()[:20])}).")


def resolve(entry, target, default="used"):
    """(sheet, range, label) for a Calc target."""
    model = entry.model
    target = (target or default).strip()
    lower = target.lower()
    if lower in ("sel", "selection"):
        chosen = model.getCurrentController().getSelection()
        if chosen.supportsService("com.sun.star.sheet.SheetCellRanges"):
            chosen = chosen.getByIndex(0)
        if not chosen.supportsService("com.sun.star.sheet.SheetCellRange"):
            raise ToolError("The selection is not a cell range (perhaps a chart or shape).")
        sheet = model.Sheets.getByIndex(chosen.getRangeAddress().Sheet)
        return sheet, chosen, label(model, chosen)
    if lower == "used":
        sheet = active_sheet(model)
        rng = used_area(sheet)
        return sheet, rng, label(model, rng)
    sheet_name, ref = split_sheet(target)
    sheet = sheet_named(model, sheet_name) if sheet_name else active_sheet(model)
    clean = ref.replace("$", "").strip()
    if RANGE_RE.match(clean):
        try:
            rng = sheet.getCellRangeByName(clean.upper())
        except Exception as error:
            raise ToolError(f"Bad cell reference {ref!r}.") from error
        return sheet, rng, label(model, rng)
    match = COLS_RE.match(clean)
    if match:
        c1, c2 = sorted((column_index(match.group(1)), column_index(match.group(2))))
        last = sheet.getRows().getCount() - 1
        rng = sheet.getCellRangeByPosition(c1, 0, c2, last)
        return sheet, rng, label(model, rng)
    match = ROWS_RE.match(clean)
    if match:
        r1, r2 = sorted((int(match.group(1)) - 1, int(match.group(2)) - 1))
        last = sheet.getColumns().getCount() - 1
        rng = sheet.getCellRangeByPosition(0, r1, last, r2)
        return sheet, rng, label(model, rng)
    if not sheet_name and model.Sheets.hasByName(target):
        sheet = model.Sheets.getByName(target)
        rng = used_area(sheet)
        return sheet, rng, label(model, rng)
    names = model.NamedRanges
    if names.hasByName(target):
        rng = names.getByName(target).getReferredCells()
        if rng is None:
            raise ToolError(f"The name {target!r} does not refer to cells.")
        sheet = model.Sheets.getByIndex(rng.getRangeAddress().Sheet)
        return sheet, rng, label(model, rng)
    databases = model.DatabaseRanges
    if databases.hasByName(target):
        address = databases.getByName(target).getDataArea()
        sheet = model.Sheets.getByIndex(address.Sheet)
        rng = sheet.getCellRangeByPosition(address.StartColumn, address.StartRow, address.EndColumn, address.EndRow)
        return sheet, rng, label(model, rng)
    raise ToolError(f"Cannot read the Calc target {target!r}. Use A1, B2:D9, Sheet1!A1:D9, B:B, 3:5, a "
                    "named range, sel or used.")


def clamp_to_used(sheet, rng):
    a = rng.getRangeAddress()
    used = used_area(sheet).getRangeAddress()
    end_col = min(a.EndColumn, max(used.EndColumn, a.StartColumn))
    end_row = min(a.EndRow, max(used.EndRow, a.StartRow))
    return sheet.getCellRangeByPosition(a.StartColumn, a.StartRow, end_col, end_row)


# ---------------------------------------------------------------- formulas

class Formulas:
    """Excel-grammar parsing (commas, Sheet!A1, XLOOKUP) to Calc's API grammar, and back for display."""

    def __init__(self, model):
        mapper = model.createInstance("com.sun.star.sheet.FormulaOpCodeMapper")
        groups = const("com.sun.star.sheet.FormulaMapGroup.ALL_EXCEPT_SPECIAL")
        self.excel = model.createInstance("com.sun.star.sheet.FormulaParser")
        self.excel.FormulaConvention = const("com.sun.star.sheet.AddressConvention.XL_A1")
        self.excel.CompileEnglish = True
        self.excel.OpCodeMap = mapper.getAvailableMappings(
            const("com.sun.star.sheet.FormulaLanguage.XL_ENGLISH"), groups)
        self.api = model.createInstance("com.sun.star.sheet.FormulaParser")
        self.api.CompileEnglish = True

    def to_calc(self, formula, address):
        tokens = self.excel.parseFormula(formula, address)
        printed = self.api.printFormula(tokens, address)
        return printed if printed.startswith("=") else "=" + printed

    def to_excel(self, cell):
        address = cell.getCellAddress()
        try:
            printed = self.excel.printFormula(cell.getTokens(), address)
            return printed if printed.startswith("=") else "=" + printed
        except Exception:
            return cell.getFormula()


def _formulas(entry):
    found = getattr(entry, "_formulas", None)
    if found is None:
        found = Formulas(entry.model)
        entry._formulas = found
    return found


def cell_address(sheet_index, column, row):
    return struct("com.sun.star.table.CellAddress", Sheet=sheet_index, Column=column, Row=row)


# ---------------------------------------------------------------- reading

def revision(rng):
    data = rng.getFormulaArray()
    return sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:12]


def display(cell):
    text = cell.getString()
    return text.replace("\t", " ").replace("\n", " ⏎ ")


def read(entry, args, max_cells=6000):
    require(entry, "calc")
    model = entry.model
    sheet, rng, name = resolve(entry, args.get("target"), "used")
    rng = clamp_to_used(sheet, rng)
    a = rng.getRangeAddress()
    rows = a.EndRow - a.StartRow + 1
    cols = a.EndColumn - a.StartColumn + 1
    note = ""
    if rows * cols > max_cells:
        keep = max(1, max_cells // cols)
        rng = sheet.getCellRangeByPosition(a.StartColumn, a.StartRow, a.EndColumn, a.StartRow + keep - 1)
        note = f"\n… showing the first {keep} of {rows} rows; read further with target like " \
               f"{quote_sheet(sheet.getName())}!{column_name(a.StartColumn)}{a.StartRow + keep + 1}:" \
               f"{column_name(a.EndColumn)}{a.EndRow + 1}"
        rows = keep
    show_formulas = bool_arg(args, "formulas")
    fmt = args.get("format") or "tsv"
    limit = int_arg(args, "max_chars", 24000, 200, 400000)
    used = used_area(sheet).getRangeAddress()
    raw = rng.getFormulaArray()
    tool = _formulas(entry) if show_formulas else None
    grid = []
    for r in range(rows):
        row = []
        for c in range(cols):
            cell = rng.getCellByPosition(c, r)
            text = display(cell)
            if show_formulas and raw[r][c].startswith("="):
                text = f"{text} ⟨{tool.to_excel(cell)}⟩"
            row.append(text)
        grid.append(row)
    header = (f"{label(model, rng)} · {rows}x{cols} · sheet used area "
              f"{column_name(used.StartColumn)}{used.StartRow + 1}:{column_name(used.EndColumn)}{used.EndRow + 1}"
              f" · revision {revision(rng)}")
    if fmt == "json":
        payload = {"range": label(model, rng), "revision": revision(rng), "values": grid}
        if show_formulas:
            payload["formulas"] = [list(r) for r in raw]
        return {"text": clip(json.dumps(payload, ensure_ascii=False), limit)}
    if fmt == "csv":
        stream = io.StringIO()
        csv.writer(stream).writerows(grid)
        return {"text": clip(header + "\n" + stream.getvalue() + note, limit)}
    lines = [header, "\t" + "\t".join(column_name(a.StartColumn + c) for c in range(cols))]
    for r, row in enumerate(grid):
        lines.append(f"{a.StartRow + r + 1}\t" + "\t".join(row))
    return {"text": clip("\n".join(lines) + note, limit)}


def outline(entry):
    require(entry, "calc")
    model = entry.model
    lines = [f"{entry.id} calc · {model.getTitle()} · {model.Sheets.getCount()} sheet(s)"]
    active = active_sheet(model).getName()
    for name in model.Sheets.getElementNames():
        sheet = model.Sheets.getByName(name)
        used = used_area(sheet).getRangeAddress()
        extra = []
        charts = sheet.getCharts().getElementNames()
        if charts:
            extra.append("charts " + ", ".join(charts[:10]))
        pivots = sheet.getDataPilotTables().getElementNames()
        if pivots:
            extra.append("pivots " + ", ".join(pivots[:10]))
        shapes = sheet.getDrawPage().getCount() - len(charts)
        if shapes > 0:
            extra.append(f"{shapes} shape(s)")
        if not sheet.IsVisible:
            extra.append("hidden")
        if sheet.isProtected():
            extra.append("protected")
        try:
            first_row = sheet.getCellRangeByPosition(used.StartColumn, used.StartRow, min(used.EndColumn,
                                                     used.StartColumn + 11), used.StartRow).getDataArray()[0]
            head = " | ".join(str(v) for v in first_row if v != "")[:120]
        except Exception:
            head = ""
        marker = "*" if name == active else " "
        lines.append(f"{marker} {quote_sheet(name)}: used {column_name(used.StartColumn)}{used.StartRow + 1}:"
                     f"{column_name(used.EndColumn)}{used.EndRow + 1}" + (f" · {'; '.join(extra)}" if extra else "")
                     + (f"\n    first row: {head}" if head else ""))
    names = model.NamedRanges.getElementNames()
    if names:
        lines.append("Named ranges: " + ", ".join(f"{n}={model.NamedRanges.getByName(n).getContent()}"
                                                  for n in names[:20]))
    databases = model.DatabaseRanges.getElementNames()
    if databases:
        lines.append("Database ranges: " + ", ".join(databases[:20]))
    try:
        selection = resolve(entry, "sel")[2]
        lines.append(f"Selection: {selection}")
    except Exception:
        pass
    return {"text": "\n".join(lines)}


def find(entry, args):
    require(entry, "calc")
    model = entry.model
    query = args["query"]
    limit = int_arg(args, "max", 40, 1, 1000)
    lines = []
    total = 0
    for name in model.Sheets.getElementNames():
        sheet = model.Sheets.getByName(name)
        descriptor = sheet.createSearchDescriptor()
        descriptor.SearchString = query
        descriptor.SearchRegularExpression = bool_arg(args, "regex")
        descriptor.SearchCaseSensitive = bool_arg(args, "case_sensitive")
        descriptor.SearchWords = bool_arg(args, "whole_words")
        found = sheet.findAll(descriptor)
        if found is None:
            continue
        cells = found.getCells().createEnumeration()
        while cells.hasMoreElements():
            cell = cells.nextElement()
            total += 1
            if total <= limit:
                a = cell.getCellAddress()
                lines.append(f"- {quote_sheet(name)}!{column_name(a.Column)}{a.Row + 1}: {display(cell)[:80]}")
    return {"text": f"{total} cell(s) match {query!r}\n" + "\n".join(lines), "count": total}


# ---------------------------------------------------------------- writing

def _literal(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (list, dict)):
        raise ToolError("Each value must be a number, text, boolean or null.")
    return str(value)


def write(entry, args):
    require(entry, "calc")
    action = args.get("action") or "write"
    sheet, rng, name = resolve(entry, args.get("target"), "sel")
    if args.get("expected_revision") and revision(rng) != args["expected_revision"]:
        raise ToolError("The range changed since you read it. Read it again.", "conflict")
    if action in ("clear", "clear_contents", "clear_formats"):
        values = {"clear": 1023, "clear_contents": 1 | 2 | 4 | 16, "clear_formats": 32 | 64 | 512}[action]
        with editing(entry, "Clear cells"):
            rng.clearContents(values)
        return {"text": f"Cleared {name} ({action})."}
    if action in ("fill_down", "fill_right"):
        direction = enum("com.sun.star.sheet.FillDirection", "TO_BOTTOM" if action == "fill_down" else "TO_RIGHT")
        with editing(entry, "Fill"):
            rng.fillAuto(direction, 1)
        return _result(entry, sheet, rng, "Filled")
    tool = _formulas(entry)
    a = rng.getRangeAddress()
    if args.get("formula") is not None:
        formula = str(args["formula"])
        if not formula.startswith("="):
            formula = "=" + formula
        first = sheet.getCellByPosition(a.StartColumn, a.StartRow)
        with editing(entry, "Fill formula"):
            _set_formula(tool, first, formula, a.Sheet, a.StartColumn, a.StartRow)
            if a.EndColumn > a.StartColumn:
                sheet.getCellRangeByPosition(a.StartColumn, a.StartRow, a.EndColumn, a.StartRow).fillAuto(
                    enum("com.sun.star.sheet.FillDirection", "TO_RIGHT"), 1)
            if a.EndRow > a.StartRow:
                rng.fillAuto(enum("com.sun.star.sheet.FillDirection", "TO_BOTTOM"), 1)
        return _result(entry, sheet, rng, "Filled formula into")
    values = args.get("values")
    if not isinstance(values, list) or not values or not all(isinstance(r, list) for r in values):
        raise ToolError("values must be a 2-D array: a list of rows, each a list of cells.")
    rows = len(values)
    cols = max(len(r) for r in values)
    if rows * cols > 200000:
        raise ToolError("Write at most 200,000 cells per call.")
    target_rows = a.EndRow - a.StartRow + 1
    target_cols = a.EndColumn - a.StartColumn + 1
    if (target_rows, target_cols) != (1, 1) and (target_rows, target_cols) != (rows, cols):
        raise ToolError(f"values are {rows}x{cols} but the target {name} is {target_rows}x{target_cols}. "
                        "Target the top-left cell instead to write any size.")
    out = sheet.getCellRangeByPosition(a.StartColumn, a.StartRow, a.StartColumn + cols - 1, a.StartRow + rows - 1)
    literal = bool_arg(args, "literal")
    converted = {}
    grid = []
    for r, row in enumerate(values):
        line = []
        for c in range(cols):
            value = row[c] if c < len(row) else None
            if isinstance(value, str) and value.startswith("=") and len(value) > 1 and not literal:
                address = cell_address(a.Sheet, a.StartColumn + c, a.StartRow + r)
                try:
                    text = tool.to_calc(value, address)
                    converted[(r, c)] = value
                except Exception:
                    text = value
                line.append(text)
            elif literal:
                line.append(value if isinstance(value, (int, float)) and not isinstance(value, bool)
                            else _literal(value))
            else:
                line.append(_literal(value))
        grid.append(tuple(line))
    with editing(entry, f"Write {name}"):
        if literal:
            out.setDataArray(tuple(tuple(float(v) if isinstance(v, (int, float)) else v for v in row)
                                   for row in grid))
        else:
            out.setFormulaArray(tuple(grid))
        # Formulas written in LibreOffice syntax (semicolons, Sheet.A1) fail the Excel parse: retry natively.
        for (r, c), original in converted.items():
            cell = out.getCellByPosition(c, r)
            if cell.getError() in SYNTAX_ERRORS:
                previous = cell.getFormula()
                cell.setFormula(original)
                if cell.getError() in SYNTAX_ERRORS:
                    cell.setFormula(previous)
    return _result(entry, sheet, out, "Wrote")


def _set_formula(tool, cell, formula, sheet_index, column, row):
    address = cell_address(sheet_index, column, row)
    try:
        cell.setFormula(tool.to_calc(formula, address))
    except Exception:
        cell.setFormula(formula)
    if cell.getError() in SYNTAX_ERRORS:
        previous = cell.getFormula()
        cell.setFormula(formula)
        if cell.getError() in SYNTAX_ERRORS:
            cell.setFormula(previous)


def _result(entry, sheet, rng, verb):
    model = entry.model
    a = rng.getRangeAddress()
    rows = a.EndRow - a.StartRow + 1
    cols = a.EndColumn - a.StartColumn + 1
    errors = []
    preview = []
    tool = _formulas(entry)
    raw = rng.getFormulaArray()
    for r in range(rows):
        line = []
        for c in range(cols):
            cell = rng.getCellByPosition(c, r)
            code = cell.getError()
            text = display(cell)
            if code:
                ref = f"{column_name(a.StartColumn + c)}{a.StartRow + r + 1}"
                formula = tool.to_excel(cell) if raw[r][c].startswith("=") else raw[r][c]
                errors.append(f"{ref} {formula} → {text} ({ERROR_NAMES.get(code, f'Err:{code}')})")
            if r < 15 and c < 12:
                line.append(text)
        if line:
            preview.append(f"{a.StartRow + r + 1}\t" + "\t".join(line))
    head = "\t" + "\t".join(column_name(a.StartColumn + c) for c in range(min(cols, 12)))
    text = f"{verb} {label(model, rng)} ({rows}x{cols}). Result:\n{head}\n" + "\n".join(preview)
    if rows > 15 or cols > 12:
        text += "\n… (preview truncated)"
    if errors:
        text += f"\n{len(errors)} cell error(s):\n" + "\n".join("- " + e for e in errors[:20])
    return {"text": text, "errors": len(errors)}


# ---------------------------------------------------------------- formatting

def number_format_key(model, code):
    code = PRESETS.get(code, code)
    formats = model.getNumberFormats()
    locale = struct("com.sun.star.lang.Locale", Language="en", Country="US", Variant="")
    key = formats.queryKey(code, locale, False)
    if key == -1:
        try:
            key = formats.addNew(code, locale)
        except Exception as error:
            raise ToolError(f"Invalid number format {code!r}: {uno_message(error)}") from error
    return key


def border_line(spec):
    if isinstance(spec, dict):
        colour = color(spec.get("color", "#9A9AA6"))
        width = length(spec.get("width", "0.5pt"))
        style = {"solid": 0, "dotted": 1, "dashed": 2, "double": 3}.get(spec.get("style", "solid"), 0)
    else:
        colour, width, style = 0x9A9AA6, length("0.5pt"), 0
    return struct("com.sun.star.table.BorderLine2", Color=colour, OuterLineWidth=width, LineWidth=width,
                  LineStyle=style)


def table_border(kind, spec):
    line = border_line(spec)
    none = struct("com.sun.star.table.BorderLine2")
    border = struct("com.sun.star.table.TableBorder2")
    use = {"all": "TBLRHV", "outer": "TBLR", "inner": "HV", "horizontal": "TBH", "bottom": "B", "top": "T",
           "none": ""}.get(kind)
    if use is None:
        raise ToolError("borders: use all, outer, inner, horizontal, bottom, top or none.")
    for key, attr in (("T", "TopLine"), ("B", "BottomLine"), ("L", "LeftLine"), ("R", "RightLine"),
                      ("H", "HorizontalLine"), ("V", "VerticalLine")):
        setattr(border, attr, line if key in use else none)
        setattr(border, "Is" + attr + "Valid", key in use or kind == "none")
    return border


def font_values(font):
    from .writer import font_props
    values = font_props(font)
    values.pop("CharBackTransparent", None)
    if "CharBackColor" in values:
        values["CellBackColor"] = values.pop("CharBackColor")
    return values


def style_for(model, fill=None, font_color=None, bold=None):
    styles = model.StyleFamilies.getByName("CellStyles")
    key = f"Agent {hex_color(fill)[1:] if fill is not None else 'x'}-{hex_color(font_color)[1:] if font_color is not None else 'x'}{'-b' if bold else ''}"
    if not styles.hasByName(key):
        style = model.createInstance("com.sun.star.style.CellStyle")
        styles.insertByName(key, style)
        if fill is not None and fill >= 0:
            style.CellBackColor = fill
            style.IsCellBackgroundTransparent = False
        if font_color is not None and font_color >= 0:
            style.CharColor = font_color
        if bold:
            style.CharWeight = 150.0
    return key


def conditional(entry, sheet, rng, spec):
    model = entry.model
    kind = spec.get("type")
    a = rng.getRangeAddress()
    first = f"{column_name(a.StartColumn)}{a.StartRow + 1}"
    whole = f"${column_name(a.StartColumn)}${a.StartRow + 1}:${column_name(a.EndColumn)}${a.EndRow + 1}"
    if kind in ("color_scale", "data_bar", "icon_set"):
        # LibreOffice 26.2 creates these empty through the API (ScColorScaleFormat::EnsureSize and friends are
        # upstream TODO stubs) and then indexes past the end when entries are set, which crashes Office.
        raise ToolError("Colour scales, data bars and icon sets cannot be created safely through LibreOffice "
                        "26.2's API (an upstream gap that crashes Office). Use threshold rules (greater, less, "
                        "between, top, bottom, duplicate, contains, formula) or ask the user to add one from "
                        "Format ▸ Conditional.", "unsupported")
    fill = color(spec.get("fill", "#FDE7E9" if kind != "top" else "#E6F4EA"))
    font_color = color(spec.get("font_color", "#9C1C2B" if kind != "top" else "#1E6B34"))
    style = style_for(model, fill, font_color, spec.get("bold"))
    operator = "FORMULA"
    f1, f2 = str(spec.get("value", "")), str(spec.get("value2", ""))
    mapping = {"greater": "GREATER", "less": "LESS", "equal": "EQUAL", "between": "BETWEEN",
               "not_equal": "NOT_EQUAL", "greater_equal": "GREATER_EQUAL", "less_equal": "LESS_EQUAL"}
    if kind in mapping:
        operator = mapping[kind]
        f1 = _quote_value(f1)
        f2 = _quote_value(f2)
    elif kind == "contains":
        f1 = f'ISNUMBER(SEARCH("{spec.get("value", "")}";{first}))'
    elif kind == "formula":
        f1 = str(spec.get("value", "")).lstrip("=")
        try:
            f1 = _formulas(entry).to_calc("=" + f1, cell_address(a.Sheet, a.StartColumn, a.StartRow))[1:]
        except Exception:
            pass
    elif kind in ("top", "bottom"):
        n = int(spec.get("value", 10))
        f1 = f"{first}{'>=' if kind == 'top' else '<='}{'LARGE' if kind == 'top' else 'SMALL'}({whole};{n})"
    elif kind == "duplicate":
        f1 = f"COUNTIF({whole};{first})>1"
    else:
        raise ToolError("conditional type: color_scale, data_bar, icon_set, greater, less, between, equal, "
                        "not_equal, contains, formula, top, bottom, duplicate.")
    entries = rng.ConditionalFormat
    condition = [("Operator", enum("com.sun.star.sheet.ConditionOperator", operator)), ("Formula1", f1),
                 ("StyleName", style)]
    if operator in ("BETWEEN", "NOT_BETWEEN"):
        condition.append(("Formula2", f2))
    entries.addNew(props(**dict(condition)))
    rng.ConditionalFormat = entries
    return f"conditional {kind}"


def _quote_value(value):
    try:
        float(value)
        return value
    except ValueError:
        return value if value.startswith(("=", '"')) or re.fullmatch(REF, value) else f'"{value}"'


def validation(entry, rng, spec):
    item = rng.Validation
    kind = spec.get("type", "list")
    types = {"list": "LIST", "whole": "WHOLE", "decimal": "DECIMAL", "date": "DATE", "text_length": "TEXT_LEN",
             "any": "ANY", "custom": "CUSTOM"}
    if kind not in types:
        raise ToolError("validation type: list, whole, decimal, date, text_length, custom or any.")
    item.Type = enum("com.sun.star.sheet.ValidationType", types[kind])
    if kind == "list":
        values = spec.get("values") or []
        if isinstance(values, str):
            item.setFormula1(values)  # a range such as $Lists.$A$1:$A$9
        else:
            item.setFormula1(";".join('"' + str(v).replace('"', '""') + '"' for v in values))
        item.ShowList = 1
    elif kind == "custom":
        item.setFormula1(str(spec.get("value", "")).lstrip("="))
    else:
        if spec.get("min") is not None and spec.get("max") is not None:
            item.setOperator(enum("com.sun.star.sheet.ConditionOperator", "BETWEEN"))
            item.setFormula1(str(spec["min"]))
            item.setFormula2(str(spec["max"]))
        elif spec.get("min") is not None:
            item.setOperator(enum("com.sun.star.sheet.ConditionOperator", "GREATER_EQUAL"))
            item.setFormula1(str(spec["min"]))
        elif spec.get("max") is not None:
            item.setOperator(enum("com.sun.star.sheet.ConditionOperator", "LESS_EQUAL"))
            item.setFormula1(str(spec["max"]))
    item.IgnoreBlankCells = bool(spec.get("allow_blank", True))
    if spec.get("message"):
        item.ShowErrorMessage = True
        item.ErrorMessage = spec["message"]
        item.ErrorAlertStyle = enum("com.sun.star.sheet.ValidationAlertStyle", "STOP")
    rng.Validation = item
    return f"validation {kind}"


def format_cells(entry, args):
    require(entry, "calc")
    model = entry.model
    sheet, rng, name = resolve(entry, args.get("target"), "sel")
    done = []
    errors = []

    def put(prop, value):
        try:
            rng.setPropertyValue(prop, value)
        except Exception as error:
            errors.append(f"{prop}: {uno_message(error)}")

    with editing(entry, f"Format {name}"):
        if args.get("number_format"):
            put("NumberFormat", number_format_key(model, args["number_format"]))
            done.append("number format")
        if args.get("cell_style"):
            styles = model.StyleFamilies.getByName("CellStyles")
            if not styles.hasByName(args["cell_style"]):
                raise ToolError(f"No cell style {args['cell_style']!r}. styles action=list family=cell lists them.")
            put("CellStyle", args["cell_style"])
            done.append("cell style")
        for prop, value in font_values(args.get("font")).items():
            put(prop, value)
        if args.get("font"):
            done.append("font")
        if args.get("fill") is not None:
            value = color(args["fill"])
            put("IsCellBackgroundTransparent", value < 0)
            if value >= 0:
                put("CellBackColor", value)
            done.append("fill")
        if args.get("borders"):
            spec = args["borders"]
            kind = spec if isinstance(spec, str) else spec.get("style_of", spec.get("kind", "all"))
            put("TableBorder2", table_border(kind, spec if isinstance(spec, dict) else None))
            done.append("borders")
        if args.get("align"):
            put("HoriJustify", enum("com.sun.star.table.CellHoriJustify",
                                    {"left": "LEFT", "center": "CENTER", "right": "RIGHT", "justify": "BLOCK",
                                     "general": "STANDARD"}[args["align"]]))
            done.append("alignment")
        if args.get("valign"):
            put("VertJustify", {"top": 1, "middle": 2, "bottom": 3}[args["valign"]])
            done.append("vertical alignment")
        if "wrap" in args:
            put("IsTextWrapped", bool(args["wrap"]))
            done.append("wrap")
        if args.get("indent") is not None:
            put("ParaIndent", int(args["indent"]) * 353)
            done.append("indent")
        if args.get("rotate") is not None:
            put("RotateAngle", int(float(args["rotate"]) * 100))
            done.append("rotation")
        if "merge" in args:
            rng.merge(bool(args["merge"]))
            done.append("merge" if args["merge"] else "unmerge")
        width = args.get("column_width")
        if width is not None:
            columns = rng.getColumns()
            if str(width).lower() == "auto":
                columns.OptimalWidth = True
            else:
                columns.Width = length(width)
            done.append("column width")
        height = args.get("row_height")
        if height is not None:
            rows = rng.getRows()
            if str(height).lower() == "auto":
                rows.OptimalHeight = True
            else:
                rows.Height = length(height)
            done.append("row height")
        if bool_arg(args, "clear_conditional"):
            entries = rng.ConditionalFormat
            entries.clear()
            rng.ConditionalFormat = entries
            done.append("cleared conditional formats")
        if args.get("conditional"):
            done.append(conditional(entry, sheet, rng, args["conditional"]))
        if args.get("validation"):
            done.append(validation(entry, rng, args["validation"]))
    text = f"Formatted {name}: {', '.join(done) or 'nothing to change'}."
    if errors:
        text += " Rejected: " + "; ".join(errors[:6])
    return {"text": text}


# ---------------------------------------------------------------- sheet operations

def _at(value):
    """(is_row, 0-based index) from a row number or column letters."""
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return True, int(value) - 1
    return False, column_index(value)


def sheet_tool(entry, args):
    require(entry, "calc")
    model = entry.model
    action = args["action"]
    sheets = model.Sheets
    controller = model.getCurrentController()
    name = args.get("sheet")
    with editing(entry, f"Sheet {action}", lock=action not in ("activate", "select", "freeze", "unfreeze")):
        if action == "add":
            new = args.get("name") or _next_name(sheets, "Sheet")
            position = int_arg(args, "position", sheets.getCount() + 1, 1, sheets.getCount() + 1) - 1
            sheets.insertNewByName(new, position)
            return {"text": f"Added sheet {quote_sheet(new)} at position {position + 1}."}
        if action == "recalculate":
            model.calculateAll()
            return {"text": "Recalculated all formulas."}
        if action in ("rename", "delete", "move", "copy", "hide", "show", "activate", "protect", "unprotect"):
            sheet = sheet_named(model, name) if name else active_sheet(model)
            current = sheet.getName()
            if action == "rename":
                if not args.get("name"):
                    raise ToolError("rename needs name (the new name).")
                sheet.setName(args["name"])
                return {"text": f"Renamed {current} to {args['name']}."}
            if action == "delete":
                if sheets.getCount() == 1:
                    raise ToolError("A spreadsheet needs at least one sheet.")
                sheets.removeByName(current)
                return {"text": f"Deleted sheet {current}."}
            if action == "move":
                position = int_arg(args, "position", None, 1, sheets.getCount()) - 1
                sheets.moveByName(current, position + (1 if position > _index(sheets, current) else 0))
                return {"text": f"Moved {current} to position {position + 1}."}
            if action == "copy":
                new = args.get("name") or _next_name(sheets, current + " copy")
                position = int_arg(args, "position", sheets.getCount() + 1, 1, sheets.getCount() + 1) - 1
                sheets.copyByName(current, new, position)
                return {"text": f"Copied {current} to {new}."}
            if action in ("hide", "show"):
                sheet.IsVisible = action == "show"
                return {"text": f"{'Shown' if action == 'show' else 'Hid'} {current}."}
            if action == "activate":
                controller.setActiveSheet(sheet)
                return {"text": f"{current} is now the active sheet."}
            if action == "protect":
                sheet.protect(args.get("password") or "")
                return {"text": f"Protected {current}."}
            sheet.unprotect(args.get("password") or "")
            return {"text": f"Unprotected {current}."}
        if action in ("insert_rows", "delete_rows", "insert_columns", "delete_columns"):
            sheet = sheet_named(model, name) if name else active_sheet(model)
            count = int_arg(args, "count", 1, 1, 100000)
            at = args.get("at")
            if at is None:
                raise ToolError(f"{action} needs at: a row number (rows) or a column letter (columns).")
            is_row, index = _at(at)
            group = sheet.getRows() if "rows" in action else sheet.getColumns()
            if ("rows" in action) != is_row:
                raise ToolError("Use a row number for rows and a column letter for columns.")
            if action.startswith("insert"):
                group.insertByIndex(index, count)
            else:
                group.removeByIndex(index, count)
            return {"text": f"{action.replace('_', ' ')}: {count} at {at}."}
        if action in ("freeze", "unfreeze"):
            if action == "unfreeze":
                controller.freezeAtPosition(0, 0)
                return {"text": "Unfroze panes."}
            columns = int_arg(args, "columns", 0, 0, 1000)
            rows = int_arg(args, "rows", 1, 0, 100000)
            if args.get("target"):
                _, rng, _ = resolve(entry, args["target"])
                a = rng.getRangeAddress()
                columns, rows = a.StartColumn, a.StartRow
            controller.freezeAtPosition(columns, rows)
            return {"text": f"Froze {rows} row(s) and {columns} column(s)."}
        if action == "select":
            _, rng, text = resolve(entry, args.get("target"), "used")
            controller.select(rng)
            return {"text": f"Selected {text} for the user."}
        if action == "define_name":
            _, rng, text = resolve(entry, args.get("target"), "sel")
            new = args.get("name")
            if not new:
                raise ToolError("define_name needs name and target.")
            a = rng.getRangeAddress()
            content = "$" + quote_sheet(sheets.getByIndex(a.Sheet).getName()) + "." + \
                f"${column_name(a.StartColumn)}${a.StartRow + 1}:${column_name(a.EndColumn)}${a.EndRow + 1}"
            names = model.NamedRanges
            if names.hasByName(new):
                names.removeByName(new)
            names.addNewByName(new, content, cell_address(a.Sheet, a.StartColumn, a.StartRow), 0)
            return {"text": f"Named {text} as {new}."}
        if action == "delete_name":
            model.NamedRanges.removeByName(args.get("name"))
            return {"text": f"Removed the name {args.get('name')}."}
        if action == "sort":
            _, rng, text = resolve(entry, args.get("target"), "used")
            keys = args.get("keys") or [{"column": 0}]
            a = rng.getRangeAddress()
            fields = []
            for key in keys[:3]:
                column = key.get("column", 0)
                index = column if isinstance(column, int) else column_index(column) - a.StartColumn
                if not 0 <= index <= a.EndColumn - a.StartColumn:
                    raise ToolError(f"Sort column {column!r} is outside {text}.")
                fields.append(struct("com.sun.star.table.TableSortField", Field=index,
                                     IsAscending=not key.get("descending", False), IsCaseSensitive=False))
            descriptor = props(SortFields=uno.Any("[]com.sun.star.table.TableSortField", tuple(fields)),
                               ContainsHeader=bool_arg(args, "header", True))
            uno.invoke(rng, "sort", (descriptor,))
            return {"text": f"Sorted {text}."}
        if action in ("autofilter", "filter", "clear_filter"):
            _, rng, text = resolve(entry, args.get("target"), "used")
            if action == "clear_filter":
                descriptor = rng.createFilterDescriptor(True)
                descriptor.setFilterFields2(())
                rng.filter(descriptor)
                return {"text": f"Cleared filters on {text}."}
            if action == "autofilter":
                databases = model.DatabaseRanges
                new = args.get("name") or _next_name(databases, "AgentTable")
                databases.addNewByName(new, rng.getRangeAddress())
                databases.getByName(new).AutoFilter = True
                return {"text": f"Added an autofilter on {text} (database range {new})."}
            criteria = args.get("criteria") or []
            descriptor = rng.createFilterDescriptor(True)
            descriptor.ContainsHeader = bool_arg(args, "header", True)
            fields = []
            a = rng.getRangeAddress()
            operators = {"=": "EQUAL", "==": "EQUAL", "!=": "NOT_EQUAL", "<>": "NOT_EQUAL", ">": "GREATER",
                         ">=": "GREATER_EQUAL", "<": "LESS", "<=": "LESS_EQUAL", "contains": "CONTAINS",
                         "begins": "BEGINS_WITH", "ends": "ENDS_WITH", "top": "TOP_VALUES",
                         "bottom": "BOTTOM_VALUES"}
            for item in criteria[:8]:
                column = item.get("column", 0)
                index = column if isinstance(column, int) else column_index(column) - a.StartColumn
                value = item.get("value")
                op = operators.get(str(item.get("op", "=")).lower())
                if op is None:
                    raise ToolError("filter op: =, !=, >, >=, <, <=, contains, begins, ends, top, bottom.")
                field = struct("com.sun.star.sheet.TableFilterField2", Field=index,
                               Operator=const(f"com.sun.star.sheet.FilterOperator2.{op}"),
                               IsNumeric=isinstance(value, (int, float)) and not isinstance(value, bool),
                               NumericValue=float(value) if isinstance(value, (int, float)) else 0.0,
                               StringValue="" if isinstance(value, (int, float)) else str(value))
                fields.append(field)
            descriptor.setFilterFields2(tuple(fields))
            rng.filter(descriptor)
            return {"text": f"Filtered {text} with {len(fields)} condition(s)."}
        if action == "pivot":
            return pivot(entry, args)
    raise ToolError(f"Unknown calc_sheet action {action!r}.")


def _index(sheets, name):
    return list(sheets.getElementNames()).index(name)


def _next_name(container, base):
    if not container.hasByName(base):
        return base
    n = 2
    while container.hasByName(f"{base} {n}"):
        n += 1
    return f"{base} {n}"


FUNCTIONS = {"sum": "SUM", "count": "COUNT", "average": "AVERAGE", "avg": "AVERAGE", "min": "MIN", "max": "MAX"}


def pivot(entry, args):
    model = entry.model
    spec = args.get("pivot") or {}
    sheet, rng, text = resolve(entry, args.get("target"), "used")
    a = rng.getRangeAddress()
    headers = [str(v) for v in sheet.getCellRangeByPosition(a.StartColumn, a.StartRow, a.EndColumn,
                                                            a.StartRow).getDataArray()[0]]
    destination = spec.get("destination")
    if destination:
        dest_sheet, dest_rng, _ = resolve(entry, destination)
    else:
        name = _next_name(model.Sheets, "Pivot")
        model.Sheets.insertNewByName(name, model.Sheets.getCount())
        dest_sheet = model.Sheets.getByName(name)
        dest_rng = dest_sheet.getCellRangeByName("A1")
    tables = dest_sheet.getDataPilotTables()
    descriptor = tables.createDataPilotDescriptor()
    descriptor.setSourceRange(a)
    fields = descriptor.getDataPilotFields()

    def field(name):
        lowered = [h.lower() for h in headers]
        if name.lower() not in lowered:
            raise ToolError(f"No column named {name!r}; headers are {headers}.")
        return fields.getByIndex(lowered.index(name.lower()))

    for name in spec.get("rows") or []:
        field(name).Orientation = enum("com.sun.star.sheet.DataPilotFieldOrientation", "ROW")
    for name in spec.get("columns") or []:
        field(name).Orientation = enum("com.sun.star.sheet.DataPilotFieldOrientation", "COLUMN")
    values = spec.get("values") or []
    if not values:
        raise ToolError("pivot needs values: [{field, function}].")
    for item in values:
        target_field = field(item["field"] if isinstance(item, dict) else item)
        target_field.Orientation = enum("com.sun.star.sheet.DataPilotFieldOrientation", "DATA")
        function = FUNCTIONS.get(str(item.get("function", "sum") if isinstance(item, dict) else "sum").lower(), "SUM")
        target_field.Function = enum("com.sun.star.sheet.GeneralFunction", function)
    da = dest_rng.getRangeAddress()
    name = _next_name(tables, "AgentPivot")
    tables.insertNewByName(name, cell_address(da.Sheet, da.StartColumn, da.StartRow), descriptor)
    out = tables.getByName(name).getOutputRange()
    result = dest_sheet.getCellRangeByPosition(out.StartColumn, out.StartRow, out.EndColumn, out.EndRow)
    return {"text": f"Created pivot table {name} at {label(model, result)} from {text}."}


# ---------------------------------------------------------------- inspect

CELL_INSPECT = ("CellStyle", "CharFontName", "CharHeight", "CharWeight", "CharColor", "CellBackColor",
                "HoriJustify", "VertJustify", "IsTextWrapped", "NumberFormat")


def inspect(entry, target, names=None):
    require(entry, "calc")
    model = entry.model
    sheet, rng, text = resolve(entry, target, "sel")
    cell = rng.getCellByPosition(0, 0)
    info = {"target": text, "first_cell": {"value": cell.getValue(), "string": cell.getString(),
                                           "formula": _formulas(entry).to_excel(cell) if cell.getFormula().startswith("=") else None,
                                           "type": cell.getType().value}}
    for prop in names or CELL_INSPECT:
        try:
            value = rng.getPropertyValue(prop)
            if prop == "NumberFormat":
                value = model.getNumberFormats().getByKey(value).FormatString
            elif prop in ("CharColor", "CellBackColor"):
                value = hex_color(value)
            info[prop] = plain(value)
        except Exception:
            pass
    a = rng.getRangeAddress()
    info["column_widths_mm"] = [mm(rng.getColumns().getByIndex(i).Width)
                                for i in range(min(12, a.EndColumn - a.StartColumn + 1))]
    try:
        info["conditional_formats"] = rng.ConditionalFormat.getCount()
        info["validation"] = rng.Validation.Type.value
        info["merged"] = rng.getIsMerged()
    except Exception:
        pass
    return {"data": info}
