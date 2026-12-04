"""Impress and Draw: slides, placeholders, notes, transitions; shapes on any draw page."""
import re


from .docs import editing, require
from .util import (ToolError, bool_arg, color, const, enum, hex_color, int_arg, length, mm, plain, props, struct, clip)

LAYOUTS = {"title": 0, "title_slide": 0, "title_content": 1, "content": 1, "title_chart": 2,
           "two_content": 3, "title_2content": 3, "title_table": 8, "title_content_2content": 12,
           "title_4content": 18, "title_only": 19, "section": 19, "blank": 20, "none": 20,
           "centered_text": 32, "title_6content": 34}
LAYOUT_NAMES = {0: "Title Slide", 1: "Title, Content", 2: "Title, Chart", 3: "Title, 2 Content",
                8: "Title, Table", 12: "Title, Content and 2 Content", 18: "Title, 4 Content", 19: "Title Only",
                20: "Blank", 32: "Centered Text", 34: "Title, 6 Content"}
PRESENTATION = "com.sun.star.presentation."
DRAWING = "com.sun.star.drawing."
CHART_CLSID = "12dcae26-281f-416f-a234-c3086127382e"
BASIC = {"rect": "RectangleShape", "rectangle": "RectangleShape", "rounded_rect": "RectangleShape",
         "square": "RectangleShape", "ellipse": "EllipseShape", "circle": "EllipseShape", "line": "LineShape",
         "arrow": "LineShape", "connector": "ConnectorShape", "text": "TextShape", "textbox": "TextShape",
         "image": "GraphicObjectShape", "picture": "GraphicObjectShape", "table": "TableShape"}
CUSTOM_ALIASES = {"triangle": "isosceles-triangle", "star": "star5", "callout": "round-rectangular-callout",
                  "pill": "round-rectangle", "chevron": "chevron", "pentagon": "pentagon-right",
                  "process": "flowchart-process", "decision": "flowchart-decision",
                  "arrow_right": "right-arrow", "arrow_left": "left-arrow", "speech": "round-rectangular-callout"}
TRANSITIONS = {
    "fade": ("FADE", "CROSSFADE"), "fade_black": ("FADE", "FADEOVERCOLOR"), "dissolve": ("DISSOLVE", "DEFAULT"),
    "push": ("PUSHWIPE", "FROMRIGHT"), "cover": ("SLIDEWIPE", "FROMRIGHT"), "uncover": ("SLIDEWIPE", "FROMRIGHT"),
    "wipe": ("BARWIPE", "LEFTTORIGHT"), "split": ("BARNDOORWIPE", "VERTICAL"), "zoom": ("ZOOM", "ROTATEIN"),
    "random": ("RANDOM", "DEFAULT"), "clock": ("CLOCKWIPE", "CLOCKWISETWELVE"),
    "circle": ("ELLIPSEWIPE", "CIRCLE"), "blinds": ("BLINDSWIPE", "VERTICAL"),
}
DIRECTIONS = {"left": "FROMLEFT", "right": "FROMRIGHT", "up": "FROMBOTTOM", "down": "FROMTOP"}
SIZES = {"16:9": (28000, 15750), "4:3": (28000, 21000), "16:10": (28000, 17500), "a4": (29700, 21000),
         "letter": (27940, 21590), "widescreen": (33867, 19050)}


# ---------------------------------------------------------------- pages and targets

def pages(entry):
    return entry.model.getDrawPages()


def current_index(entry):
    controller = entry.model.getCurrentController()
    try:
        current = controller.getCurrentPage()
        collection = pages(entry)
        for i in range(collection.getCount()):
            if collection.getByIndex(i) == current:
                return i
    except Exception:
        pass
    return 0


def page_at(entry, number=None):
    collection = pages(entry)
    if number is None:
        return current_index(entry), collection.getByIndex(current_index(entry))
    if not 1 <= number <= collection.getCount():
        raise ToolError(f"There are {collection.getCount()} slides; slide {number} does not exist.")
    return number - 1, collection.getByIndex(number - 1)


def shape_kind(shape):
    kind = shape.getShapeType()
    short = kind.rsplit(".", 1)[-1].replace("Shape", "").lower()
    if kind.startswith(PRESENTATION):
        return {"titletext": "title", "outliner": "body", "subtitle": "subtitle", "notes": "notes"}.get(short, short)
    if short == "custom":
        try:
            geometry = {p.Name: p.Value for p in shape.CustomShapeGeometry}
            return "custom:" + str(geometry.get("Type", "?"))
        except Exception:
            return "custom"
    return short


