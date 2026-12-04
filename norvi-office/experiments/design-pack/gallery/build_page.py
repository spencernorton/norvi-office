#!/usr/bin/env python3
"""Build the offline before/after gallery page from render.py's manifest.json.

    python3 build_page.py OUTDIR

OUTDIR must contain manifest.json, images/ and samples/ (render.py makes them)
and assets/fonts/PlusJakartaSans.ttf (OFL, copied by the caller). The page has
no external requests: one HTML file, inline CSS and JS.
"""
import html
import json
import struct
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
M = json.loads((OUT / "manifest.json").read_text())


def size(name):
    with open(OUT / "images" / name, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def img(name, alt, cls="", lazy=True):
    w, h = size(name)
    return ('<img class="%s" src="images/%s" width="%d" height="%d" alt="%s"%s>'
            % (cls, name, w, h, html.escape(alt), ' loading="lazy"' if lazy else ""))


_ids = iter(range(1, 10000))


def compare(pairs, alt, tabs=None, initial="compare", pills=None, pill_label=None):
    """A before/after stage. pairs: [(before_name, after_name)] (one per tab).
    pills: optional {label: after_name} that swap the after image."""
    n = next(_ids)
    first_b, first_a = pairs[0]
    w, h = size(first_a)
    tab_html = ""
    if tabs:
        tab_html = ('<div class="seg" role="group" aria-label="%s">%s</div>' % (
            html.escape(tabs[0]), "".join(
                '<button type="button" data-tab="%d" aria-pressed="%s">%s</button>' % (
                    i, "true" if i == 0 else "false", html.escape(t))
                for i, t in enumerate(tabs[1]))))
    pill_html = ""
    if pills:
        pill_html = ('<div class="seg" role="group" aria-label="%s">%s</div>' % (
            html.escape(pill_label or "Style"), "".join(
                '<button type="button" data-pill="%s" aria-pressed="%s">%s</button>' % (
                    html.escape(v), "true" if i == 0 else "false", html.escape(k))
                for i, (k, v) in enumerate(pills.items()))))
    data = html.escape(json.dumps([list(p) for p in pairs]))
    return f'''
<figure class="cmp" data-mode="{initial}" data-pairs="{data}" id="cmp{n}">
  <div class="stage" style="aspect-ratio:{w}/{h};--r:{w/h:.4f}">
    <img class="a" src="images/{first_a}" width="{w}" height="{h}" alt="After: {html.escape(alt)}" loading="lazy">
    <div class="clip"><img class="b" src="images/{first_b}" width="{w}" height="{h}" alt="Before: {html.escape(alt)}" loading="lazy"></div>
    <input class="slide" type="range" min="0" max="100" value="50" aria-label="Reveal before (left) and after (right)">
    <span class="tag tb">Before</span><span class="tag ta">After</span>
  </div>
  <div class="bar">
    <div class="seg" role="group" aria-label="View">
      <button type="button" data-mode="before" aria-pressed="false">Before</button>
      <button type="button" data-mode="compare" aria-pressed="true">Compare</button>
      <button type="button" data-mode="after" aria-pressed="false">After</button>
    </div>
    {tab_html}{pill_html}
    <button type="button" class="zoom" aria-label="Open full size">Full size</button>
  </div>
</figure>'''


def sheet(before, after, label, cols=3, alt_before="", alt_after=""):
    """A contact sheet that flips between two sets of images."""
    n = next(_ids)

    def cells(names, side, alt):
        return "".join(
            '<li><button type="button" class="cell" data-src="images/%s" data-i="%d" aria-label="%s %d, open full size">%s</button></li>'
            % (nm, i, html.escape(alt), i + 1, img(nm, "%s %d" % (alt, i + 1)))
            for i, nm in enumerate(names))
    return f'''
<div class="sheet" id="sheet{n}" data-mode="after" style="--cols:{cols}">
  <div class="bar">
    <div class="seg" role="group" aria-label="{html.escape(label)}">
      <button type="button" data-mode="before" aria-pressed="false">Before</button>
      <button type="button" data-mode="after" aria-pressed="true">After</button>
    </div>
  </div>
  <ul class="grid gb">{cells(before, "b", alt_before)}</ul>
  <ul class="grid ga">{cells(after, "a", alt_after)}</ul>
</div>'''


def section(sid, title, intro, body):
    return f'<section id="{sid}"><h2>{html.escape(title)}</h2><p class="lede">{intro}</p>{body}</section>'


docs = M["documents"]
parts = []

# Report
r = docs["report"]
parts.append(section(
    "report", "A report that reads like a document",
    "The same text, table and chart, first in stock LibreOffice 26.2, then from the Norvi Report template. "
    "Body copy is 10.5 pt with a 128 percent line height; the table and the chart are styled by the pack.",
    compare(list(zip(r["before"], r["after"])), "Report page", tabs=("Page", ["Cover", "Page 2", "Page 3"]))))

# Calc
b = docs["budget"]
parts.append(section(
    "sheet", "A sheet you can hand to someone",
    "Banded table, quiet number formats, blue inputs and a chart in the pack's palette. Stock LibreOffice on the left of the slider.",
    compare([(b["before"][0], b["after"][0])], "Budget sheet with chart")))

# Letter + brief
letter, br = docs["letter"], docs["brief"]
parts.append(section(
    "letters", "Letter and brief",
    "Two plain templates for everyday writing. Same fonts and spacing as the report.",
    '<div class="two">%s%s</div>' % (
        compare([(letter["before"][0], letter["after"][0])], "Letter"),
        compare([(br["before"][0], br["after"][0])], "Brief"))))

# Charts
c = M["charts"]
pills = {"Clean": c["clean"], "Soft": c["soft"], "Bold": c["bold"], "Mono": c["mono"],
         "Dark": c["dark"], "Dark bold": c["dark-bold"]}
parts.append(section(
    "charts", "Chart styles",
    "Nine chart types under each preset, from one call to <code>apply_chart_style</code>. Before is the stock look "
    "(grey wall, heavy borders, bevelled legend). The palette was checked with the data-viz validator for contrast and colour-vision separation.",
    compare([(c["stock"], c["clean"])], "Chart grid", pills=pills, pill_label="Preset")))

# Tables
t = M["tables"]
parts.append(section(
    "tables", "Table styles",
    "Five styles appear in the Table Styles list in Writer and in AutoFormat in Calc. Before shows five of the stock styles: %s. After: %s."
    % (", ".join(t["before_names"]), ", ".join(t["after_names"])),
    compare([(t["before"], t["after"])], "Table styles in Writer")))

# Decks
deck_tabs = []
for name, d in M["decks"].items():
    deck_tabs.append((name, d))
deck_html = ""
for i, (name, d) in enumerate(deck_tabs):
    deck_html += '<div class="deck" data-deck="%s"%s><h3>%s</h3>%s</div>' % (
        name, "" if i == 0 else " hidden", name,
        sheet(d["before"], d["after"], name + " slides", cols=3,
              alt_before="%s deck in stock LibreOffice, slide" % name,
              alt_after="%s deck, slide" % name))
parts.append(section(
    "slides", "Three decks",
    "Aurora is dark, Paper is light and editorial, Studio is bold colour. Each has five masters: title, content, two column, section, big number. "
    "Open a slide to drag the before/after reveal. Before is the same text on the stock master.",
    '<div class="seg decks" role="group" aria-label="Deck">%s</div>%s' % (
        "".join('<button type="button" data-deck="%s" aria-pressed="%s">%s</button>' % (
            n, "true" if i == 0 else "false", n) for i, (n, _) in enumerate(deck_tabs)), deck_html)))

# Themes
th = M["themes"]
swatch = compare([(th["before_swatches"], th["after_swatches"])], "Theme colour swatches")
applied = sheet([x["image"] for x in th["before_applied"]], [x["image"] for x in th["after_applied"]],
                "Theme set", cols=3, alt_before="Stock theme applied", alt_after="Norvi theme applied")
parts.append(section(
    "themes", "Colour themes",
    "Twelve slots each, in LibreOffice's own theme format. The six Norvi sets are copied into the profile by the extension and "
    "listed beside the stock seven; the applied slides set each theme on a master through the API and read their colours back from it.",
    swatch + '<h3>Applied</h3>' + applied))

# Fonts
sp = M["specimen"]
parts.append(section(
    "fonts", "The font library",
    "Left: the fonts stock LibreOffice has to work with on this machine. Right: the library. Inter and Inter Display carry body and headings; "
    "Plus Jakarta Sans, Source Serif 4, Gelasio and Selawik are bundled (OFL); the rest are Ubuntu packages the pack recommends.",
    compare(list(zip(sp["before"] + [sp["before"][-1]] * (len(sp["after"]) - len(sp["before"])), sp["after"])),
            "Font specimen", tabs=("Page", ["1", "2"][:len(sp["after"])]))))

# Replacement
rp = M["replacement"]
parts.append(section(
    "replace", "Word and Mac fonts that are not installed",
    "One .docx that asks for Aptos, Calibri, Segoe UI, Cambria, Georgia, Helvetica Neue, Avenir Next, Garamond, Consolas and Menlo. "
    "Before: every unknown name falls back to a serif. After: metric-compatible fonts where they exist "
    "(Carlito, Caladea, Gelasio, Selawik), the closest open design elsewhere.",
    compare([(rp["before"], rp["after"])], "Replacement table")))

nav = [("report", "Report"), ("sheet", "Sheet"), ("letters", "Letter and brief"), ("charts", "Charts"),
       ("tables", "Tables"), ("slides", "Decks"), ("themes", "Themes"), ("fonts", "Fonts"),
       ("replace", "Font replacement"), ("files", "Files")]
nav_html = "".join('<a href="#%s">%s</a>' % n for n in nav)

samples = sorted(p.name for p in (OUT / "samples").iterdir())
files_html = "<ul class=\"files\">%s<li><a href=\"NorviDesign.oxt\" download>NorviDesign.oxt</a> The extension, with fonts and templates inside.</li></ul>" % "".join(
    '<li><a href="samples/%s" download>%s</a></li>' % (s, s) for s in samples)

page = open(Path(__file__).with_name("page.template.html")).read()
page = page.replace("{{NAV}}", nav_html).replace("{{SECTIONS}}", "\n".join(parts)).replace("{{FILES}}", files_html)
(OUT / "index.html").write_text(page, encoding="utf-8")
print(OUT / "index.html")
