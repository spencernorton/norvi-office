"""Writer styles and the three Writer templates: Report, Letter, Brief.

All names, figures and addresses are invented.
"""
from com.sun.star.awt import Size  # noqa: F401
from docs_common import (
    DISPLAY,
    MONO,
    QUARTERS,
    REVENUE,
    SANS,
    SERIF,
    apply,
    border,
    enum,
    fixed_line,
    rgb,
    uno,
    writer_chart,
)
import table_styles

INK = "#25222F"
MUTED = "#6B6B76"
HAIR = "#E3E1EA"
ACCENT = "#6A4CE2"
ACCENT_TEXT = "#514294"
QUIET = "#F4F2FC"
LINK = "#5B46C4"

PAGE_W, PAGE_H = 21590, 27940   # US Letter in 1/100 mm
MARGIN_SIDE, MARGIN_TOP, MARGIN_BOTTOM = 2400, 2300, 2300


def _style(family, name, parent=None, doc=None, char=False):
    if family.hasByName(name):
        return family.getByName(name)
    style = doc.createInstance("com.sun.star.style.CharacterStyle" if char
                               else "com.sun.star.style.ParagraphStyle")
    family.insertByName(name, style)
    style = family.getByName(name)
    if parent:
        style.ParentStyle = parent
    return style


def _para(doc, name, parent=None, **props):
    family = doc.StyleFamilies.getByName("ParagraphStyles")
    style = _style(family, name, parent, doc=doc)
    for key, value in props.items():
        try:
            setattr(style, key, value)
        except Exception as error:  # a property missing on this build must be visible
            print("  note: %s.%s not set (%s)" % (name, key, type(error).__name__))
    return style


