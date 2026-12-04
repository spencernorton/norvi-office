"""Writer's style buttons: an "Aa" sample in each style's font from the default template, as icon artwork.

The outlines are generated once from the fonts with fontTools and committed in style_samples.json, so the
package build needs neither the fonts nor fontTools. Run this file to regenerate it after the template's
fonts change; tests compare the recorded font digests with the installed fonts when they are present.
"""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "style_samples.json"
WIDTH, HEIGHT = 44, 28
TEXT = "Aa"
INTER = Path("/usr/share/fonts/opentype/inter")
FONTS = {
    "inter": (INTER / "Inter-Regular.otf", None),
    "inter-italic": (INTER / "Inter-Italic.otf", None),
    "inter-bold": (INTER / "Inter-Bold.otf", None),
    "display": (INTER / "InterDisplay-SemiBold.otf", None),
    "serif": (HERE.parent / "design-pack/fonts/files/SourceSerif4[opsz,wght].ttf", {"wght": 400, "opsz": 18}),
    "mono": (Path("/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf"), None),
}
# Icon name (the command path in lower case) -> font, size in px, tracking in em, colour role, decoration.
# The default template (design pack): Body Text Inter 10.5 pt, Title and headings Inter Display Semibold,
# Heading 3 in the accent, Subtitle and Caption grey, Block Quotation Source Serif 4 with an accent rule,
# Preformatted Text JetBrains Mono on a tint, Emphasis italic, Strong Emphasis bold.
SAMPLES = {
    "bodytext": ("inter", 17, 0, "ink", None),
    "heading1": ("display", 20, -0.01, "ink", None),
    "heading2": ("display", 17, 0, "ink", None),
    "heading3": ("display", 14.5, 0, "accent", None),
    "title": ("display", 24, -0.02, "ink", None),
    "subtitle": ("inter", 17, 0, "quiet", None),
    "quote": ("serif", 18, 0, "ink", "rule"),
    "code": ("mono", 13, 0, "ink", "field"),
    "emphasis": ("inter-italic", 17, 0, "ink", None),
    "strong": ("inter-bold", 17, 0, "ink", None),
    "caption": ("inter-italic", 13, 0, "quiet", None),
    "default": ("inter", 16, 0, "ink", None),
}
RULE = (8, 5, 2, 18)   # The quotation's accent rule: x, y, width, height.
FIELD_PAD = (5, 3, 4)  # The code tint around the em box: horizontal, top, bottom.


def number(value):
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def outline(path, axes, size, tracking, left, right):
    """The text's outline as SVG path data, centred in [left, right] x [0, HEIGHT]; also its em box."""
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont

    font = TTFont(path)
    if axes:
        from fontTools.varLib import instancer
        font = instancer.instantiateVariableFont(font, axes)
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    unit = font["head"].unitsPerEm
    placed, advance = [], 0
    for character in TEXT:
        name = cmap[ord(character)]
        placed.append((name, advance))
        advance += glyphs[name].width + tracking * unit
    bounds = BoundsPen(glyphs)
    for name, offset in placed:
        glyphs[name].draw(TransformPen(bounds, (1, 0, 0, 1, offset, 0)))
    x_min, y_min, x_max, y_max = bounds.bounds
    scale = size / unit
    # Centre the ink: font units have y up, the icon has y down.
    dx = (left + right) / 2 - (x_min + x_max) / 2 * scale
    dy = HEIGHT / 2 + (y_min + y_max) / 2 * scale
    pen = SVGPathPen(glyphs, ntos=number)
    for name, offset in placed:
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, dx + offset * scale, dy)))
    hhea = font["hhea"]
    em = (dx + x_min * scale, dy - hhea.ascent * scale, (x_max - x_min) * scale, (hhea.ascent - hhea.descent) * scale)
    return pen.getCommands(), em


def generate():
    samples = {}
    for name, (face, size, tracking, role, decoration) in SAMPLES.items():
        path, axes = FONTS[face]
        left = RULE[0] + RULE[2] + 3 if decoration == "rule" else 0
        d, em = outline(path, axes, size, tracking, left, WIDTH)
        sample = {"d": d, "role": role}
        if decoration == "rule":
            sample["rule"] = list(RULE)
        elif decoration == "field":
            x, _, width, _ = em
            pad, top, bottom = FIELD_PAD
            # The tint hugs the text's em box like an inline code span; centred, as the text is.
            height = size + top + bottom
            sample["field"] = [round(x - pad, 2), round((HEIGHT - height) / 2, 2),
                               round(width + 2 * pad, 2), round(height, 2)]
        samples[name] = sample
    digests = {face: sha256(path.read_bytes()).hexdigest() for face, (path, _) in FONTS.items()}
    return {"size": [WIDTH, HEIGHT], "text": TEXT, "fonts": digests, "samples": samples}


def load():
    return json.loads(DATA.read_text(encoding="utf-8"))


def svg(name, colours, data=None):
    """One sample's SVG. `colours` maps ink, quiet, accent and field (a fill and opacity pair)."""
    data = data or load()
    sample = data["samples"][name]
    width, height = data["size"]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}">']
    if "field" in sample:
        x, y, w, h = sample["field"]
        fill, opacity = colours["field"]
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{fill}" '
                     f'fill-opacity="{opacity}"/>')
    if "rule" in sample:
        x, y, w, h = sample["rule"]
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="1" fill="{colours["accent"]}"/>')
    parts.append(f'<path d="{sample["d"]}" fill="{colours[sample["role"]]}"/></svg>')
    return "".join(parts)


if __name__ == "__main__":
    DATA.write_text(json.dumps(generate(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("wrote", DATA)
