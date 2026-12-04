"""Three Impress decks: Aurora (dark), Paper (light editorial), Studio (bold colour).

Each deck has five masters (Title, Content, Two Column, Section, Big Number)
with their own placeholder styles, and a sample slide for each. Slide size is
16:9 (28 x 15.75 cm). Fictional content only.
"""
from com.sun.star.awt import Point, Size  # noqa: F401
from docs_common import QUARTERS, REVENUE, enum, fixed_line, impress_chart, rgb, uno

W, H = 28000, 15750
SEMI = 110.0
BOLD = 150.0

DECKS = {
    "Aurora": dict(
        dark=True, bg="#14131C", alt_bg="#1C1B28", fg="#F4F2FF", muted="#B5B1C9", accent="#9887EF",
        accent2="#E76624", rule="#3A3850", display="Inter Display", display_weight=SEMI,
        body="Inter", kicker_color="#9887EF", number_color="#9887EF", chart_preset="clean"),
    "Paper": dict(
        dark=False, bg="#FBF9F4", alt_bg="#F2EEE4", fg="#1E1B16", muted="#6D675B", accent="#B4532A",
        accent2="#1E1B16", rule="#D9D2C1", display="Source Serif 4", display_weight=SEMI,
        body="Inter", kicker_color="#B4532A", number_color="#B4532A", chart_preset="soft"),
    "Studio": dict(
        dark=False, bg="#FFFFFF", alt_bg="#F3F0FF", fg="#1B1740", muted="#5E5A80", accent="#5B3FD6",
        accent2="#F2A600", rule="#E3E1EA", display="Plus Jakarta Sans", display_weight=BOLD,
        body="Plus Jakarta Sans", kicker_color="#5B3FD6", number_color="#F2A600", chart_preset="bold"),
}
_STATE = {"styled": True}
MASTERS = ("Title", "Content", "Two Column", "Section", "Big Number")


def _shape(doc, master, service, x, y, w, h, fill=None, line=None, line_w=0, alpha=0, name=None):
    s = doc.createInstance("com.sun.star.drawing." + service)
    master.add(s)
    s.Position = Point(x, y)
    s.Size = Size(w, h)
    if fill:
        s.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
        s.FillColor = rgb(fill)
        s.FillTransparence = alpha
    else:
        s.FillStyle = enum("com.sun.star.drawing.FillStyle", "NONE")
    if line:
        s.LineStyle = enum("com.sun.star.drawing.LineStyle", "SOLID")
        s.LineColor = rgb(line)
        s.LineWidth = line_w
        s.LineTransparence = alpha if not fill else 0
    else:
        s.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
    if name:
        s.Name = name
    return s


def _placeholder(doc, master, service, x, y, w, h):
    s = doc.createInstance("com.sun.star.presentation." + service)
    master.add(s)
    s.Position = Point(x, y)
    s.Size = Size(w, h)
    return s


def _set_style(style, **props):
    for key, value in props.items():
        try:
            setattr(style, key, value)
        except Exception as error:
            print("  note: style %s.%s (%s)" % (style.Name, key, type(error).__name__))


def _bullets(style, deck, size_pt):
    """Bullet in the accent colour, hanging indent, three levels."""
    try:
        rules = style.NumberingRules
    except Exception:
        return
    for level in range(min(3, rules.Count)):
        props = list(rules.getByIndex(level))
        new = []
        for p in props:
            if p.Name == "BulletChar":
                p.Value = "•" if level != 1 else "–"
            elif p.Name == "BulletColor":
                p.Value = rgb(deck["accent"])
            elif p.Name == "LeftMargin":
                p.Value = 700 + level * 700
            elif p.Name == "FirstLineIndent":
                p.Value = -700
            elif p.Name == "BulletRelSize":
                p.Value = 90
            new.append(p)
        uno.invoke(rules, "replaceByIndex", (level, uno.Any("[]com.sun.star.beans.PropertyValue", tuple(new))))
    style.NumberingRules = rules