def style_writer(doc):
    """Install the Norvi paragraph, character, list and page styles."""
    body = dict(CharFontName=SANS, CharHeight=10.5, CharColor=rgb(INK))
    _para(doc, "Standard", None, ParaLineSpacing=fixed_line(128), ParaBottomMargin=230,
          ParaTopMargin=0, ParaOrphans=2, ParaWidows=2, ParaAdjust=0, **body)
    _para(doc, "Text body", "Standard", ParaBottomMargin=230, ParaTopMargin=0)
    _para(doc, "Heading", "Standard", CharFontName=DISPLAY, CharWeight=110.0,
          CharColor=rgb(INK), ParaKeepTogether=True)
    heads = {
        "Heading 1": dict(CharHeight=24.0, ParaTopMargin=1000, ParaBottomMargin=300,
                          ParaLineSpacing=fixed_line(108), CharColor=rgb(INK)),
        "Heading 2": dict(CharHeight=15.0, ParaTopMargin=760, ParaBottomMargin=200,
                          ParaLineSpacing=fixed_line(112), CharColor=rgb(INK)),
        "Heading 3": dict(CharHeight=11.5, ParaTopMargin=540, ParaBottomMargin=140,
                          CharColor=rgb(ACCENT_TEXT)),
        "Heading 4": dict(CharHeight=10.5, ParaTopMargin=420, ParaBottomMargin=100,
                          CharColor=rgb(MUTED), CharFontName=SANS, CharWeight=150.0,
                          CharPosture=enum("com.sun.star.awt.FontSlant", "NONE")),
    }
    for name, props in heads.items():
        props.setdefault("CharFontName", DISPLAY)
        props.setdefault("CharWeight", 110.0)
        _para(doc, name, "Heading", **props)
    _para(doc, "Title", "Standard", CharFontName=DISPLAY, CharHeight=40.0, CharWeight=110.0,
          CharColor=rgb(INK), ParaAdjust=0, ParaTopMargin=0, ParaBottomMargin=500,
          ParaLineSpacing=fixed_line(100))
    _para(doc, "Subtitle", "Standard", CharFontName=SANS, CharHeight=15.0, CharWeight=100.0,
          CharColor=rgb(MUTED), ParaAdjust=0, ParaBottomMargin=300,
          ParaLineSpacing=fixed_line(125))
    _para(doc, "Quotations", "Text body", CharFontName=SERIF, CharHeight=12.5,
          CharPosture=enum("com.sun.star.awt.FontSlant", "NONE"), CharColor=rgb(INK),
          ParaLeftMargin=700, ParaRightMargin=500, ParaTopMargin=300, ParaBottomMargin=500,
          LeftBorder=border(ACCENT, 35), LeftBorderDistance=420,
          ParaLineSpacing=fixed_line(138))
    _para(doc, "Caption", "Standard", CharFontName=SANS, CharHeight=8.5, CharColor=rgb(MUTED),
          ParaTopMargin=100, ParaBottomMargin=420, ParaLineSpacing=fixed_line(120))
    _para(doc, "Header", "Standard", CharHeight=8.5, CharColor=rgb(MUTED), ParaBottomMargin=0)
    _para(doc, "Footer", "Standard", CharHeight=8.5, CharColor=rgb(MUTED), ParaBottomMargin=0)
    _para(doc, "Table Contents", "Standard", CharHeight=9.5, ParaTopMargin=0, ParaBottomMargin=0,
          ParaLineSpacing=fixed_line(118))
    _para(doc, "Table Heading", "Table Contents", CharWeight=150.0, ParaAdjust=0)
    _para(doc, "Footnote", "Standard", CharHeight=8.5, CharColor=rgb(MUTED), ParaBottomMargin=60)
    _para(doc, "Preformatted Text", "Standard", CharFontName=MONO, CharHeight=9.0,
          ParaBackColor=rgb(QUIET), ParaLineSpacing=fixed_line(130), ParaBottomMargin=0)
    _para(doc, "Contents Heading", "Heading", CharHeight=24.0, ParaBottomMargin=400)
    for n in (1, 2, 3):
        _para(doc, "Contents %d" % n, "Standard", CharHeight=10.5 - (n - 1) * 0.5,
              ParaLeftMargin=(n - 1) * 500, ParaBottomMargin=90,
              CharWeight=150.0 if n == 1 else 100.0)
    # additions
    _para(doc, "Kicker", "Standard", CharFontName=SANS, CharHeight=8.5, CharWeight=150.0,
          CharColor=rgb(ACCENT_TEXT), CharKerning=40, CharCaseMap=1, ParaBottomMargin=160)
    _para(doc, "Lead", "Text body", CharHeight=13.0, CharColor=rgb(INK),
          ParaLineSpacing=fixed_line(138), ParaBottomMargin=380)
    _para(doc, "Callout", "Text body", ParaBackColor=rgb(QUIET), ParaLeftMargin=0, ParaRightMargin=0,
          ParaTopMargin=300, ParaBottomMargin=500, LeftBorder=border(ACCENT, 50),
          LeftBorderDistance=420, TopBorderDistance=300, BottomBorderDistance=300,
          RightBorderDistance=420, ParaKeepTogether=True, CharHeight=10.5)
    _para(doc, "Meta", "Standard", CharHeight=9.0, CharColor=rgb(MUTED), ParaBottomMargin=40)
    _para(doc, "Figure", "Standard", ParaAdjust=0, ParaTopMargin=200, ParaBottomMargin=0,
          ParaKeepTogether=True)
    chars = doc.StyleFamilies.getByName("CharacterStyles")
    link = _style(chars, "Internet Link", doc=doc, char=True)
    link.CharColor = rgb(LINK)
    link.CharUnderline = 1
    strong = _style(chars, "Strong Emphasis", doc=doc, char=True)
    strong.CharWeight = 150.0
    strong.CharColor = rgb(INK)
    code = _style(chars, "Source Text", doc=doc, char=True)
    code.CharFontName = MONO
    code.CharHeight = 9.0
    _list_styles(doc)
    table_styles.install_writer_table_styles(doc)