def find_placeholder(page, *kinds):
    for i in range(page.getCount()):
        shape = page.getByIndex(i)
        if shape.getShapeType().rsplit(".", 1)[-1] in kinds:
            return shape
    return None


def notes_shape(page):
    notes = page.getNotesPage()
    shape = find_placeholder(notes, "NotesShape")
    return shape


def shape_at(page, ref):
    if ref is None:
        raise ToolError("Name the shape (its name or 1-based index from shapes action=list).")
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        index = int(ref) - 1
        if not 0 <= index < page.getCount():
            raise ToolError(f"The page has {page.getCount()} shapes; shape {ref} does not exist.")
        return page.getByIndex(index)
    for i in range(page.getCount()):
        shape = page.getByIndex(i)
        if shape.Name == ref:
            return shape
    lowered = str(ref).lower()
    for i in range(page.getCount()):
        shape = page.getByIndex(i)
        if shape.Name.lower() == lowered or shape_kind(shape) == lowered:
            return shape
    raise ToolError(f"No shape named {ref!r} on this page.")


def resolve(entry, target):
    """(index, page, shape or None, part) for slide:3/title style targets."""
    if not target or target.lower() in ("sel", "selection"):
        controller = entry.model.getCurrentController()
        index, page = page_at(entry)
        try:
            chosen = controller.getSelection()
            if chosen is not None and hasattr(chosen, "getCount") and chosen.getCount():
                return index, page, chosen.getByIndex(0), "shape"
        except Exception:
            pass
        return index, page, None, "page"
    match = re.fullmatch(r"(?:slide|page|s):?(\d+)(?:/(.+))?", target.strip(), re.I)
    if not match:
        raise ToolError(f"Cannot read the slide target {target!r}. Use slide:3, slide:3/title, slide:3/shape:2.")
    index, page = page_at(entry, int(match.group(1)))
    part = (match.group(2) or "").strip()
    if not part:
        return index, page, None, "page"
    lower = part.lower()
    if lower == "title":
        return index, page, find_placeholder(page, "TitleTextShape"), "title"
    if lower == "subtitle":
        return index, page, find_placeholder(page, "SubtitleShape"), "subtitle"
    if lower in ("body", "content"):
        return index, page, find_placeholder(page, "OutlinerShape", "SubtitleShape"), "body"
    if lower == "notes":
        return index, page, notes_shape(page), "notes"
    if lower.startswith("shape:"):
        return index, page, shape_at(page, part[6:].strip()), "shape"
    raise ToolError(f"Unknown slide part {part!r}: use title, subtitle, body, notes or shape:N.")


# ---------------------------------------------------------------- reading

def text_of(shape):
    try:
        return shape.getString()
    except Exception:
        return ""


def body_lines(shape):
    lines = []
    try:
        paragraphs = shape.getText().createEnumeration()
        while paragraphs.hasMoreElements():
            para = paragraphs.nextElement()
            text = para.getString()
            try:
                level = int(para.NumberingLevel or 0)
            except Exception:
                level = 0
            lines.append("  " * level + "- " + text if text else "")
    except Exception:
        return text_of(shape).split("\n")
    return lines


def geometry(shape):
    try:
        p = shape.getPosition()
        s = shape.getSize()
        return f"{mm(s.Width)}x{mm(s.Height)}mm @ {mm(p.X)},{mm(p.Y)}mm"
    except Exception:
        return ""


def slide_title(page):
    title = find_placeholder(page, "TitleTextShape")
    return text_of(title).replace("\n", " ") if title is not None else ""