def style_master(doc, master, deck, kind, bg=None):
    family = doc.StyleFamilies.getByName(master.Name)
    d = deck
    sizes = {"Title": (46, 20), "Content": (30, 20), "Two Column": (30, 18),
             "Section": (58, 22), "Big Number": (30, 20)}[kind]
    title_color = d["fg"]
    if deck.get("name") == "Studio" and kind in ("Title", "Section"):
        title_color = "#FFFFFF"
    muted = d["muted"]
    if deck.get("name") == "Studio" and kind in ("Title", "Section"):
        muted = "#E8E2FF" if kind == "Title" else "#FFFFFF"
    if deck.get("name") == "Studio" and kind == "Big Number":
        title_color, muted = "#FFFFFF", "#CFC8F5"
    body_color = title_color if deck.get("name") == "Studio" and kind != "Content" and kind != "Two Column" else d["fg"]
    _set_style(family.getByName("title"), CharFontName=d["display"], CharHeight=float(sizes[0]),
               CharWeight=d["display_weight"], CharColor=rgb(title_color),
               ParaAdjust=0, ParaLineSpacing=fixed_line(95 if kind in ("Title", "Section") else 100),
               ParaBottomMargin=0, ParaTopMargin=0)
    _set_style(family.getByName("subtitle"), CharFontName=d["body"], CharHeight=float(sizes[1]),
               CharWeight=100.0, CharColor=rgb(muted), ParaAdjust=0, ParaLeftMargin=0,
               ParaLineSpacing=fixed_line(115))
    for n in range(1, 4):
        st = family.getByName("outline%d" % n)
        _set_style(st, CharFontName=d["body"], CharHeight=float(sizes[1] - (n - 1) * 2),
                   CharWeight=100.0, CharColor=rgb(body_color if n == 1 else muted), ParaAdjust=0,
                   ParaTopMargin=0, ParaBottomMargin=420 if n == 1 else 260,
                   ParaLineSpacing=fixed_line(112))
        _bullets(st, d, sizes[1])
    _set_style(family.getByName("background"), FillStyle=enum("com.sun.star.drawing.FillStyle", "SOLID"),
               FillColor=rgb(bg or d["bg"]))


def _background(master, color):
    bg = master.Background if hasattr(master, "Background") else None
    if bg is not None:
        bg.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
        bg.FillColor = rgb(color)
        master.Background = bg