def _list_styles(doc):
    lists = doc.StyleFamilies.getByName("NumberingStyles")
    for name, kind in (("Bullet •", "bullet"), ("Numbering 123", "number")):
        if not lists.hasByName(name):
            continue
        rules = lists.getByName(name).NumberingRules
        for level in range(3):
            props = list(rules.getByIndex(level))
            left = 560 + level * 520
            changed = {"LeftMargin": left, "FirstLineIndent": -460,
                       "SymbolTextDistance": 0 if False else 0}
            if kind == "bullet":
                changed["BulletChar"] = "•" if level % 2 == 0 else "–"
                changed["BulletFont"] = None
            new = []
            for p in props:
                if p.Name in changed and changed[p.Name] is not None:
                    p.Value = changed[p.Name]
                new.append(p)
            uno.invoke(rules, "replaceByIndex", (level, uno.Any("[]com.sun.star.beans.PropertyValue", tuple(new))))
        lists.getByName(name).NumberingRules = rules


def _tab(position):
    stop = uno.createUnoStruct("com.sun.star.style.TabStop")
    stop.Position = position
    stop.Alignment = enum("com.sun.star.style.TabAlign", "LEFT")
    return stop


STYLE_NAMES = ("Text body", "Kicker", "Lead", "Callout", "Meta", "Figure", "Memo Line")


def plain_styles(doc):
    """Stock look: only create the custom style names the content refers to,
    with no formatting of their own (the 'before' document)."""
    para = doc.StyleFamilies.getByName("ParagraphStyles")
    for name in STYLE_NAMES:
        _style(para, name, "Standard", doc=doc)
    chars = doc.StyleFamilies.getByName("CharacterStyles")
    for name in ("Strong Emphasis", "Source Text"):
        _style(chars, name, doc=doc, char=True)


def style_pages(doc, footer_text="Harborline Coffee Roasters \u00b7 Operations review 2026",
                styled=True):
    pages = doc.StyleFamilies.getByName("PageStyles")
    std = pages.getByName("Standard")
    apply(std, Width=PAGE_W, Height=PAGE_H, HeaderIsOn=False, FooterIsOn=bool(footer_text))
    if styled:
        apply(std, LeftMargin=MARGIN_SIDE, RightMargin=MARGIN_SIDE, TopMargin=MARGIN_TOP,
              BottomMargin=MARGIN_BOTTOM, FooterHeight=500, FooterBodyDistance=500,
              FooterIsDynamicHeight=True, FooterLeftMargin=0, FooterRightMargin=0)
    if not footer_text:
        return std
    text_width = PAGE_W - 2 * MARGIN_SIDE
    footer = std.FooterText
    footer.String = ""
    cursor = footer.createTextCursor()
    footer.insertString(cursor, footer_text + ("\t" if styled else "  "), False)
    pn = doc.createInstance("com.sun.star.text.TextField.PageNumber")
    pn.NumberingType = 4
    footer.insertTextContent(cursor, pn, False)
    cursor.gotoStart(True)
    if not styled:
        cursor.ParaStyleName = "Footer"
        return std
    cursor.ParaStyleName = "Footer"
    stop = uno.createUnoStruct("com.sun.star.style.TabStop")
    stop.Position = text_width
    stop.Alignment = enum("com.sun.star.style.TabAlign", "RIGHT")
    cursor.ParaTabStops = (stop,)
    cursor.TopBorder = border(HAIR, 9)
    cursor.TopBorderDistance = 200
    return std


def cover_page_style(doc, styled=True):
    pages = doc.StyleFamilies.getByName("PageStyles")
    if not pages.hasByName("Norvi Cover"):
        style = doc.createInstance("com.sun.star.style.PageStyle")
        pages.insertByName("Norvi Cover", style)
    cover = pages.getByName("Norvi Cover")
    apply(cover, Width=PAGE_W, Height=PAGE_H, FooterIsOn=False, HeaderIsOn=False,
          FollowStyle="Standard")
    if styled:
        apply(cover, LeftMargin=MARGIN_SIDE + 300, RightMargin=MARGIN_SIDE + 300,
              TopMargin=MARGIN_TOP, BottomMargin=MARGIN_BOTTOM)
    return cover


