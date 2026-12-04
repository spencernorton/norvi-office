#!/usr/bin/env python3
"""Render the before/after gallery images and sample files with real LibreOffice.

    python3 render.py --oxt NorviDesign.oxt --fonts DIR --out OUTDIR --scratch DIR \
        [--extra-fonts DIR ...] [--fontconfig FILE]

BEFORE: a fresh private profile, the host's fonts only, no extension.
AFTER:  a fresh private profile with the extension installed (and started
        once, so its startup job has run), the host's fonts plus --fonts (the
        pack's bundled OFL fonts) and --extra-fonts (packages the pack
        Recommends), and the fontconfig alias file.

Everything is exported through LibreOffice itself (PDF, then pdftoppm).
Nothing here opens a window or touches a user profile.
"""
import argparse
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK = HERE.parent
sys.path[:0] = [str(PACK / "scripts"), str(PACK / "extension"), str(PACK)]
import lab  # noqa: E402
import uno  # noqa: E402
import chart_styles  # noqa: E402
import design_data as data  # noqa: E402
from docs_common import enum, rgb  # noqa: E402
import writer_templates as wt  # noqa: E402
import calc_templates as ct  # noqa: E402
import impress_templates as it  # noqa: E402
from com.sun.star.awt import Point, Size  # noqa: E402


class Env:
    def __init__(self, args):
        self.args = args
        self.out = Path(args.out)
        self.images = self.out / "images"
        self.samples = self.out / "samples"
        self.scratch = Path(args.scratch)
        for d in (self.images, self.samples, self.scratch):
            d.mkdir(parents=True, exist_ok=True)
        conf = self.scratch / "fonts-after.conf"
        dirs = "".join("  <dir>%s</dir>\n" % Path(p).resolve()
                       for p in [args.fonts] + list(args.extra_fonts or []))
        alias = Path(args.fontconfig).resolve() if args.fontconfig else None
        include = '  <include ignore_missing="yes">%s</include>\n' % alias if alias else ""
        conf.write_text('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig>\n'
                        '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n%s%s'
                        '  <cachedir>%s</cachedir>\n</fontconfig>\n' % (dirs, include, self.scratch / "fccache"))
        self.after_env = {"FONTCONFIG_FILE": str(conf)}
        self.oxt_dir = self.scratch / "oxt"
        shutil.rmtree(self.oxt_dir, ignore_errors=True)
        with zipfile.ZipFile(args.oxt) as z:
            z.extractall(self.oxt_dir)

    def png(self, pdf, stem, dpi=100, first=None, last=None):
        before = set(self.images.glob(stem + "-*.png"))
        for old in before:
            old.unlink()
        lab.pdf_to_png(pdf, self.images / stem, dpi, first, last)
        files = sorted(self.images.glob(stem + "-*.png"))
        # pdftoppm numbers pages with zero padding when there are many: normalise to -N
        out = []
        for i, f in enumerate(files, 1):
            target = self.images / ("%s-%d.png" % (stem, i))
            if f != target:
                f.rename(target)
            out.append(target.name)
        return out


def sessions(env):
    """Start BEFORE and AFTER sessions. AFTER is warmed up once."""
    scratch = env.scratch
    before = lab.Session(scratch / "profile-before", 2301)
    warm = lab.Session(scratch / "profile-after", 2302, env=env.after_env,
                       extensions=[env.args.oxt])
    import time
    time.sleep(3)  # let the startup job finish
    warm.close()
    after = lab.Session(scratch / "profile-after", 2303, env=env.after_env, fresh=False)
    return before, after


def export(session, doc, pdf):
    session.pdf(doc, pdf)