def read(entry, args):
    require(entry, "impress", "draw")
    collection = pages(entry)
    limit = int_arg(args, "max_chars", 24000, 200, 400000)
    target = args.get("target")
    numbers = range(1, collection.getCount() + 1)
    if target and target.lower() not in ("all",):
        index, page, shape, part = resolve(entry, target)
        if shape is not None and part != "page":
            if part == "body":
                return {"text": "\n".join(body_lines(shape))}
            return {"text": f"[slide:{index + 1}/{part}] {text_of(shape)}"}
        numbers = [index + 1]
    word = "Slide" if entry.kind == "impress" else "Page"
    out = []
    for number in numbers:
        page = collection.getByIndex(number - 1)
        layout = ""
        try:
            layout = " · " + LAYOUT_NAMES.get(page.Layout, f"layout {page.Layout}")
        except Exception:
            pass
        hidden = ""
        try:
            hidden = " · hidden" if not page.Visible else ""
        except Exception:
            pass
        out.append(f"## {word} {number}{layout}{hidden}")
        for i in range(page.getCount()):
            shape = page.getByIndex(i)
            kind = shape_kind(shape)
            ref = f"slide:{number}/shape:{i + 1}"
            name = shape.Name
            if kind == "body":
                lines = [line for line in body_lines(shape)]
                text = "\n    ".join(lines)
                out.append(f"[{ref} body{' ' + name if name else ''}]\n    {text}")
            elif kind in ("title", "subtitle"):
                out.append(f"[{ref} {kind}] {text_of(shape)}")
            else:
                text = text_of(shape).replace("\n", " / ")
                out.append(f"[{ref} {kind}{' ' + repr(name) if name else ''} {geometry(shape)}]" +
                           (f" {text}" if text else ""))
        if entry.kind == "impress":
            notes = notes_shape(page)
            if notes is not None and text_of(notes).strip():
                out.append(f"[slide:{number}/notes] {text_of(notes)}")
    return {"text": clip("\n".join(out), limit)}


def outline(entry):
    require(entry, "impress", "draw")
    model = entry.model
    collection = pages(entry)
    first = collection.getByIndex(0)
    lines = [f"{entry.id} {entry.kind} · {model.getTitle()} · {collection.getCount()} "
             f"{'slides' if entry.kind == 'impress' else 'pages'} · size {mm(first.Width)}x{mm(first.Height)}mm"
             f" · current slide {current_index(entry) + 1}"]
    for i in range(collection.getCount()):
        page = collection.getByIndex(i)
        title = slide_title(page)
        layout = LAYOUT_NAMES.get(getattr(page, "Layout", -1), "") if entry.kind == "impress" else ""
        notes = notes_shape(page) if entry.kind == "impress" else None
        has_notes = notes is not None and text_of(notes).strip()
        lines.append(f"- slide:{i + 1} {title[:70]!r} · {layout} · {page.getCount()} shapes"
                     + (" · notes" if has_notes else ""))
    masters = model.getMasterPages()
    lines.append("Master slides: " + ", ".join(masters.getByIndex(i).Name for i in range(masters.getCount())))
    return {"text": "\n".join(lines)}


def find(entry, args):
    require(entry, "impress", "draw")
    query = args["query"]
    flags = 0 if bool_arg(args, "case_sensitive") else re.I
    pattern = re.compile(query if bool_arg(args, "regex") else re.escape(query), flags)
    hits = []
    collection = pages(entry)
    for i in range(collection.getCount()):
        page = collection.getByIndex(i)
        for k in range(page.getCount()):
            text = text_of(page.getByIndex(k))
            if pattern.search(text):
                hits.append(f"- slide:{i + 1}/shape:{k + 1} ({shape_kind(page.getByIndex(k))}): {text[:90]!r}")
        notes = notes_shape(page) if entry.kind == "impress" else None
        if notes is not None and pattern.search(text_of(notes)):
            hits.append(f"- slide:{i + 1}/notes: {text_of(notes)[:90]!r}")
    return {"text": f"{len(hits)} match(es)\n" + "\n".join(hits[:int_arg(args, 'max', 50, 1, 500)]),
            "count": len(hits)}


# ---------------------------------------------------------------- slide editing

def parse_bullets(body):
    if isinstance(body, list):
        items = []
        for item in body:
            if isinstance(item, (list, tuple)):
                items.extend((1, str(x)) for x in item)
            else:
                items.append(_bullet_line(str(item)))
        return items
    return [_bullet_line(line) for line in str(body).split("\n") if line.strip()]


def _bullet_line(line):
    stripped = line.lstrip(" ")
    level = (len(line) - len(stripped)) // 2
    text = re.sub(r"^([-*•]|\d+[.)])\s+", "", stripped)
    return level, text


def set_body(shape, body):
    items = parse_bullets(body)
    shape.setString("\n".join(text for _, text in items))
    paragraphs = shape.getText().createEnumeration()
    i = 0
    while paragraphs.hasMoreElements() and i < len(items):
        para = paragraphs.nextElement()
        try:
            para.NumberingLevel = items[i][0]
        except Exception:
            pass
        i += 1