# --- helpers --------------------------------------------------------------------------
class Writer:
    def __init__(self, doc, styled=True):
        self.styled = styled
        self.doc = doc
        self.text = doc.Text
        self.cursor = self.text.createTextCursorByRange(self.text.End)

    def para(self, text, style="Text body", **props):
        cursor = self.cursor
        cursor.gotoEnd(False)
        self.text.insertString(cursor, text, False)
        cursor.ParaStyleName = style
        for key, value in props.items():
            setattr(cursor, key, value)
        self.text.insertControlCharacter(cursor, 0, False)  # PARAGRAPH_BREAK
        cursor.ParaStyleName = "Text body"
        for key in props:
            try:
                cursor.setPropertyToDefault(key)
            except Exception:
                pass
        return cursor

    def runs(self, parts, style="Text body"):
        """parts: [(text, char_style|None)] in one paragraph."""
        cursor = self.cursor
        cursor.gotoEnd(False)
        for text, cs in parts:
            if cs:
                cursor.CharStyleName = cs
            else:
                cursor.setPropertyToDefault("CharStyleName")
            self.text.insertString(cursor, text, False)
        cursor.ParaStyleName = style
        cursor.setPropertyToDefault("CharStyleName")
        self.text.insertControlCharacter(cursor, 0, False)
        cursor.ParaStyleName = "Text body"

    def bullets(self, items, numbered=False):
        name = "Numbering 123" if numbered else "Bullet •"
        for item in items:
            cursor = self.cursor
            cursor.gotoEnd(False)
            self.text.insertString(cursor, item, False)
            cursor.ParaStyleName = "Text body"
            cursor.NumberingStyleName = name
            cursor.ParaBottomMargin = 90
            self.text.insertControlCharacter(cursor, 0, False)
        cursor.NumberingStyleName = ""
        cursor.setPropertyToDefault("ParaBottomMargin")
        cursor.ParaStyleName = "Text body"

    def page_break(self, page_style=None):
        cursor = self.cursor
        cursor.gotoEnd(False)
        cursor.BreakType = enum("com.sun.star.style.BreakType", "PAGE_BEFORE")
        if page_style:
            cursor.PageDescName = page_style

    def table(self, rows, style, numeric=(), widths=None, name="Table1", total_row=False):
        doc = self.doc
        cursor = self.cursor
        cursor.gotoEnd(False)
        table = doc.createInstance("com.sun.star.text.TextTable")
        table.initialize(len(rows), len(rows[0]))
        self.text.insertTextContent(cursor, table, False)
        table.Name = name
        table.HoriOrient = 0  # FULL
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                cell = table.getCellByPosition(c, r)
                if isinstance(value, (int, float)):
                    cell.Value = value
                else:
                    cell.String = str(value)
                cc = cell.createTextCursor()
                cc.ParaStyleName = "Table Heading" if r == 0 else "Table Contents"
        table.RepeatHeadline = True
        table.HeaderRowCount = 1
        if widths:
            seps = table.TableColumnSeparators
            total = 10000
            pos = 0
            new = list(seps)
            for i, w in enumerate(widths[:-1]):
                pos += w
                new[i].Position = int(pos * total / sum(widths))
            table.TableColumnSeparators = tuple(new)
        if self.styled:
            table_styles.apply_writer_table_style(table, style, numeric, total_row=total_row)
        else:
            try:
                table.autoFormat("Default")
            except Exception:
                pass
        self.cursor.gotoEnd(False)
        return table

    def chart(self, kind, categories, series, w_mm, h_mm, title=None, preset="clean", name="Chart1"):
        cursor = self.cursor
        cursor.gotoEnd(False)
        cursor.ParaStyleName = "Figure"
        writer_chart(self.doc, cursor, kind, categories, series, w_mm, h_mm, title,
                     preset if self.styled else None, name)
        self.text.insertControlCharacter(cursor, 0, False)
        cursor.ParaStyleName = "Text body"