def decorate(doc, master, deck, kind):
    d = deck
    name = d["name"]
    bg = d["bg"]
    if name == "Studio":
        bg = {"Title": "#5B3FD6", "Section": "#F47230", "Big Number": "#1B1740"}.get(kind, "#FFFFFF")
    elif name == "Aurora" and kind in ("Section", "Big Number"):
        bg = d["alt_bg"]
    _background(master, bg)
    while master.Count:
        master.remove(master.getByIndex(0))

    num_color = d["muted"]
    if name == "Studio" and kind in ("Title", "Section"):
        num_color = "#FFFFFF"
    if name == "Studio" and kind == "Big Number":
        num_color = "#CFC8F5"

    # ornaments first (behind the placeholders)
    if name == "Aurora":
        if kind == "Title":
            _shape(doc, master, "EllipseShape", 15400, -2600, 16000, 16000, line=d["accent"], line_w=35, alpha=55)
            _shape(doc, master, "EllipseShape", 18400, 400, 10000, 10000, line=d["accent"], line_w=18, alpha=60)
            _shape(doc, master, "EllipseShape", 22600, 4600, 1500, 1500, fill=d["accent"], alpha=0)
            _shape(doc, master, "RectangleShape", 2400, 4700, 900, 90, fill=d["accent"])
        elif kind == "Section":
            _shape(doc, master, "EllipseShape", 17000, 2600, 14000, 14000, line=d["accent"], line_w=35, alpha=60)
            _shape(doc, master, "RectangleShape", 2400, 6100, 900, 90, fill=d["accent"])
        elif kind == "Big Number":
            _shape(doc, master, "RectangleShape", 1800, 1000, 900, 90, fill=d["accent"])
        else:
            _shape(doc, master, "RectangleShape", 1800, 1000, 900, 90, fill=d["accent"])
            _shape(doc, master, "RectangleShape", 1800, 14300, 24400, 18, fill=d["rule"])
    elif name == "Paper":
        _shape(doc, master, "RectangleShape", 1800, 1100, 24400, 26, fill=d["fg"])
        if kind == "Title":
            _shape(doc, master, "RectangleShape", 1800, 14000, 24400, 18, fill=d["rule"])
        elif kind == "Section":
            _shape(doc, master, "RectangleShape", 1800, 14000, 24400, 18, fill=d["rule"])
            _shape(doc, master, "EllipseShape", 22000, 3400, 4200, 4200, fill=d["accent"])
        else:
            _shape(doc, master, "RectangleShape", 1800, 14200, 24400, 18, fill=d["rule"])
    else:  # Studio
        if kind == "Title":
            _shape(doc, master, "EllipseShape", 17600, 1800, 11200, 11200, fill=d["accent2"])
            _shape(doc, master, "EllipseShape", 15200, 8400, 6200, 6200, fill="#F47230")
            _shape(doc, master, "EllipseShape", 23600, 9800, 2400, 2400, fill="#FFFFFF")
        elif kind == "Section":
            _shape(doc, master, "EllipseShape", 19000, 3800, 9400, 9400, fill="#FFFFFF", alpha=82)
            _shape(doc, master, "EllipseShape", 22600, 1000, 3000, 3000, fill="#1B1740")
        elif kind == "Big Number":
            _shape(doc, master, "RectangleShape", 1800, 1200, 1500, 200, fill=d["accent2"])
        else:
            _shape(doc, master, "RectangleShape", 0, 0, 460, H, fill=d["accent"])
            _shape(doc, master, "EllipseShape", 25200, 700, 1400, 1400, fill=d["accent2"])

    # geometry of the placeholders
    geo = {
        "Title": ((2400, 5200, 14400, 5200), (2400, 10700, 13400, 2600)),
        "Content": ((1800, 1500, 24400, 2200), (1800, 4300, 24400, 9300)),
        "Two Column": ((1800, 1500, 24400, 2200), (1800, 4300, 24400, 9300)),
        "Section": ((2400, 6500, 14600, 5200), (2400, 12100, 13000, 1500)),
        "Big Number": ((1800, 1700, 24400, 2200), (1800, 4300, 24400, 9300)),
    }[kind]
    if name == "Paper" and kind == "Title":
        geo = ((2400, 4600, 17600, 5600), (2400, 10700, 14400, 2400))
    title = _placeholder(doc, master, "TitleTextShape", *geo[0])
    outline = _placeholder(doc, master, "OutlinerShape", *geo[1])
    if kind != "Title" and kind != "Section":
        sn = _placeholder(doc, master, "SlideNumberShape", W - 1800 - 1800, 14500, 1800, 700)
        sn.CharHeight = 9.0
        sn.CharColor = rgb(num_color)
        sn.CharFontName = d["body"]
        sn.ParaAdjust = 2
    style_master(doc, master, d, kind, bg)
    return title, outline


def build_masters(doc, deck_name):
    deck = dict(DECKS[deck_name])
    deck["name"] = deck_name
    masters = doc.MasterPages
    made = {}
    for i, kind in enumerate(MASTERS):
        master = masters.getByIndex(0) if i == 0 else masters.insertNewByIndex(masters.Count)
        master.Name = "%s %s" % (deck_name, kind)
        decorate(doc, master, deck, kind)
        made[kind] = master
    return deck, made


# --- sample slides ----------------------------------------------------------------------
def _slide(doc, master, layout, index=None):
    pages = doc.DrawPages
    page = pages.getByIndex(0) if index == 0 else pages.insertNewByIndex(pages.Count - 1)
    page.MasterPage = master
    page.Layout = layout
    return page


def _text(page, doc, deck, x, y, w, h, text, size, color, weight=100.0, font=None, adjust=0,
          caps=False, kerning=0):
    s = doc.createInstance("com.sun.star.drawing.TextShape")
    page.add(s)
    s.Position = Point(x, y)
    s.Size = Size(w, h)
    s.String = text
    s.CharHeight = float(size)
    if _STATE["styled"]:
        s.CharFontName = font or deck["body"]
        s.CharWeight = weight
        s.CharColor = rgb(color)
    s.ParaAdjust = adjust
    s.TextAutoGrowHeight = False
    s.TextWordWrap = True
    s.TextLeftDistance = s.TextRightDistance = s.TextUpperDistance = s.TextLowerDistance = 0
    if caps:
        s.CharCaseMap = 1
    if kerning:
        s.CharKerning = kerning
    return s