def fill_slide(entry, page, args):
    done = []
    if args.get("title") is not None:
        title = find_placeholder(page, "TitleTextShape")
        if title is None:
            raise ToolError("This slide's layout has no title placeholder. Set layout first or add a text shape.")
        title.setString(args["title"])
        done.append("title")
    if args.get("subtitle") is not None:
        subtitle = find_placeholder(page, "SubtitleShape")
        if subtitle is None:
            raise ToolError("This slide has no subtitle placeholder (use layout title).")
        subtitle.setString(args["subtitle"])
        done.append("subtitle")
    if args.get("body") is not None:
        body = find_placeholder(page, "OutlinerShape")
        if body is None:
            body = find_placeholder(page, "SubtitleShape")
        if body is None:
            raise ToolError("This slide's layout has no content placeholder. Use layout title_content.")
        set_body(body, args["body"])
        done.append("body")
    if args.get("notes") is not None:
        notes = notes_shape(page)
        if notes is None:
            raise ToolError("This document has no notes pages.")
        notes.setString(args["notes"])
        done.append("notes")
    if args.get("name"):
        page.Name = args["name"]
        done.append("name")
    return done


def background(entry, page, spec):
    model = entry.model
    item = model.createInstance("com.sun.star.drawing.Background")
    apply_fill(item, spec)
    page.Background = item


def transition(page, spec):
    kind = (spec.get("type") or "fade").lower()
    if kind == "none":
        page.TransitionType = 0
        page.TransitionSubtype = 0
        return
    if kind not in TRANSITIONS:
        raise ToolError(f"Transition types: {', '.join(sorted(TRANSITIONS))}, none.")
    ttype, subtype = TRANSITIONS[kind]
    if spec.get("direction") and subtype.startswith("FROM"):
        subtype = DIRECTIONS.get(spec["direction"], subtype)
    page.TransitionType = const("com.sun.star.animations.TransitionType." + ttype)
    page.TransitionSubtype = const("com.sun.star.animations.TransitionSubType." + subtype)
    page.TransitionDirection = kind != "uncover"
    page.TransitionDuration = float(spec.get("duration", 0.6))


def dispatch(entry, command, arguments=()):
    ctx = entry.ctx
    helper = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", ctx)
    frame = entry.model.getCurrentController().getFrame()
    return helper.executeDispatch(frame, command, "", 0, tuple(arguments))


def slides_tool(entry, args):
    require(entry, "impress", "draw")
    model = entry.model
    action = args["action"]
    collection = pages(entry)
    if action == "layouts":
        return {"text": "Layouts: " + ", ".join(f"{k} ({LAYOUT_NAMES.get(v, v)})" for k, v in LAYOUTS.items())}
    controller = model.getCurrentController()
    with editing(entry, f"Slide {action}", lock=action not in ("move", "go")):
        if action == "add":
            after = args.get("slide")
            index = (after if after is not None else collection.getCount())
            if not 0 <= index <= collection.getCount():
                raise ToolError(f"slide must be between 0 and {collection.getCount()} (the new slide goes after it).")
            page = collection.insertNewByIndex(max(0, index - 1)) if index else collection.insertNewByIndex(0)
            if index == 0:
                # insertNewByIndex inserts after the given index; move the new page to the front.
                pass
            new_index = _index_of(collection, page)
            if entry.kind == "impress":
                page.Layout = LAYOUTS.get(args.get("layout") or "title_content", 1)
            done = fill_slide(entry, page, args)
            return {"text": f"Added slide {new_index + 1}" + (f" ({', '.join(done)})" if done else "") +
                            f". There are now {collection.getCount()} slides."}
        index, page = page_at(entry, args.get("slide"))
        if action == "duplicate":
            copy = model.duplicate(page)
            return {"text": f"Duplicated slide {index + 1} as slide {_index_of(collection, copy) + 1}."}
        if action == "delete":
            if collection.getCount() == 1:
                raise ToolError("A presentation needs at least one slide.")
            collection.remove(page)
            return {"text": f"Deleted slide {index + 1}; {collection.getCount()} remain."}
        if action == "move":
            to = int_arg(args, "to", None, 1, collection.getCount())
            if to is None:
                raise ToolError("move needs to (the new 1-based position).")
            controller.setCurrentPage(page)
            steps = to - 1 - index
            command = ".uno:MovePageDown" if steps > 0 else ".uno:MovePageUp"
            for _ in range(abs(steps)):
                dispatch(entry, command)
            return {"text": f"Moved slide {index + 1} to {_index_of(collection, page) + 1}."}
        if action == "go":
            controller.setCurrentPage(page)
            return {"text": f"Showing slide {index + 1} to the user."}
        if action in ("set", "layout"):
            if args.get("layout"):
                if args["layout"] not in LAYOUTS:
                    raise ToolError(f"Unknown layout. Use: {', '.join(LAYOUTS)}")
                page.Layout = LAYOUTS[args["layout"]]
            done = fill_slide(entry, page, args)
            return {"text": f"Slide {index + 1}: " + ", ".join((["layout"] if args.get("layout") else []) + done)}
        if action == "background":
            background(entry, page, args.get("background") or "#FFFFFF")
            return {"text": f"Background set on slide {index + 1}."}
        if action == "transition":
            spec = args.get("transition") or {}
            targets = [collection.getByIndex(i) for i in range(collection.getCount())] if spec.get("all") else [page]
            for item in targets:
                transition(item, spec)
            return {"text": f"Transition {spec.get('type', 'fade')} on {len(targets)} slide(s)."}
        if action == "size":
            size = (args.get("size") or "16:9").lower()
            if size in SIZES:
                width, height = SIZES[size]
            else:
                match = re.fullmatch(r"\s*([\d.]+\s*[a-z]*)\s*[x×]\s*([\d.]+\s*[a-z]*)\s*", size)
                if not match:
                    raise ToolError("size: 16:9, 4:3, 16:10, A4, Letter or WxH such as 254x143mm.")
                width, height = length(match.group(1)), length(match.group(2))
            for i in range(collection.getCount()):
                item = collection.getByIndex(i)
                item.Width, item.Height = width, height
            return {"text": f"Slide size {mm(width)}x{mm(height)}mm."}
        if action in ("hide", "show"):
            page.Visible = action == "show"
            return {"text": f"Slide {index + 1} {'shown' if action == 'show' else 'hidden'} in the slideshow."}
    raise ToolError(f"Unknown slides action {action!r}.")