# --- scenarios -----------------------------------------------------------------------------
def writer_docs(env, before, after, manifest):
    scen = (("report", "Report", wt.build_report, 3), ("letter", "Letter", wt.build_letter, 1),
            ("brief", "Brief", wt.build_memo, 1))
    for key, title, build, pages in scen:
        doc = before.new("writer")
        build(doc, styled=False)
        pdf = env.scratch / (key + "-before.pdf")
        export(before, doc, pdf)
        doc.close(True)
        b = env.png(pdf, key + "-before", 100)
        doc = after.from_template(env.oxt_dir / "templates/Norvi" / (title + ".ott"))
        pdf = env.scratch / (key + "-after.pdf")
        export(after, doc, pdf)
        after.save(doc, env.samples / (title + ".odt"), "writer8")
        if key == "report":
            after.save(doc, env.samples / "Report.docx", "MS Word 2007 XML")
        doc.close(True)
        a = env.png(pdf, key + "-after", 100)
        manifest["documents"][key] = {"title": title, "before": b, "after": a}


def calc_doc(env, before, after, manifest):
    doc = before.new("calc")
    ct.build_budget(doc, before.ctx, styled=False)
    pdf = env.scratch / "budget-before.pdf"
    export(before, doc, pdf)
    doc.close(True)
    b = env.png(pdf, "budget-before", 100)
    doc = after.from_template(env.oxt_dir / "templates/Norvi/Budget.ots")
    pdf = env.scratch / "budget-after.pdf"
    export(after, doc, pdf)
    after.save(doc, env.samples / "Budget.ods", "calc8")
    doc.close(True)
    a = env.png(pdf, "budget-after", 100)
    manifest["documents"]["budget"] = {"title": "Budget", "before": b, "after": a}


GRID = ("column", "stacked", "bar", "line", "area", "pie", "donut", "scatter", "combo")
LABELS = {"column": "Column", "stacked": "Stacked", "bar": "Bar", "line": "Line", "area": "Area",
          "pie": "Pie", "donut": "Donut", "scatter": "Scatter", "combo": "Combo"}