# --- the three documents -----------------------------------------------------------------
def _prepare(doc, styled, footer):
    if styled:
        style_writer(doc)
    else:
        plain_styles(doc)
    return style_pages(doc, footer_text=footer, styled=styled)


def build_report(doc, styled=True):
    _prepare(doc, styled, "Harborline Coffee Roasters \u00b7 Operations review 2026")
    cover_page_style(doc, styled)
    w = Writer(doc, styled)
    # cover
    first = w.cursor
    first.gotoStart(False)
    first.PageDescName = "Norvi Cover"
    w.para("Annual operations review", "Kicker", ParaTopMargin=5200)
    w.para("Harborline Coffee Roasters", "Title")
    w.para("How a regional roaster grew subscriptions to a quarter of revenue without losing its "
           "wholesale base.", "Subtitle", ParaRightMargin=3600)
    w.para("Prepared by the Finance and Operations team \u00b7 Fiscal year 2026", "Meta",
           ParaTopMargin=6400, TopBorder=border(HAIR, 9), TopBorderDistance=300)
    w.para("Confidential draft for board discussion. All names and figures are invented for "
           "demonstration.", "Meta")
    w.page_break("Standard")
    w.para("Executive summary", "Heading 1")
    w.para("Fiscal 2026 was the first year in which subscriptions, retail and wholesale all grew by "
           "more than ten percent. Revenue reached 18.2 million, up 14 percent on the year before, "
           "while gross margin held at 41 percent.", "Lead")
    w.para("Three decisions shaped the result: consolidating roasting into the Harbor Street plant, "
           "moving wholesale pricing to quarterly contracts, and launching a flexible subscription "
           "that customers can pause without calling anyone. Each is described below, with the "
           "numbers that justify keeping it.")
    w.para("Key takeaway. Subscriptions now earn the highest margin of any channel and the lowest "
           "cost per order. The plan for 2027 is to protect that margin rather than to chase volume.",
           "Callout")
    w.para("Revenue by channel", "Heading 2")
    w.para("Retail and wholesale kept their usual seasonal shape. Subscriptions grew every quarter "
           "and passed one-fifth of total revenue in the fourth quarter.")
    w.chart("stacked", QUARTERS, REVENUE, 163, 78, title=None, name="RevenueChart")
    w.para("Figure 1. Revenue by channel and quarter, millions. Source: finance ledger.", "Caption")
    w.para("Operating metrics", "Heading 2")
    w.para("The table below compares the year with the plan. Shaded rows beat the plan; the rest "
           "are within tolerance.")
    w.table([["Metric", "Plan", "Actual", "Change"],
             ["Revenue (millions)", "17.1", "18.2", "+6.4%"],
             ["Gross margin", "40.0%", "41.3%", "+1.3 pt"],
             ["Orders per day", "1,240", "1,415", "+14.1%"],
             ["Repeat customers", "58%", "63%", "+5 pt"],
             ["On-time shipping", "97.0%", "98.4%", "+1.4 pt"]],
            "Norvi Banded", numeric=(1, 2, 3), widths=(4, 2, 2, 2), name="MetricsTable")
    w.para("Table 1. Key operating metrics against plan.", "Caption")
    w.para("What we will do next", "Heading 2")
    w.bullets(["Hold subscription margin above 45 percent by limiting free shipping to orders over 30.",
               "Move the second roaster to night shifts before adding any new equipment.",
               "Publish the wholesale price list quarterly, with one month of notice."])
    w.para("Outlook", "Heading 1")
    w.para("We expect revenue growth of 9 to 11 percent in 2027. The range is deliberately narrow: "
           "the contracts that carry wholesale through the first half are already signed, and the "
           "subscription base renews monthly.")
    w.para("“We would rather be a little smaller and always on time than bigger and late.”",
           "Quotations")
    w.para("How we measured", "Heading 3")
    w.para("Margin is gross profit divided by revenue, taken from the finance ledger at quarter end "
           "and averaged by revenue weight:")
    w.para("margin = (revenue - cost of goods) / revenue", "Preformatted Text")
    return doc