def _index_of(collection, page):
    for i in range(collection.getCount()):
        if collection.getByIndex(i) == page:
            return i
    return -1


# ---------------------------------------------------------------- shapes

def apply_fill(obj, spec, transparency=None):
    def style(name):
        return enum("com.sun.star.drawing.FillStyle", name)

    if spec is None:
        pass
    elif isinstance(spec, str):
        value = color(spec)
        if value < 0:
            obj.FillStyle = style("NONE")
        else:
            obj.FillStyle = style("SOLID")
            obj.FillColor = value
    elif isinstance(spec, dict):
        if "from" in spec or "to" in spec:
            gradient = struct("com.sun.star.awt.Gradient",
                              Style=enum("com.sun.star.awt.GradientStyle",
                                         {"linear": "LINEAR", "radial": "RADIAL", "axial": "AXIAL",
                                          "square": "SQUARE"}.get(spec.get("style", "linear"), "LINEAR")),
                              StartColor=color(spec.get("from", "#FFFFFF")), EndColor=color(spec.get("to", "#000000")),
                              Angle=int(float(spec.get("angle", 90)) * 10) % 3600, Border=0, XOffset=50,
                              YOffset=50, StartIntensity=100, EndIntensity=100, StepCount=0)
            obj.FillStyle = style("GRADIENT")
            obj.FillGradient = gradient
        elif "color" in spec:
            apply_fill(obj, spec["color"])
        if spec.get("transparency") is not None:
            transparency = spec["transparency"]
    if transparency is not None:
        obj.FillTransparence = int(transparency)


def apply_line(obj, spec):
    if spec is None:
        return
    def line(name):
        return enum("com.sun.star.drawing.LineStyle", name)

    if isinstance(spec, str):
        spec = {"color": spec}
    value = color(spec.get("color", "#000000")) if spec.get("color") is not None else None
    if value is not None and value < 0 or spec.get("style") == "none":
        obj.LineStyle = line("NONE")
        return
    obj.LineStyle = line("DASH" if spec.get("style") in ("dash", "dot") else "SOLID")
    if spec.get("style") in ("dash", "dot"):
        try:
            obj.LineDashName = "Fine Dashed" if spec["style"] == "dash" else "Fine Dotted"
        except Exception:
            pass
    if value is not None:
        obj.LineColor = value
    if spec.get("width") is not None:
        obj.LineWidth = length(spec["width"], "pt" if isinstance(spec["width"], (int, float)) else "mm")


