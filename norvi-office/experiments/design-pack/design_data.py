"""Single source of truth for the Norvi design pack.

Everything the build turns into configuration, palettes, themes and font
tables lives here, so the extension, the tests and the gallery cannot drift
apart. Standard library only.
"""

# --- Chart series palette --------------------------------------------------
# Twelve slots, fixed order, never cycled by hue. Slots 1-8 were validated
# with the dataviz palette validator against the matching surface:
#   light (#FFFFFF): lightness band, chroma floor, adjacent CVD separation
#     (worst 10.2, protan/deutan), normal-vision floor (worst 20.2) all PASS;
#     contrast below 3:1 for orange, aqua, magenta, amber and cyan, so those
#     marks need a legend or direct labels (the chart styles always add one).
#   dark (#1C1C22): all PASS, adjacent CVD worst 7.8 (floor band: legal with
#     the legend and the surface gaps the styles draw).
# Slots 9-12 extend the cycle for 9+ series; they pass the same gates in the
# light order and are only guaranteed in light mode.
SERIES_LIGHT = (
    "#6A4CE2", "#F47230", "#00B894", "#EC4647", "#257DE0", "#008A17",
    "#EE7FAC", "#F2A600", "#1FA3C7", "#7A9A1F", "#B34AB0", "#A8541F",
)
SERIES_DARK = (
    "#9887EF", "#E76624", "#00A888", "#EB6263", "#338CED", "#0AAC23",
    "#E24D8B", "#D28E05", "#1FA3C7", "#80A024", "#C05CC0", "#C0652B",
)
SURFACE_LIGHT = "#FFFFFF"
SURFACE_DARK = "#1C1C22"

# Norvi document tokens (match the accent palette in the live-tools pack).
ACCENT = "#7460D4"
ACCENT_TEXT = "#514294"
INK = "#272727"
INK_SECONDARY = "#6B6B76"
HAIRLINE = "#E3E1EA"
QUIET_FILL = "#F4F2FC"

# --- Colour themes -----------------------------------------------------------
# 12 slots, LibreOffice .theme order. accent1..6 were validated as light
# categorical sets (all PASS) with the same validator.
THEMES = {
    "Norvi": dict(
        dark1="#25222F", light1="#FFFFFF", dark2="#514294", light2="#F4F2FC",
        accents=("#6A4CE2", "#F47230", "#00B894", "#257DE0", "#EE7FAC", "#F2A600"),
        hyperlink="#5B46C4", followed="#7A4FA0"),
    "Graphite": dict(
        dark1="#1F2328", light1="#FFFFFF", dark2="#3B4350", light2="#F1F2F4",
        accents=("#2F6FEB", "#D9822B", "#0F9D8A", "#C2413A", "#7E57C2", "#A07F2E"),
        hyperlink="#2F6FEB", followed="#6B4FA0"),
    "Ocean": dict(
        dark1="#0E2233", light1="#FFFFFF", dark2="#0B6E99", light2="#EAF4F8",
        accents=("#0B6E99", "#E0702E", "#12A594", "#7B5EA7", "#C9A227", "#D1495B"),
        hyperlink="#0B6E99", followed="#6B4FA0"),
    "Evergreen": dict(
        dark1="#1A2B22", light1="#FFFFFF", dark2="#2F5D46", light2="#EEF4EF",
        accents=("#2F8F5B", "#D99A1F", "#3B82C4", "#C2413A", "#8A5FB0", "#E0702E"),
        hyperlink="#2F6D9A", followed="#6B4FA0"),
    "Ember": dict(
        dark1="#2A1D18", light1="#FFFFFF", dark2="#8A2F0A", light2="#FBF1EA",
        accents=("#C2410C", "#12A594", "#D4A017", "#7C3AED", "#BE185D", "#2F6FEB"),
        hyperlink="#2F5FD0", followed="#6B4FA0"),
    "Rose": dict(
        dark1="#2B1D26", light1="#FFFFFF", dark2="#9D2A5C", light2="#FBEFF4",
        accents=("#D9467D", "#1C8FB0", "#E0902E", "#7C4DD8", "#2F9E5B", "#C2413A"),
        hyperlink="#7C4DD8", followed="#6B4FA0"),
}
THEME_SLOTS = ("dark1", "light1", "dark2", "light2", "accent1", "accent2",
               "accent3", "accent4", "accent5", "accent6", "hyperlink",
               "followed-hyperlink")


def theme_slots(name):
    """Return [(slot, '#RRGGBB'), ...] in LibreOffice's .theme order."""
    t = THEMES[name]
    out = [("dark1", t["dark1"]), ("light1", t["light1"]),
           ("dark2", t["dark2"]), ("light2", t["light2"])]
    out += [("accent%d" % (i + 1), c) for i, c in enumerate(t["accents"])]
    out += [("hyperlink", t["hyperlink"]), ("followed-hyperlink", t["followed"])]
    return out