def chart_grid(env, session, preset, dark, stem):
    doc = session.new("calc")
    data_sheet = doc.Sheets.getByIndex(0)
    doc.Sheets.insertNewByName("Charts", 0)
    sheet = doc.Sheets.getByName("Charts")
    data_sheet = doc.Sheets.getByName(doc.Sheets.getElementNames()[1])
    lab.fill_table(data_sheet, 0, 0, [["", "North", "South", "East"], ["Q1", 42, 31, 18], ["Q2", 48, 35, 24],
                                      ["Q3", 55, 33, 29], ["Q4", 61, 41, 35], ["Q5", 58, 47, 41]])
    if dark:
        sheet.getCellRangeByName("A1:N52").CellBackColor = rgb(data.SURFACE_DARK)
    for i, kind in enumerate(GRID):
        cdoc = lab.make_chart(doc, sheet, "c_" + kind, kind, "A1:D6", 10 + (i % 3) * 92,
                              10 + (i // 3) * 68, 88, 64, title=LABELS[kind], data_sheet=data_sheet)
        if preset:
            chart_styles.apply_chart_style(cdoc, preset, dark=dark)
        else:
            cdoc.HasLegend = True
    pages = doc.StyleFamilies.getByName("PageStyles")
    page = pages.getByName(sheet.PageStyle)
    page.IsLandscape = True
    page.Width, page.Height = 27940, 21590
    page.LeftMargin = page.RightMargin = page.TopMargin = page.BottomMargin = 600
    page.HeaderIsOn = page.FooterIsOn = False
    page.ScaleToPagesX = page.ScaleToPagesY = 1
    addr = uno.createUnoStruct("com.sun.star.table.CellRangeAddress")
    addr.Sheet, addr.StartColumn, addr.StartRow, addr.EndColumn, addr.EndRow = 0, 0, 0, 12, 48
    sheet.setPrintAreas((addr,))
    pdf = env.scratch / (stem + ".pdf")
    export(session, doc, pdf)
    doc.close(True)
    return env.png(pdf, stem, 90, 1, 1)[0]


def charts(env, before, after, manifest):
    result = {"stock": chart_grid(env, before, None, False, "charts-stock")}
    for preset in ("clean", "soft", "bold", "mono"):
        result[preset] = chart_grid(env, after, preset, False, "charts-" + preset)
    result["dark"] = chart_grid(env, after, "clean", True, "charts-dark")
    result["dark-bold"] = chart_grid(env, after, "bold", True, "charts-dark-bold")
    manifest["charts"] = result


TABLE_ROWS = [["Region", "Plan", "Actual", "Change"], ["North", "1,240", "1,415", "+14%"],
              ["South", "980", "1,010", "+3%"], ["East", "1,105", "1,190", "+8%"],
              ["West", "870", "905", "+4%"]]


def tables(env, before, after, manifest):
    def make(session, names, stem, label_prefix=""):
        doc = session.new("writer")
        std = doc.StyleFamilies.getByName("PageStyles").getByName("Standard")
        std.Width, std.Height = wt.PAGE_W, 33000  # one tall page: all five tables together
        std.LeftMargin = std.RightMargin = 2000
        text = doc.Text
        cursor = text.createTextCursorByRange(text.End)
        for name in names:
            text.insertString(cursor, name, False)
            cursor.ParaStyleName = "Heading 4"
            text.insertControlCharacter(cursor, 0, False)
            cursor.ParaStyleName = "Text body"
            table = doc.createInstance("com.sun.star.text.TextTable")
            table.initialize(len(TABLE_ROWS), 4)
            text.insertTextContent(cursor, table, False)
            for r, row in enumerate(TABLE_ROWS):
                for c, v in enumerate(row):
                    table.getCellByPosition(c, r).String = v
            table.HoriOrient = 0
            table.autoFormat(name)
            text.insertControlCharacter(cursor, 0, False)
        pdf = env.scratch / (stem + ".pdf")
        export(session, doc, pdf)
        doc.close(True)
        return env.png(pdf, stem, 100, 1, 1)[0]

    stock = ["Default", "Simple Grid Rows", "Box List Blue", "Academic", "Elegant"]
    norvi = ["Norvi Minimal", "Norvi Banded", "Norvi Accent", "Norvi Grid", "Norvi Dark"]
    manifest["tables"] = {"before": make(before, stock, "tables-before"),
                          "after": make(after, norvi, "tables-after"),
                          "before_names": stock, "after_names": norvi}


def decks(env, before, after, manifest):
    manifest["decks"] = {}
    for name in ("Aurora", "Paper", "Studio"):
        doc = before.new("impress")
        it.build_deck(doc, name, styled=False)
        pdf = env.scratch / ("deck-%s-before.pdf" % name)
        export(before, doc, pdf)
        doc.close(True)
        b = env.png(pdf, "deck-%s-before" % name, 60)
        doc = after.from_template(env.oxt_dir / "templates/Norvi" / (name + ".otp"))
        pdf = env.scratch / ("deck-%s-after.pdf" % name)
        export(after, doc, pdf)
        after.save(doc, env.samples / (name + ".odp"), "impress8")
        doc.close(True)
        a = env.png(pdf, "deck-%s-after" % name, 60)
        manifest["decks"][name] = {"before": b, "after": a}


def parse_theme(path):
    import re
    text = Path(path).read_text()
    name = re.search(r'<theme name="([^"]+)"', text).group(1)
    colors = re.findall(r'<color name="([^"]+)" color="#([0-9A-Fa-f]{6})"', text)
    return name, colors


def theme_slides(env, session, themes, stem, applied=False):
    """Swatch sheet (one slide) or one applied slide per theme."""
    doc = session.new("impress")
    page = doc.DrawPages.getByIndex(0)
    page.Layout = 20  # blank
    page.IsBackgroundObjectsVisible = False  # keep the default master's ornaments out of the swatches
    white = doc.createInstance("com.sun.star.drawing.Background")
    white.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
    white.FillColor = 0xFFFFFF
    page.Background = white
    while page.Count:
        page.remove(page.getByIndex(0))

    def box(x, y, w, h, color, line=None, shape="RectangleShape"):
        s = doc.createInstance("com.sun.star.drawing." + shape)
        page.add(s)
        s.Position, s.Size = Point(x, y), Size(w, h)
        s.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
        s.FillColor = rgb(color)
        if line:
            s.LineStyle = enum("com.sun.star.drawing.LineStyle", "SOLID")
            s.LineColor = rgb(line)
            s.LineWidth = 10
        else:
            s.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
        return s

    def label(x, y, w, h, text, size, color="#25222F", weight=100.0, adjust=0):
        s = doc.createInstance("com.sun.star.drawing.TextShape")
        page.add(s)
        s.Position, s.Size = Point(x, y), Size(w, h)
        s.String = text
        s.CharHeight = float(size)
        s.CharFontName = "Inter"
        s.CharColor = rgb(color)
        s.CharWeight = weight
        s.ParaAdjust = adjust
        s.TextLeftDistance = s.TextRightDistance = s.TextUpperDistance = s.TextLowerDistance = 0
        return s

    rows = len(themes)
    row_h = 13300 // rows
    label(1400, 700, 14000, 600, "Theme colour sets", 12, weight=150.0)
    for r, (tname, cols) in enumerate(themes):
        y = 1700 + r * row_h
        label(1400, y + row_h // 2 - 280, 4000, 560, tname, 11, weight=150.0)
        sw = 1750
        for i, (slot, hexcol) in enumerate(cols):
            x = 5600 + i * (sw + 120)
            box(x, y, sw, row_h - 300, "#" + hexcol, line="#D5D2E0")
            label(x, y + row_h - 270, sw, 220, slot.replace("followed-hyperlink", "visited"), 6, "#6B6B76")
    pdf = env.scratch / (stem + ".pdf")
    export(session, doc, pdf)
    doc.close(True)
    return env.png(pdf, stem, 80, 1, 1)[0]


def theme_applied(env, session, tname, cols, stem):
    """A slide whose master carries the theme (set through UNO) and whose
    shapes and chart read their colours from it."""
    doc = session.new("impress")
    master = doc.MasterPages.getByIndex(0)
    vals = tuple(int(c, 16) for _, c in cols)
    master.ThemeUnoRepresentation = lab.pv(ColorScheme=uno.Any("[]long", vals), ColorSchemeName=tname,
                                           Name=tname)
    scheme = list(master.Theme.ColorSet)
    page = doc.DrawPages.getByIndex(0)
    page.Layout = 20
    page.IsBackgroundObjectsVisible = False
    while page.Count:
        page.remove(page.getByIndex(0))
    dark1, light1, dark2, light2 = scheme[0:4]
    acc = scheme[4:10]
    link = scheme[10]
    bg = doc.createInstance("com.sun.star.drawing.Background")
    bg.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
    bg.FillColor = light1
    page.Background = bg

    def shp(kind, x, y, w, h, fill=None):
        s = doc.createInstance("com.sun.star.drawing." + kind)
        page.add(s)
        s.Position, s.Size = Point(x, y), Size(w, h)
        if fill is not None:
            s.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
            s.FillColor = fill
        s.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
        return s

    def txt(x, y, w, h, text, size, color, weight=100.0, font="Inter"):
        s = shp("TextShape", x, y, w, h)
        s.String = text
        s.CharHeight, s.CharColor, s.CharWeight, s.CharFontName = float(size), color, weight, font
        s.TextLeftDistance = s.TextRightDistance = s.TextUpperDistance = s.TextLowerDistance = 0
        return s

    shp("RectangleShape", 0, 0, 28000, 2300, dark2)
    txt(1400, 600, 20000, 1100, tname, 22, light1, 110.0, "Inter Display")
    txt(1400, 3000, 12000, 1000, "Quarter at a glance", 18, dark1, 110.0, "Inter Display")
    txt(1400, 4100, 11500, 2600,
        "Accent one carries emphasis; the other five separate series. Body text uses the dark text "
        "colour on paper, and links use the theme link colour.", 12, dark1)
    txt(1400, 7000, 6000, 700, "Read the full review", 12, link, 150.0)
    for i, colr in enumerate(acc):
        shp("RectangleShape", 1400 + i * 2000, 8200, 1800, 1800, colr)
        txt(1400 + i * 2000, 10150, 1800, 400, "Accent %d" % (i + 1), 8, dark1)
    shp("RectangleShape", 1400, 11300, 11800, 1400, light2)
    txt(1700, 11550, 11000, 900, "Quiet fill: panels, table bands and callouts", 11, dark2)
    # chart with the six accents
    from docs_common import impress_chart
    shape, cdoc = impress_chart(doc, page, "column", (145, 32, 125, 100), ["Q1", "Q2", "Q3", "Q4"],
                                [("Retail", [3.9, 4.4, 4.8, 5.6]), ("Wholesale", [2.6, 2.9, 3.3, 3.5]),
                                 ("Subscriptions", [1.1, 1.5, 2.0, 2.6])], preset="clean",
                                text_scale=1.2)
    ct_ = cdoc.getFirstDiagram().getCoordinateSystems()[0].getChartTypes()[0]
    for s, col in zip(ct_.getDataSeries(), acc):
        s.setPropertyValue("Color", col)
    pdf = env.scratch / (stem + ".pdf")
    export(session, doc, pdf)
    doc.close(True)
    return env.png(pdf, stem, 70, 1, 1)[0]


def themes(env, before, after, manifest):
    stock_dir = Path("/usr/lib/libreoffice/share/themes")
    stock = [parse_theme(p) for p in sorted(stock_dir.glob("*.theme"))]
    norvi = [parse_theme(p) for p in sorted((Path(after.profile) / "user/themes").glob("Norvi*.theme"))]
    norvi.sort(key=lambda t: (t[0] != "Norvi", t[0]))
    manifest["themes"] = {
        "before_swatches": theme_slides(env, before, stock, "themes-before"),
        "after_swatches": theme_slides(env, after, norvi, "themes-after"),
        "before_applied": [], "after_applied": [],
        "names_before": [t[0] for t in stock], "names_after": [t[0] for t in norvi],
        "installed_from_profile": [p.name for p in sorted((Path(after.profile) / "user/themes").glob("*.theme"))],
    }
    for name, cols in stock:
        manifest["themes"]["before_applied"].append(
            {"name": name, "image": theme_applied(env, before, name, cols, "theme-applied-before-" + name.lower())})
    for name, cols in norvi:
        slug = name.lower().replace(" ", "-")
        manifest["themes"]["after_applied"].append(
            {"name": name, "image": theme_applied(env, after, name, cols, "theme-applied-after-" + slug)})


def add_paragraph(doc, text_obj, cursor, string, **props):
    """Insert a paragraph whose text itself carries `props`."""
    cursor.gotoEnd(False)
    text_obj.insertString(cursor, string, True)  # absorb: the cursor now selects the new text
    for key, value in props.items():
        setattr(cursor, key, value)
    cursor.collapseToEnd()
    text_obj.insertControlCharacter(cursor, 0, False)


def specimen(env, session, families, stem, title):
    doc = session.new("writer")
    std = doc.StyleFamilies.getByName("PageStyles").getByName("Standard")
    std.Width, std.Height = wt.PAGE_W, wt.PAGE_H
    std.LeftMargin = std.RightMargin = 2000
    std.TopMargin = std.BottomMargin = 1600
    text = doc.Text
    cursor = text.createTextCursorByRange(text.End)
    pangram = "Sphinx of black quartz, judge my vow. Quarterly revenue rose 14% to $18.2 million (2025: $16.0M)."

    def line(s, family, size, weight=100.0, italic=False, color=0x25222F, after=0):
        add_paragraph(doc, text, cursor, s, ParaStyleName="Standard", CharFontName=family,
                      CharHeight=float(size), CharWeight=weight, CharColor=color,
                      CharPosture=enum("com.sun.star.awt.FontSlant", "ITALIC" if italic else "NONE"),
                      ParaBottomMargin=after)

    line(title, "Inter" if "Inter" in families[0] else families[0], 11, 150.0, False, 0x6B6B76, 300)
    for family in families:
        line(family, family, 20, 100.0, False, 0x25222F, 40)
        line(pangram, family, 10.5, 100.0, False, 0x25222F, 20)
        line("Bold and italic: " + pangram[:46], family, 10.5, 150.0, True, 0x25222F, 20)
        line("0123456789  1,234.56  © → “quotes” fi ffl", family, 10.5, 100.0, False,
             0x6B6B76, 380)
    pdf = env.scratch / (stem + ".pdf")
    export(session, doc, pdf)
    doc.close(True)
    return env.png(pdf, stem, 90)


def specimens(env, before, after, manifest):
    base = ["Liberation Serif", "Liberation Sans", "DejaVu Sans", "Carlito", "Caladea", "DejaVu Sans Mono"]
    pack = ["Inter", "Inter Display", "Plus Jakarta Sans", "Source Serif 4", "Gelasio", "Selawik",
            "Source Sans 3", "IBM Plex Sans", "EB Garamond", "JetBrains Mono", "P052", "URW Gothic"]
    manifest["specimen"] = {
        "before": specimen(env, before, base, "specimen-before", "Stock LibreOffice: the fonts it picks from"),
        "after": specimen(env, after, pack, "specimen-after", "Norvi design pack: the font library"),
        "before_fonts": base, "after_fonts": pack,
    }


def replacement(env, before, after, manifest):
    wanted = [("Aptos Display", 22, True), ("Aptos", 10.5, False), ("Aptos Serif", 10.5, False),
              ("Calibri", 10.5, False), ("Cambria", 10.5, False), ("Segoe UI", 10.5, False),
              ("Georgia", 10.5, False), ("Helvetica Neue", 10.5, False), ("Avenir Next", 10.5, False),
              ("Garamond", 10.5, False), ("Consolas", 10, False), ("Menlo", 10, False)]
    doc = before.new("writer")
    std = doc.StyleFamilies.getByName("PageStyles").getByName("Standard")
    std.Width, std.Height = wt.PAGE_W, wt.PAGE_H
    std.LeftMargin = std.RightMargin = 2200
    std.TopMargin = std.BottomMargin = 1800
    text = doc.Text
    cursor = text.createTextCursorByRange(text.End)
    body = ("The review covers four quarters of trading. Retail and wholesale kept their seasonal shape, "
            "while subscriptions grew every quarter and passed one-fifth of revenue.")
    for fam, size, bold in wanted:
        add_paragraph(doc, text, cursor,
                      ("%s \u2014 Operations review 2026" % fam) if bold else ("%s: %s" % (fam, body)),
                      ParaStyleName="Standard", CharFontName=fam, CharHeight=float(size),
                      CharWeight=150.0 if bold else 100.0, ParaBottomMargin=260)
    docx = env.samples / "Office-fonts-test.docx"
    before.save(doc, docx, "MS Word 2007 XML")
    doc.close(True)
    result = {"fonts": [w[0] for w in wanted], "docx": docx.name}
    for side, session in (("before", before), ("after", after)):
        doc = session.open(str(docx))
        pdf = env.scratch / ("replace-%s.pdf" % side)
        export(session, doc, pdf)
        doc.close(True)
        result[side] = env.png(pdf, "replace-" + side, 100, 1, 1)[0]
        info = subprocess.run(["pdffonts", str(pdf)], capture_output=True, text=True).stdout.splitlines()[2:]
        result[side + "_fonts"] = sorted({row.split()[0].split("+")[-1] for row in info if row.strip()})
    manifest["replacement"] = result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--oxt", required=True)
    parser.add_argument("--fonts", required=True)
    parser.add_argument("--extra-fonts", action="append")
    parser.add_argument("--fontconfig")
    parser.add_argument("--out", required=True)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--only", help="comma separated: documents,calc,charts,tables,decks,themes,specimens,replacement")
    args = parser.parse_args()
    env = Env(args)
    manifest_path = env.out / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"documents": {}}
    steps = {"documents": writer_docs, "calc": calc_doc, "charts": charts, "tables": tables,
             "decks": decks, "themes": themes, "specimens": specimens, "replacement": replacement}
    chosen = args.only.split(",") if args.only else list(steps)
    before, after = sessions(env)
    try:
        for name in chosen:
            print("rendering", name, flush=True)
            steps[name](env, before, after, manifest)
            manifest_path.write_text(json.dumps(manifest, indent=1))
    finally:
        before.close()
        after.close()
    shutil.copy2(args.oxt, env.out / "NorviDesign.oxt")


if __name__ == "__main__":
    main()