def apply_text(shape, args):
    if args.get("text") is not None:
        shape.setString(str(args["text"]))
    font = args.get("font")
    if font:
        from .writer import font_props
        for name, value in font_props(font).items():
            if name == "CharBackTransparent":
                continue
            try:
                shape.setPropertyValue(name, value)
            except Exception:
                pass
    if args.get("text_align"):
        shape.ParaAdjust = enum("com.sun.star.style.ParagraphAdjust",
                                {"left": "LEFT", "center": "CENTER", "right": "RIGHT",
                                 "justify": "BLOCK"}[args["text_align"]])
    if args.get("text_valign"):
        shape.TextVerticalAdjust = enum("com.sun.star.drawing.TextVerticalAdjust",
                                        {"top": "TOP", "middle": "CENTER", "bottom": "BOTTOM"}[args["text_valign"]])


def apply_geometry(shape, args):
    if any(args.get(k) is not None for k in ("width", "height")):
        size = shape.getSize()
        shape.setSize(struct("com.sun.star.awt.Size",
                             Width=length(args["width"]) if args.get("width") is not None else size.Width,
                             Height=length(args["height"]) if args.get("height") is not None else size.Height))
    if any(args.get(k) is not None for k in ("x", "y")):
        position = shape.getPosition()
        shape.setPosition(struct("com.sun.star.awt.Point",
                                 X=length(args["x"]) if args.get("x") is not None else position.X,
                                 Y=length(args["y"]) if args.get("y") is not None else position.Y))
    if args.get("rotation") is not None:
        shape.RotateAngle = int(float(args["rotation"]) * 100) % 36000


def apply_effects(shape, args):
    if args.get("fill") is not None or args.get("transparency") is not None:
        apply_fill(shape, args.get("fill"), args.get("transparency"))
    if args.get("line") is not None:
        apply_line(shape, args["line"])
    if args.get("corner_radius") is not None:
        try:
            shape.CornerRadius = length(args["corner_radius"])
        except Exception:
            pass
    shadow = args.get("shadow")
    if shadow is not None:
        if shadow is False:
            shape.Shadow = False
        else:
            spec = shadow if isinstance(shadow, dict) else {}
            shape.Shadow = True
            shape.ShadowColor = color(spec.get("color", "#000000"))
            shape.ShadowTransparence = int(spec.get("transparency", 70))
            shape.ShadowXDistance = length(spec.get("dx", 0.8))
            shape.ShadowYDistance = length(spec.get("dy", 1.6))
            try:
                shape.ShadowBlur = length(spec.get("blur", 3))
            except Exception:
                pass
    glow = args.get("glow")
    if glow:
        shape.GlowEffectRadius = length(glow.get("radius", 3))
        shape.GlowEffectColor = color(glow.get("color", "accent1"))
        shape.GlowEffectTransparency = int(glow.get("transparency", 50))
    if args.get("soft_edge") is not None:
        shape.SoftEdgeRadius = length(args["soft_edge"])


def draw_page(entry, args):
    """The draw page for shapes: an Impress/Draw slide, a Calc sheet or Writer's page layer."""
    model = entry.model
    if entry.kind in ("impress", "draw"):
        return page_at(entry, args.get("slide"))[1]
    if entry.kind == "calc":
        from .calc import active_sheet, sheet_named
        sheet = sheet_named(model, args["sheet"]) if args.get("sheet") else active_sheet(model)
        return sheet.getDrawPage()
    if entry.kind == "writer":
        return model.getDrawPage()
    raise ToolError("Shapes need a Writer, Calc, Impress or Draw document.")


