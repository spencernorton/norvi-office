"""Styles: list, inspect, create, change and Norvi presets applied to whole documents."""
from .docs import editing
from .util import ToolError, color, enum, hex_color, length, plain, script_url, struct, uno_message

FAMILIES = {
    "writer": {"paragraph": "ParagraphStyles", "character": "CharacterStyles", "page": "PageStyles",
               "list": "NumberingStyles", "frame": "FrameStyles", "table": "TableStyles", "cell": "CellStyles"},
    "calc": {"cell": "CellStyles", "page": "PageStyles", "graphics": "GraphicStyles"},
    "impress": {"graphics": "graphics", "table": "table", "cell": "cell"},
    "draw": {"graphics": "graphics", "table": "table", "cell": "cell"},
}
DEFAULT_FAMILY = {"writer": "paragraph", "calc": "cell", "impress": "graphics", "draw": "graphics"}
SEMIBOLD = 110.0
BOLD = 150.0

# Font stacks: the first installed family wins.
SANS = ("Inter", "Inter Variable", "Source Sans 3", "IBM Plex Sans", "Noto Sans", "Liberation Sans")
DISPLAY = ("Inter Display", "Inter", "Source Sans 3", "IBM Plex Sans", "Noto Sans")
SERIF = ("Source Serif 4", "Newsreader", "Literata", "IBM Plex Serif", "EB Garamond", "Noto Serif",
         "Liberation Serif")
MONO = ("JetBrains Mono", "IBM Plex Mono", "Cascadia Code", "DejaVu Sans Mono", "Liberation Mono")

PRESETS = {
    "modern": {"about": "Inter throughout, generous spacing, lavender accents (the Norvi default).",
               "body": SANS, "heading": DISPLAY, "size": 10.5, "line": 135, "ink": 0x1F1F26, "muted": 0x5E5E6B,
               "accent": 0x5B48C4, "h": (22, 15.5, 12.5, 11), "title": 32},
    "editorial": {"about": "Serif reading text with crisp sans headings, like a magazine or a Pages report.",
                  "body": SERIF, "heading": DISPLAY, "size": 11, "line": 140, "ink": 0x23211E, "muted": 0x6A645C,
                  "accent": 0x8C3B2E, "h": (24, 16, 13, 11.5), "title": 36},
    "classic": {"about": "Timeless serif for letters, essays and academic writing.",
                "body": ("EB Garamond", "Linux Libertine O", "Noto Serif", "Liberation Serif"),
                "heading": ("EB Garamond", "Linux Libertine O", "Noto Serif"), "size": 12, "line": 130,
                "ink": 0x1A1A1A, "muted": 0x55524D, "accent": 0x1F3A5F, "h": (22, 16, 13, 12), "title": 30},
    "compact": {"about": "Dense, businesslike layout for reports and specs.", "body": SANS, "heading": SANS,
                "size": 10, "line": 120, "ink": 0x16161C, "muted": 0x5E5E6B, "accent": 0x1F6FB2,
                "h": (16, 13, 11, 10), "title": 24},
}


def first_installed(ctx, stack):
    try:
        toolkit = ctx.ServiceManager.createInstanceWithContext("com.sun.star.awt.Toolkit", ctx)
        device = toolkit.createScreenCompatibleDevice(1, 1)
        names = {d.Name for d in device.getFontDescriptors()}
    except Exception:
        return stack[0]
    for name in stack:
        if name in names:
            return name
    return stack[-1]


def family_of(entry, family):
    family = family or DEFAULT_FAMILY.get(entry.kind)
    mapping = FAMILIES.get(entry.kind, {})
    if family not in mapping:
        raise ToolError(f"{entry.kind} style families: {', '.join(mapping)}.")
    return entry.model.getStyleFamilies().getByName(mapping[family])


def style_props(style):
    info = {}
    for name in ("ParentStyle", "FollowStyle", "CharFontName", "CharHeight", "CharWeight", "CharColor",
                 "ParaTopMargin", "ParaBottomMargin", "ParaLineSpacing", "ParaAdjust", "CellBackColor",
                 "BackColor", "Width", "Height", "TopMargin", "LeftMargin", "IsUserDefined", "IsInUse",
                 "DisplayName"):
        try:
            value = style.getPropertyValue(name)
            if name.endswith("Color"):
                value = hex_color(value)
            info[name] = plain(value)
        except Exception:
            pass
    return info


def apply_values(style, args):
    from .writer import font_props, paragraph_props
    errors = []
    values = {}
    values.update(font_props(args.get("font")))
    values.update(paragraph_props(args.get("paragraph")))
    if args.get("fill") is not None:
        value = color(args["fill"])
        values["CellBackColor" if _has(style, "CellBackColor") else "BackColor"] = value
    raw = args.get("props") or {}
    if script_url(raw):
        raise ToolError("Properties cannot carry macro, script or command URLs.")
    for name, value in raw.items():
        values[name] = value
    for name, value in values.items():
        try:
            style.setPropertyValue(name, value)
        except Exception as error:
            errors.append(f"{name}: {uno_message(error)}")
    return errors


