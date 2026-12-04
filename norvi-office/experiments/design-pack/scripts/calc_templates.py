"""The Calc "Budget" template. Fictional studio, invented numbers."""
from com.sun.star.awt import Size  # noqa: F401
from docs_common import Point, apply, chart_styles, enum, lab, rgb, uno
import table_styles


def build_budget(doc, ctx, styled=True):
    if styled:
        table_styles.install_calc_autoformats(ctx, doc=doc)
        table_styles.install_cell_styles(doc)
    sheets = doc.Sheets
    sheet = sheets.getByIndex(0)
    sheet.Name = "Budget 2027"

    def put(address, value, style=None):
        cell = sheet.getCellRangeByName(address)
        if isinstance(value, str) and value.startswith("="):
            cell.Formula = value
        elif isinstance(value, (int, float)):
            cell.Value = value
        else:
            cell.String = value
        if style and styled:
            cell.CellStyle = style
        return cell

    put("A1", "Brightwater Studio — operating budget 2027", "Heading 1")
    put("A2", "Planned spend by quarter, in US dollars. Blue figures are inputs; everything else "
              "is calculated.", "Footnote")
    header = ["Category", "Q1", "Q2", "Q3", "Q4", "Total", "Share", "vs 2026"]
    rows = [
        ("Salaries and benefits", 212000, 214000, 221000, 226000, 0.042),
        ("Studio rent", 36000, 36000, 36000, 38400, 0.021),
        ("Software and cloud", 14800, 15200, 16100, 16900, 0.083),
        ("Marketing", 18000, 22000, 26000, 31000, 0.115),
        ("Travel", 6200, 9100, 7400, 10300, -0.038),
        ("Equipment", 9500, 4200, 6000, 12500, 0.067),
        ("Contingency", 8000, 8000, 8000, 8000, 0.0),
    ]
    for c, h in enumerate(header):
        sheet.getCellByPosition(c, 3).String = h
    for r, (name, q1, q2, q3, q4, delta) in enumerate(rows):
        row = 4 + r
        sheet.getCellByPosition(0, row).String = name
        for c, v in enumerate((q1, q2, q3, q4)):
            sheet.getCellByPosition(1 + c, row).Value = v
        sheet.getCellByPosition(5, row).Formula = "=SUM(B%d:E%d)" % (row + 1, row + 1)
        sheet.getCellByPosition(6, row).Formula = "=F%d/$F$%d" % (row + 1, 5 + len(rows))
        sheet.getCellByPosition(7, row).Value = delta
    total_row = 4 + len(rows)
    sheet.getCellByPosition(0, total_row).String = "Total"
    for c in range(1, 6):
        col = "BCDEF"[c - 1]
        sheet.getCellByPosition(c, total_row).Formula = "=SUM(%s5:%s%d)" % (col, col, 4 + len(rows))
    sheet.getCellByPosition(6, total_row).Formula = "=SUM(G5:G%d)" % (4 + len(rows))
    sheet.getCellByPosition(7, total_row).Formula = "=SUMPRODUCT(F5:F%d;H5:H%d)/F%d" % (
        4 + len(rows), 4 + len(rows), 5 + len(rows))
    rng = sheet.getCellRangeByName("A4:H%d" % (5 + len(rows)))
    if styled:
        rng.autoFormat("Norvi Banded")
    fmts = doc.NumberFormats
    locale = uno.createUnoStruct("com.sun.star.lang.Locale")
    locale.Language, locale.Country = "en", "US"

    def fmt(code):
        key = fmts.queryKey(code, locale, False)
        return key if key != -1 else fmts.addNew(code, locale)

    money = fmt("#,##0")
    pct = fmt("0.0%")
    delta_fmt = fmt("+0.0%;-0.0%;0.0%")
    sheet.getCellRangeByName("B5:F%d" % (5 + len(rows))).NumberFormat = money
    sheet.getCellRangeByName("G5:G%d" % (5 + len(rows))).NumberFormat = pct
    sheet.getCellRangeByName("H5:H%d" % (5 + len(rows))).NumberFormat = delta_fmt
    sheet.getCellRangeByName("B4:H4").HoriJustify = enum("com.sun.star.table.CellHoriJustify", "RIGHT")
    sheet.getCellRangeByName("B5:H%d" % (5 + len(rows))).HoriJustify = enum(
        "com.sun.star.table.CellHoriJustify", "RIGHT")
    # inputs are blue figures
    if styled:
        inputs = sheet.getCellRangeByName("B5:E%d" % (4 + len(rows)))
        inputs.CharColor = rgb("#1E3FA8")
        sheet.getCellRangeByName("H5:H%d" % (4 + len(rows))).CharColor = rgb("#1E3FA8")
    # variance cells use the status styles through conditional formatting
    var = sheet.getCellRangeByName("H5:H%d" % (4 + len(rows)))
    cf = var.ConditionalFormat
    for op, val, style in (("GREATER", "0.1", "Bad"), ("LESS", "0", "Good")):
        entry = [uno.createUnoStruct("com.sun.star.beans.PropertyValue") for _ in range(4)]
        entry[0].Name, entry[0].Value = "Operator", enum("com.sun.star.sheet.ConditionOperator", op)
        entry[1].Name, entry[1].Value = "Formula1", val
        entry[2].Name, entry[2].Value = "StyleName", style
        entry[3].Name, entry[3].Value = "Formula2", ""
        cf.addNew(tuple(entry))
    var.ConditionalFormat = cf
    # widths and heights
    cols = sheet.Columns
    cols.getByIndex(0).Width = 5600
    for c in range(1, 8):
        cols.getByIndex(c).Width = 2500
    sheet.Rows.getByIndex(0).Height = 1100
    sheet.Rows.getByIndex(3).Height = 760
    for r in range(4, 5 + len(rows)):
        sheet.Rows.getByIndex(r).Height = 640
    # assumptions
    put("A15", "Assumptions", "Heading 2")
    for i, (label, value, code) in enumerate((("Salary growth", 0.04, pct), ("Rent escalation", 0.02, pct),
                                               ("Cloud price change", 0.08, pct))):
        put("A%d" % (16 + i), label, "Default")
        cell = put("B%d" % (16 + i), value, "Norvi Input")
        cell.NumberFormat = code
    put("A19", "Update the blue inputs above.", "Note")
    sheet.getCellRangeByName("A19:B19").merge(True)
    # chart
    make_budget_chart(doc, sheet, styled)
    # view and page
    ctrl = doc.CurrentController
    if ctrl is not None:
        ctrl.ShowGrid = False
    pages = doc.StyleFamilies.getByName("PageStyles")
    page = pages.getByName(sheet.PageStyle)
    apply(page, IsLandscape=True, Width=27940, Height=21590, LeftMargin=1500, RightMargin=1500,
          TopMargin=1500, BottomMargin=1500, HeaderIsOn=False, FooterIsOn=False, ScaleToPagesX=1,
          ScaleToPagesY=1, CenterHorizontally=False)
    return doc


def make_budget_chart(doc, sheet, styled=True):
    cdoc = lab.make_chart(doc, sheet, "SpendChart", "stacked", "A4:E11", 5, 0, 10, 10)
    shape = sheet.DrawPage.getByIndex(sheet.DrawPage.Count - 1)
    shape.Position = Point(9800, 8700)  # right of the assumptions, under the table
    shape.Size = Size(15200, 7600)
    lab.set_title(cdoc, "Spend by quarter, stacked by category")
    cdoc.Diagram.DataRowSource = enum("com.sun.star.chart.ChartDataRowSource", "ROWS")
    if styled:
        chart_styles.apply_chart_style(cdoc, "clean")
    else:
        cdoc.HasLegend = True
    return cdoc