def create_shape(entry, page, args):
    model = entry.model
    kind = (args.get("type") or "rect").lower()
    custom = None
    if kind.startswith("custom:"):
        custom = kind[7:]
        service = "CustomShape"
    elif kind in BASIC:
        service = BASIC[kind]
    else:
        custom = CUSTOM_ALIASES.get(kind, kind)
        service = "CustomShape"
    if service == "TableShape":
        shape = model.createInstance("com.sun.star.drawing.TableShape")
    else:
        shape = model.createInstance(DRAWING + service)
    width = length(args.get("width")) if args.get("width") is not None else (6000 if kind != "line" else 8000)
    height = length(args.get("height")) if args.get("height") is not None else (3000 if kind != "line" else 0)
    page.add(shape)
    if entry.kind == "writer":
        shape.AnchorType = enum("com.sun.star.text.TextContentAnchorType", "AT_PAGE")
    shape.setSize(struct("com.sun.star.awt.Size", Width=width, Height=height))
    shape.setPosition(struct("com.sun.star.awt.Point", X=length(args.get("x", 20)), Y=length(args.get("y", 20))))
    if custom:
        shape.CustomShapeGeometry = props(Type=custom)
    if kind == "rounded_rect" and args.get("corner_radius") is None:
        shape.CornerRadius = min(width, height) // 5
    if kind == "arrow":
        shape.LineEndName = "Arrow"
        shape.LineEndWidth = 350
    if kind in ("text", "textbox"):
        shape.TextAutoGrowHeight = True
        shape.TextAutoGrowWidth = False
        shape.TextWordWrap = True
        shape.FillStyle = enum("com.sun.star.drawing.FillStyle", "NONE")
        shape.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
    elif service in ("RectangleShape", "EllipseShape", "CustomShape") and args.get("fill") is None:
        shape.FillColor = 0x6E5BD6
        shape.LineStyle = enum("com.sun.star.drawing.LineStyle", "NONE")
        shape.CharColor = 0xFFFFFF
    if service == "GraphicObjectShape":
        from .writer import graphic_size, load_graphic
        if not args.get("path"):
            raise ToolError("image needs path.")
        graphic = load_graphic(entry.ctx, args["path"])
        shape.Graphic = graphic
        w, h = graphic_size(graphic, length(args.get("width")), length(args.get("height")))
        shape.setSize(struct("com.sun.star.awt.Size", Width=w, Height=h))
    if service == "TableShape":
        fill_table(shape, args.get("data") or [["", ""], ["", ""]])
    if service == "ConnectorShape":
        if args.get("from") is None or args.get("to") is None:
            raise ToolError("connector needs from and to (shape names or indexes).")
        shape.StartShape = shape_at(page, args["from"])
        shape.EndShape = shape_at(page, args["to"])
        shape.EdgeKind = enum("com.sun.star.drawing.ConnectorType", "STANDARD")
        shape.LineEndName = "Arrow"
    if args.get("name"):
        shape.Name = args["name"]
    return shape


def fill_table(shape, data):
    table = shape.Model
    rows = len(data)
    cols = max(len(r) for r in data)
    have_rows = table.getRows().getCount()
    have_cols = table.getColumns().getCount()
    if have_rows < rows:
        table.getRows().insertByIndex(have_rows, rows - have_rows)
    if have_cols < cols:
        table.getColumns().insertByIndex(have_cols, cols - have_cols)
    for r, row in enumerate(data):
        for c in range(cols):
            value = row[c] if c < len(row) else ""
            table.getCellByPosition(c, r).setString("" if value is None else str(value))


def describe(shape, index):
    text = text_of(shape).replace("\n", " / ")[:60]
    return (f"{index}. {shape_kind(shape)} {shape.Name!r} {geometry(shape)}" +
            (f" fill {hex_color(shape.FillColor)}" if _has(shape, "FillColor") else "") + (f" · {text!r}" if text else ""))


def _has(shape, prop):
    try:
        return shape.getPropertySetInfo().hasPropertyByName(prop)
    except Exception:
        return False


def bounds(shape):
    p = shape.getPosition()
    s = shape.getSize()
    return p.X, p.Y, s.Width, s.Height