def _has(obj, name):
    try:
        return obj.getPropertySetInfo().hasPropertyByName(name)
    except Exception:
        return False


def tool(entry, args):
    action = args["action"]
    if action == "presets":
        return {"text": "Norvi style presets:\n" + "\n".join(f"- {k}: {v['about']}" for k, v in PRESETS.items())}
    if action == "apply_preset":
        return apply_preset(entry, args.get("preset") or "modern")
    family = family_of(entry, args.get("family"))
    if action == "list":
        names = family.getElementNames()
        lines = []
        for name in names[:300]:
            style = family.getByName(name)
            flags = []
            try:
                if style.isInUse():
                    flags.append("in use")
                if style.isUserDefined():
                    flags.append("custom")
            except Exception:
                pass
            display = ""
            try:
                display = style.DisplayName
            except Exception:
                pass
            shown = name if not display or display == name else f"{name} ({display})"
            lines.append(f"- {shown}" + (f" [{', '.join(flags)}]" if flags else ""))
        return {"text": f"{len(names)} style(s)\n" + "\n".join(lines)}
    name = args.get("name")
    if not name:
        raise ToolError(f"{action} needs name.")
    with editing(entry, f"Style {action}", lock=False):
        if action == "get":
            if not family.hasByName(name):
                raise ToolError(f"No style {name!r}.")
            return {"data": style_props(family.getByName(name))}
        if action == "create":
            if family.hasByName(name):
                raise ToolError(f"A style named {name!r} exists; use set.")
            service = {"ParagraphStyles": "ParagraphStyle", "CharacterStyles": "CharacterStyle",
                       "PageStyles": "PageStyle", "CellStyles": "CellStyle", "NumberingStyles": "NumberingStyle",
                       "FrameStyles": "FrameStyle", "graphics": "Style", "GraphicStyles": "Style"}
            kind = service.get(family.getName() if hasattr(family, "getName") else "", None)
            style = entry.model.createInstance("com.sun.star.style." + (kind or _service_for(args, entry)))
            family.insertByName(name, style)
            if args.get("parent"):
                style.ParentStyle = args["parent"]
            errors = apply_values(style, args)
            return {"text": f"Created style {name}." + (f" Rejected: {'; '.join(errors)}" if errors else "")}
        if action == "set":
            if not family.hasByName(name):
                raise ToolError(f"No style {name!r}; use create.")
            style = family.getByName(name)
            if args.get("parent"):
                style.ParentStyle = args["parent"]
            errors = apply_values(style, args)
            return {"text": f"Updated style {name}." + (f" Rejected: {'; '.join(errors)}" if errors else "")}
        if action == "delete":
            style = family.getByName(name)
            if not style.isUserDefined():
                raise ToolError("Built-in styles cannot be deleted.")
            family.removeByName(name)
            return {"text": f"Deleted style {name}."}
    raise ToolError(f"Unknown styles action {action!r}.")


def _service_for(args, entry):
    family = args.get("family") or DEFAULT_FAMILY[entry.kind]
    return {"paragraph": "ParagraphStyle", "character": "CharacterStyle", "page": "PageStyle",
            "cell": "CellStyle", "list": "NumberingStyle", "frame": "FrameStyle"}.get(family, "Style")


def _set(style, **values):
    for name, value in values.items():
        try:
            style.setPropertyValue(name, value)
        except Exception:
            pass


def _spacing(percent):
    return struct("com.sun.star.style.LineSpacing", Mode=0, Height=int(percent))