def build_slides(doc, deck_name, masters, deck, styled=True):
    _STATE["styled"] = styled
    d = deck
    studio = deck_name == "Studio"
    pages = doc.DrawPages
    # 1 title
    p = pages.getByIndex(0)
    p.MasterPage = masters["Title"]
    p.Layout = 0
    shapes = [p.getByIndex(i) for i in range(p.Count)]
    shapes[0].String = "Northgate Cycles quarterly review"
    shapes[0].Position, shapes[0].Size = Point(2400, 5200), Size(15200 if deck_name != "Paper" else 17200, 5000)
    shapes[1].Position, shapes[1].Size = Point(2400, 10700), Size(13400, 2600)
    shapes[1].String = {"Aurora": "Q4 2026 · Leadership team",
                        "Paper": "Q4 2026 · Prepared for the leadership team",
                        "Studio": "Q4 2026 · Leadership team"}[deck_name]
    kick_color = "#FFFFFF" if studio else d["kicker_color"]
    _text(p, doc, d, 2400, 4000 if deck_name != "Paper" else 3500, 12000, 600, "QUARTERLY REVIEW", 10, kick_color,
          weight=BOLD, caps=False, kerning=60)
    # 2 content
    p = _slide(doc, masters["Content"], 1)
    p.getByIndex(0).String = "What changed this quarter"
    p.getByIndex(1).String = ("Repeat customers reached 63 percent, up five points\nOn-time delivery held at "
                              "98 percent through the holiday peak\nThe new workshop in Eastgate opened "
                              "three weeks early\nReturns fell by a third after the sizing guide update")
    # 3 two columns
    p = _slide(doc, masters["Two Column"], 3)
    p.getByIndex(0).String = "Customers and operations"
    p.getByIndex(1).String = "Customers\nMembership grew 18 percent\nSupport replies under two hours\nFive new retail partners"
    p.getByIndex(2).String = "Operations\nSecond assembly line running\nParts lead time cut to nine days\nWarehouse moved to one shift"
    # 4 section
    p = _slide(doc, masters["Section"], 3)
    p.getByIndex(0).String = "Outlook for 2027"
    p.getByIndex(1).String = "Where we will invest next year"
    p.getByIndex(0).Position, p.getByIndex(0).Size = Point(2400, 6500), Size(14600, 5200)
    p.getByIndex(1).Position, p.getByIndex(1).Size = Point(2400, 12100), Size(13000, 1500)
    num = "02"
    _text(p, doc, d, 2400, 4800, 6000, 1400, num, 28, "#FFFFFF" if studio else d["number_color"],
          weight=BOLD, font=d["display"])
    # 5 big number
    p = _slide(doc, masters["Big Number"], 19)
    p.getByIndex(0).String = "The quarter in three numbers"
    cols = ((2400, "63%", "repeat customers"), (10400, "98%", "on-time delivery"),
            (18400, "+14%", "orders per day"))
    for x, big, cap in cols:
        color = d["number_color"]
        _text(p, doc, d, x, 5400, 7800, 3400, big, 66, color, weight=d["display_weight"],
              font=d["display"])
        _text(p, doc, d, x, 9600, 7000, 1200, cap, 18, "#CFC8F5" if studio else d["muted"])
    # 6 chart
    p = _slide(doc, masters["Content"], 19)
    p.getByIndex(0).String = "Revenue by channel"
    impress_chart(doc, p, "stacked", (18, 43, 244, 93), QUARTERS, REVENUE, title=None,
                  preset=d["chart_preset"] if styled else None, dark=d["dark"], text_scale=1.55)
    return doc


def build_deck(doc, deck_name, styled=True):
    if styled:
        deck, masters = build_masters(doc, deck_name)
    else:  # stock: the one default master for every slide, no ornaments
        deck = dict(DECKS[deck_name])
        deck["name"] = deck_name
        base = doc.MasterPages.getByIndex(0)
        masters = {kind: base for kind in MASTERS}
    build_slides(doc, deck_name, masters, deck, styled)
    return doc