def shapes_tool(entry, args):
    action = args["action"]
    page = draw_page(entry, args)
    if action == "list":
        lines = [describe(page.getByIndex(i), i + 1) for i in range(page.getCount())]
        return {"text": f"{page.getCount()} shape(s)\n" + "\n".join(lines[:200])}
    with editing(entry, f"Shape {action}"):
        if action == "add":
            shape = create_shape(entry, page, args)
            apply_geometry(shape, {k: args.get(k) for k in ("rotation",)})
            apply_effects(shape, args)
            apply_text(shape, args)
            index = page.getCount()
            return {"text": f"Added {describe(shape, index)}. Refer to it as shape {shape.Name or index}."}
        if action == "update":
            shape = shape_at(page, args.get("shape"))
            apply_geometry(shape, args)
            apply_effects(shape, args)
            apply_text(shape, args)
            if args.get("data") is not None and shape.getShapeType().endswith("TableShape"):
                fill_table(shape, args["data"])
            if args.get("name"):
                shape.Name = args["name"]
            return {"text": "Updated " + describe(shape, _shape_index(page, shape))}
        if action == "delete":
            targets = [shape_at(page, ref) for ref in (args.get("shapes") or [args.get("shape")])]
            for shape in targets:
                page.remove(shape)
            return {"text": f"Deleted {len(targets)} shape(s)."}
        if action in ("group", "ungroup"):
            if action == "ungroup":
                group = shape_at(page, args.get("shape"))
                page.ungroup(group)
                return {"text": "Ungrouped."}
            collection = entry.ctx.ServiceManager.createInstanceWithContext("com.sun.star.drawing.ShapeCollection",
                                                                            entry.ctx)
            for ref in args.get("shapes") or []:
                collection.add(shape_at(page, ref))
            group = page.group(collection)
            if args.get("name"):
                group.Name = args["name"]
            return {"text": f"Grouped {collection.getCount()} shapes as {group.Name!r}."}
        if action == "order":
            shape = shape_at(page, args.get("shape"))
            order = args.get("order") or "front"
            count = page.getCount()
            current = shape.ZOrder
            shape.ZOrder = {"front": count - 1, "back": 0, "forward": min(count - 1, current + 1),
                            "backward": max(0, current - 1)}[order]
            return {"text": f"Moved {shape.Name or 'the shape'} {order}."}
        if action in ("align", "distribute"):
            targets = [shape_at(page, ref) for ref in (args.get("shapes") or [])]
            if not targets:
                raise ToolError(f"{action} needs shapes (names or indexes).")
            if action == "align":
                how = args.get("align") or "center"
                if args.get("relative_to") == "page" or len(targets) == 1:
                    box = (0, 0, page.Width, page.Height) if _has(page, "Width") else bounds(targets[0])
                else:
                    xs = [bounds(s) for s in targets]
                    left = min(b[0] for b in xs)
                    top = min(b[1] for b in xs)
                    box = (left, top, max(b[0] + b[2] for b in xs) - left, max(b[1] + b[3] for b in xs) - top)
                for shape in targets:
                    x, y, w, h = bounds(shape)
                    nx = {"left": box[0], "center": box[0] + (box[2] - w) // 2, "right": box[0] + box[2] - w}.get(how, x)
                    ny = {"top": box[1], "middle": box[1] + (box[3] - h) // 2, "bottom": box[1] + box[3] - h}.get(how, y)
                    shape.setPosition(struct("com.sun.star.awt.Point", X=nx, Y=ny))
                return {"text": f"Aligned {len(targets)} shape(s) {how}."}
            horizontal = (args.get("direction") or "horizontal") == "horizontal"
            ordered = sorted(targets, key=lambda s: bounds(s)[0 if horizontal else 1])
            if len(ordered) < 3:
                raise ToolError("distribute needs at least three shapes.")
            first, last = bounds(ordered[0]), bounds(ordered[-1])
            span = (last[0] + last[2] - first[0]) if horizontal else (last[1] + last[3] - first[1])
            total = sum(bounds(s)[2 if horizontal else 3] for s in ordered)
            gap = (span - total) / (len(ordered) - 1)
            cursor = first[0] if horizontal else first[1]
            for shape in ordered:
                x, y, w, h = bounds(shape)
                if horizontal:
                    shape.setPosition(struct("com.sun.star.awt.Point", X=int(cursor), Y=y))
                    cursor += w + gap
                else:
                    shape.setPosition(struct("com.sun.star.awt.Point", X=x, Y=int(cursor)))
                    cursor += h + gap
            return {"text": f"Distributed {len(ordered)} shapes {'horizontally' if horizontal else 'vertically'}."}
    raise ToolError(f"Unknown shapes action {action!r}.")


def _shape_index(page, shape):
    for i in range(page.getCount()):
        if page.getByIndex(i) == shape:
            return i + 1
    return 0


def inspect(entry, target, names=None):
    index, page, shape, part = resolve(entry, target)
    obj = shape if shape is not None else page
    default = ("Name", "FillStyle", "FillColor", "FillTransparence", "LineStyle", "LineColor", "LineWidth",
               "CharFontName", "CharHeight", "CharColor", "RotateAngle", "Shadow", "CornerRadius",
               "TextVerticalAdjust") if shape is not None else ("Layout", "Width", "Height", "Visible",
                                                                "TransitionType", "TransitionDuration")
    info = {"target": target, "kind": shape_kind(shape) if shape is not None else "page"}
    if shape is not None:
        info["geometry"] = geometry(shape)
        info["text"] = text_of(shape)[:400]
    for prop in names or default:
        try:
            value = obj.getPropertyValue(prop)
            if prop.endswith("Color"):
                value = hex_color(value)
            info[prop] = plain(value)
        except Exception:
            pass
    return {"data": info}