def apply_preset(entry, name):
    if name not in PRESETS:
        raise ToolError(f"Unknown preset {name!r}. Presets: {', '.join(PRESETS)}.")
    spec = PRESETS[name]
    ctx = entry.ctx
    body = first_installed(ctx, spec["body"])
    heading = first_installed(ctx, spec["heading"])
    mono = first_installed(ctx, MONO)
    model = entry.model
    families = model.getStyleFamilies()
    with editing(entry, f"Apply {name} style preset"):
        if entry.kind == "writer":
            paras = families.getByName("ParagraphStyles")

            def para(style_name, **values):
                if paras.hasByName(style_name):
                    _set(paras.getByName(style_name), **values)

            para("Standard", CharFontName=body, CharHeight=float(spec["size"]), CharColor=spec["ink"],
                 ParaLineSpacing=_spacing(spec["line"]))
            para("Text body", ParaBottomMargin=length(f"{spec['size'] * 0.75}pt"), ParaTopMargin=0)
            para("Heading", CharFontName=heading, CharColor=spec["ink"], CharWeight=SEMIBOLD,
                 ParaLineSpacing=_spacing(115))
            for level, size in enumerate(spec["h"], 1):
                para(f"Heading {level}", CharFontName=heading, CharHeight=float(size), CharWeight=SEMIBOLD,
                     CharColor=spec["accent"] if level == 2 else spec["ink"],
                     ParaTopMargin=length(f"{size * 1.1}pt"), ParaBottomMargin=length(f"{size * 0.45}pt"),
                     ParaKeepTogether=True)
            para("Title", CharFontName=heading, CharHeight=float(spec["title"]), CharWeight=BOLD,
                 CharColor=spec["ink"], ParaAdjust=enum("com.sun.star.style.ParagraphAdjust", "LEFT"),
                 ParaBottomMargin=length("6pt"))
            para("Subtitle", CharFontName=heading, CharHeight=float(spec["size"] + 4), CharColor=spec["muted"],
                 ParaAdjust=enum("com.sun.star.style.ParagraphAdjust", "LEFT"), ParaBottomMargin=length("14pt"))
            para("Quotations", CharFontName=body, CharColor=spec["muted"], ParaLeftMargin=length("8mm"),
                 ParaRightMargin=length("8mm"), CharPosture=enum("com.sun.star.awt.FontSlant", "ITALIC"))
            para("Caption", CharFontName=heading, CharHeight=float(spec["size"] - 1.5), CharColor=spec["muted"],
                 CharPosture=enum("com.sun.star.awt.FontSlant", "NONE"))
            para("Figure", CharFontName=heading, CharHeight=float(spec["size"] - 1.5), CharColor=spec["muted"])
            para("Table Contents", CharFontName=heading if heading != body else body, CharHeight=float(spec["size"] - 1))
            para("Table Heading", CharFontName=heading, CharHeight=float(spec["size"] - 1), CharWeight=SEMIBOLD,
                 ParaAdjust=enum("com.sun.star.style.ParagraphAdjust", "LEFT"))
            para("Preformatted Text", CharFontName=mono, CharHeight=float(spec["size"] - 1.5))
            para("Header", CharFontName=heading, CharHeight=8.5, CharColor=spec["muted"])
            para("Footer", CharFontName=heading, CharHeight=8.5, CharColor=spec["muted"])
            chars = families.getByName("CharacterStyles")
            for style_name, values in (("Source Text", {"CharFontName": mono}),
                                       ("Internet link", {"CharColor": spec["accent"]}),
                                       ("Strong Emphasis", {"CharWeight": SEMIBOLD})):
                if chars.hasByName(style_name):
                    _set(chars.getByName(style_name), **values)
        elif entry.kind == "calc":
            cells = families.getByName("CellStyles")
            if cells.hasByName("Default"):
                _set(cells.getByName("Default"), CharFontName=body, CharHeight=10.0, CharColor=spec["ink"])
            for style_name, values in (("Heading", {"CharFontName": heading, "CharHeight": 16.0, "CharWeight": BOLD}),
                                       ("Heading 1", {"CharFontName": heading, "CharHeight": 16.0,
                                                      "CharWeight": BOLD, "CharColor": spec["ink"]}),
                                       ("Heading 2", {"CharFontName": heading, "CharHeight": 12.0,
                                                      "CharWeight": SEMIBOLD, "CharColor": spec["accent"]}),
                                       ("Accent", {"CharWeight": SEMIBOLD}),
                                       ("Accent 1", {"CellBackColor": spec["ink"], "CharColor": 0xFFFFFF}),
                                       ("Accent 2", {"CellBackColor": spec["accent"], "CharColor": 0xFFFFFF}),
                                       ("Accent 3", {"CellBackColor": 0xEDEBFA, "CharColor": spec["ink"]}),
                                       ("Good", {"CellBackColor": 0xE3F4EA, "CharColor": 0x1E6B3A}),
                                       ("Neutral", {"CellBackColor": 0xFFF4D6, "CharColor": 0x7A5A00}),
                                       ("Bad", {"CellBackColor": 0xFDE7EA, "CharColor": 0x9C1C2B}),
                                       ("Note", {"CellBackColor": 0xFFFBE6, "CharColor": spec["muted"]})):
                if cells.hasByName(style_name):
                    _set(cells.getByName(style_name), **values)
        elif entry.kind in ("impress", "draw"):
            masters = model.getMasterPages()
            for i in range(masters.getCount()):
                master = masters.getByIndex(i)
                try:
                    family = families.getByName(master.Name)
                except Exception:
                    continue
                for style_name in family.getElementNames():
                    style = family.getByName(style_name)
                    if style_name == "title":
                        _set(style, CharFontName=heading, CharWeight=SEMIBOLD, CharColor=spec["ink"])
                    elif style_name.startswith("outline") or style_name in ("subtitle", "notes"):
                        _set(style, CharFontName=body, CharColor=spec["ink"] if style_name != "subtitle"
                             else spec["muted"])
            graphics = families.getByName("graphics")
            if graphics.hasByName("standard"):
                _set(graphics.getByName("standard"), CharFontName=body)
    return {"text": f"Applied the {name} preset: body {body}, headings {heading}. Undo reverts it as one step."}