def theme_display(name):
    """Name shown in LibreOffice (prefixed so it never collides with a stock theme)."""
    return "Norvi" if name == "Norvi" else "Norvi " + name


def theme_xml(name):
    rows = "\n".join('        <color name="%s" color="%s" />' % (s, c)
                     for s, c in theme_slots(name))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n\n<theme name="%s">\n'
            '    <theme-colors name="%s">\n%s\n    </theme-colors>\n</theme>\n'
            % (theme_display(name), theme_display(name), rows))


def _mix(a, b, t):
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))


def palette_soc(name):
    """A .soc palette that mirrors a theme: the 12 slots, then 85% tints."""
    rows = []
    label = {"dark1": "Text", "light1": "Paper", "dark2": "Deep", "light2": "Quiet fill",
             "hyperlink": "Link", "followed-hyperlink": "Visited link"}
    for slot, col in theme_slots(name):
        rows.append((label.get(slot, "Accent " + slot[-1]), col))
    for i, col in enumerate(THEMES[name]["accents"]):
        rows.append(("Accent %d tint" % (i + 1), _mix(col, "#FFFFFF", 0.86)))
    body = "\n".join('  <draw:color draw:name="%s" draw:color="%s"/>' % r for r in rows)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ooo:color-table xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"\n'
            '                 xmlns:ooo="http://openoffice.org/2004/office">\n%s\n</ooo:color-table>\n' % body)


# --- Fonts -------------------------------------------------------------------
# (requested name, ordered substitutes, kind)
#   kind "metric": same advance widths, so line and page breaks survive.
#   kind "design": closest open design; widths differ, so breaks can move.
REPLACEMENTS = (
    ("Aptos", "Inter;Source Sans 3;Carlito", "design"),
    ("Aptos Display", "Inter Display;Inter;Carlito", "design"),
    ("Aptos Narrow", "IBM Plex Sans Condensed;Source Sans 3;Carlito", "design"),
    ("Aptos Serif", "Source Serif 4;Gelasio;Caladea", "design"),
    ("Aptos Mono", "IBM Plex Mono;JetBrains Mono;DejaVu Sans Mono", "design"),
    ("Calibri", "Carlito", "metric"),
    ("Calibri Light", "Carlito", "metric"),
    ("Cambria", "Caladea", "metric"),
    ("Segoe UI", "Selawik;Inter;Carlito", "metric"),
    ("Segoe UI Semibold", "Selawik Semibold;Selawik;Inter", "metric"),
    ("Segoe UI Light", "Selawik Light;Selawik;Inter", "metric"),
    ("Helvetica Neue", "Inter;Liberation Sans", "design"),
    ("SF Pro", "Inter;Liberation Sans", "design"),
    ("SF Pro Text", "Inter;Liberation Sans", "design"),
    ("SF Pro Display", "Inter Display;Inter;Liberation Sans", "design"),
    (".SF NS", "Inter;Liberation Sans", "design"),
    ("New York", "Source Serif 4;Gelasio;Caladea", "design"),
    ("Georgia", "Gelasio", "metric"),
    ("Avenir", "Plus Jakarta Sans;Nunito Sans;Inter", "design"),
    ("Avenir Next", "Plus Jakarta Sans;Nunito Sans;Inter", "design"),
    ("Menlo", "DejaVu Sans Mono", "metric"),
    ("SF Mono", "JetBrains Mono;IBM Plex Mono;DejaVu Sans Mono", "design"),
    ("Consolas", "Inconsolata;IBM Plex Mono;DejaVu Sans Mono", "design"),
    ("Palatino", "P052;TeX Gyre Pagella;Source Serif 4", "metric"),
    ("Palatino Linotype", "P052;TeX Gyre Pagella;Source Serif 4", "metric"),
    ("Book Antiqua", "P052;TeX Gyre Pagella;Source Serif 4", "design"),
    ("Garamond", "EB Garamond;Source Serif 4", "design"),
    ("Century Gothic", "URW Gothic;Plus Jakarta Sans;Inter", "design"),
)

# Modern defaults per module, as VCL candidate lists (first installed wins).
# Inter is a Recommends of the package; the tails keep documents sane if it
# is missing.
SANS_BODY = "Inter;Source Sans 3;IBM Plex Sans;Carlito;Liberation Sans"
SANS_HEAD = "Inter Display;Inter;Source Sans 3;Carlito;Liberation Sans"
MONO = "JetBrains Mono;IBM Plex Mono;DejaVu Sans Mono;Liberation Mono"
SERIF = "Source Serif 4;Gelasio;Caladea;Liberation Serif"

# Fonts the build downloads (OFL), pinned by checksum in fonts/fonts.lock.json.
BUNDLED_FONTS = ("Source Serif 4", "Gelasio", "Plus Jakarta Sans", "Selawik")