def build_letter(doc, styled=True):
    std = _prepare(doc, styled, "")
    std.FooterIsOn = False
    if styled:
        std.TopMargin = 2500
    w = Writer(doc, styled)
    w.para("Marlowe & Finch Architects", "Kicker", ParaTopMargin=0)
    w.para("14 Quarry Lane, Suite 3 \u00b7 Westbrook \u00b7 hello@marlowefinch.example", "Meta",
           BottomBorder=border(HAIR, 9), BottomBorderDistance=300, ParaBottomMargin=1500)
    w.para("12 December 2026", "Text body", ParaBottomMargin=700)
    w.para("Ms. Ines Okafor", "Text body", ParaBottomMargin=0)
    w.para("Director of Facilities", "Text body", ParaBottomMargin=0)
    w.para("Cedar Hollow Community Library", "Text body", ParaBottomMargin=0)
    w.para("88 Orchard Street, Westbrook", "Text body", ParaBottomMargin=900)
    w.para("Re: Reading room renovation, revised schedule", "Heading 4", ParaTopMargin=0,
           ParaBottomMargin=300)
    w.para("Dear Ms. Okafor,", "Text body")
    w.para("Thank you for meeting with us last week. We have revised the renovation schedule to keep "
           "the reading room open on weekday afternoons, and this letter sets out what changes and "
           "what stays the same.")
    w.para("Work on the east wall now begins in February and finishes before the spring reading "
           "programme. The quiet-study alcoves move to the second floor for six weeks, and the "
           "children’s section is untouched. We have also moved the noisiest work to Saturdays, "
           "when the building is closed.")
    w.para("If the revised dates suit you, we will send the final contract for signature on "
           "Monday. Please call me directly with any questions.")
    w.para("Kind regards,", "Text body", ParaTopMargin=300, ParaBottomMargin=1500)
    w.para("Maren Finch", "Text body", CharWeight=150.0, ParaBottomMargin=0)
    w.para("Principal, Marlowe & Finch Architects", "Meta")
    return doc


def build_memo(doc, styled=True):
    _prepare(doc, styled, "Internal \u00b7 Brightwater Logistics")
    w = Writer(doc, styled)
    w.para("Memo", "Kicker", ParaTopMargin=0)
    w.para("Dock scheduling pilot: results and next steps", "Title", CharHeight=28.0)
    _para(doc, "Memo Line", "Text body", **(dict(ParaBottomMargin=80, ParaTopMargin=0,
          ParaTabStops=(_tab(2200),)) if styled else {}))
    for label, value in (("To", "Operations leads, all depots"),
                         ("From", "Priya Raman, Network Planning"),
                         ("Date", "4 December 2026"),
                         ("Subject", "Pilot results and recommendation")):
        w.runs([(label + "\t", "Strong Emphasis"), (value, None)], style="Memo Line")
    w.para("", "Text body", BottomBorder=border(HAIR, 9), ParaBottomMargin=400)
    w.para("Summary", "Heading 2")
    w.para("The four-week dock scheduling pilot cut average truck wait time from 52 to 31 minutes at "
           "the three pilot depots. We recommend extending the pilot to every depot in January.")
    w.para("What we measured", "Heading 2")
    w.bullets(["Average wait time per truck, measured at gate-in and first scan.",
               "Dock utilisation between 06:00 and 18:00.",
               "Driver-reported delays, from the end-of-shift form."])
    w.para("Decision needed", "Heading 2")
    w.para("Approve the January rollout and the two additional scheduling coordinators by "
           "11 December. Without the coordinators, the gains erode within a month.", "Callout")
    w.para("Next steps", "Heading 2")
    w.bullets(["Planning drafts the rollout calendar by 14 December.",
               "Depot leads nominate a scheduling owner by 18 December.",
               "Finance confirms the coordinator budget by 18 December."], numbered=True)
    return doc
