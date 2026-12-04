"""Writer: targets, Markdown-with-ids reading, edits, formatting, tables, objects and pages."""
import os
from pathlib import Path
import re
import tempfile


from .docs import editing, require
from .util import (ToolError, bool_arg, clip, color, const, enum, hex_color, int_arg, length, mm, plain, props,
                   script_url, struct, uno_message)

PARAGRAPH = "com.sun.star.text.Paragraph"
TABLE = "com.sun.star.text.TextTable"
PARA_BREAK = 0  # com.sun.star.text.ControlCharacter.PARAGRAPH_BREAK
BULLETS = set("•◦▪▫‣–—-·∙○●■□➢✓✗*")
BOLD = 150.0
FONT_PROPS = ("CharFontName", "CharHeight", "CharWeight", "CharPosture", "CharUnderline", "CharColor")
MONO_HINTS = ("mono", "code", "courier", "consol", "menlo")


# ---------------------------------------------------------------- body model

class Body:
    """Top-level body blocks: paragraphs (p ids) and tables, in document order."""

    def __init__(self, model):
        self.paras = []
        self.blocks = []  # ("p", index) or ("t", table)
        enum_ = model.Text.createEnumeration()
        while enum_.hasMoreElements():
            element = enum_.nextElement()
            if element.supportsService(PARAGRAPH):
                self.blocks.append(("p", len(self.paras)))
                self.paras.append(element)
            elif element.supportsService(TABLE):
                self.blocks.append(("t", element))


def body(entry):
    return entry.cached("body", lambda: Body(entry.model))


def para_index(entry, text_range):
    """Index of the body paragraph containing the start of text_range (binary search), or None."""
    model = entry.model
    try:
        if text_range.getText() != model.Text:
            return None
    except Exception:
        return None
    paras = body(entry).paras
    lo, hi = 0, len(paras) - 1
    text = model.Text
    found = None
    while lo <= hi:
        mid = (lo + hi) // 2
        try:
            order = text.compareRegionStarts(paras[mid], text_range)
        except Exception:
            return None
        if order >= 0:  # paragraph starts before or at the range
            found = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return found


class Target:
    """A resolved Writer target: a paragraph span, a text range, a point or a table."""

    def __init__(self, kind, text=None, first=None, last=None, rng=None, table=None, cells=None, label=""):
        self.kind = kind          # paras | range | point | table | cells
        self.text = text
        self.first = first
        self.last = last
        self.range = rng
        self.table = table
        self.cells = cells
        self.label = label


def span(model, paras, first, last):
    cursor = model.Text.createTextCursorByRange(paras[first].getStart())
    cursor.gotoRange(paras[last].getEnd(), True)
    return cursor


def heading_section(paras, index):
    level = paras[index].OutlineLevel
    end = index
    for later in range(index + 1, len(paras)):
        other = paras[later].OutlineLevel
        if other and other <= level:
            break
        end = later
    return end


def search(model, query, regex=False, case=False, words=False):
    descriptor = model.createSearchDescriptor()
    descriptor.SearchString = query
    descriptor.SearchRegularExpression = regex
    descriptor.SearchCaseSensitive = case
    descriptor.SearchWords = words
    return descriptor


def resolve(entry, target, default="all"):
    model = entry.model
    target = (target or default).strip()
    lower = target.lower()
    b = body(entry)
    paras = b.paras
    count = len(paras)
    if lower in ("all", "doc", "document"):
        return Target("paras", model.Text, 0, count - 1, span(model, paras, 0, count - 1), label="all")
    if lower == "start":
        return Target("point", model.Text, 0, 0, model.Text.getStart(), label="start")
    if lower == "end":
        return Target("point", model.Text, count - 1, count - 1, model.Text.getEnd(), label="end")
    match = re.fullmatch(r"p:?(\d+)(?:\s*-\s*(\d+)|(\+))?", lower)
    if match:
        first = int(match.group(1))
        last = count - 1 if match.group(3) else int(match.group(2) or first)
        if not (0 <= first <= last < count):
            raise ToolError(f"The document has paragraphs p:0 to p:{count - 1}; {target!r} is outside that.")
        return Target("paras", model.Text, first, last, span(model, paras, first, last), label=f"p:{first}" +
                      (f"-{last}" if last != first else ""))
    if lower.startswith("h:"):
        wanted = target[2:].strip().lower()
        candidates = [i for i, p in enumerate(paras) if p.OutlineLevel and p.getString().strip().lower() == wanted]
        if not candidates:
            candidates = [i for i, p in enumerate(paras)
                          if p.OutlineLevel and p.getString().strip().lower().startswith(wanted)]
        if not candidates:
            raise ToolError(f"No heading matches {target[2:]!r}. Use doc_outline to list headings.")
        first = candidates[0]
        last = heading_section(paras, first)
        return Target("paras", model.Text, first, last, span(model, paras, first, last), label=f"h:{target[2:]}")
    match = re.fullmatch(r"(find|re)(?:#(\d+))?:(.+)", target, re.S)
    if match:
        regex = match.group(1) == "re"
        nth = int(match.group(2) or 1)
        query = match.group(3)
        if regex and len(query) > 1 and query.startswith("/") and query.endswith("/"):
            query = query[1:-1]
        descriptor = search(model, query, regex=regex, case=not regex)
        # findFirst/findNext ranges, unlike findAll's, can anchor fields such as comments.
        rng = model.findFirst(descriptor)
        seen = 0 if rng is None else 1
        while rng is not None and seen < nth:
            rng = model.findNext(rng.getEnd(), descriptor)
            if rng is not None:
                seen += 1
        if rng is None:
            raise ToolError(f"{'Pattern' if regex else 'Text'} {query!r} occurs {seen} time(s); "
                            f"occurrence {nth} does not exist.")
        index = para_index(entry, rng)
        return Target("range", rng.getText(), index, index, rng, label=target[:40])
    if lower in ("sel", "selection", "cursor"):
        return selection(entry)
    if lower.startswith("bm:"):
        name = target[3:]
        if not model.Bookmarks.hasByName(name):
            raise ToolError(f"No bookmark named {name!r}.")
        anchor = model.Bookmarks.getByName(name).getAnchor()
        index = para_index(entry, anchor)
        return Target("range", anchor.getText(), index, index, anchor, label=target)
    match = re.fullmatch(r"table:([^!]+)(?:!(.+))?", target)
    if match:
        name = match.group(1).strip()
        tables = model.TextTables
        if not tables.hasByName(name):
            names = ", ".join(tables.getElementNames()[:12]) or "none"
            raise ToolError(f"No table named {name!r} (tables: {names}).")
        table = tables.getByName(name)
        if match.group(2):
            ref = match.group(2).strip().upper()
            if ":" not in ref:
                ref = f"{ref}:{ref}"
            try:
                cells = table.getCellRangeByName(ref)
            except Exception as error:
                raise ToolError(f"Bad cell range {match.group(2)!r} for {name}.") from error
            return Target("cells", None, table=table, cells=cells, label=target)
        return Target("table", None, table=table, label=target)
    raise ToolError(f"Cannot read the Writer target {target!r}. See office_help('targets').")


def selection(entry):
    model = entry.model
    controller = model.getCurrentController()
    if controller is None:
        raise ToolError("The document has no view, so there is no selection.")
    chosen = controller.getSelection()
    try:
        if chosen.supportsService("com.sun.star.text.TextRanges"):
            rng = chosen.getByIndex(0)
            index = para_index(entry, rng)
            kind = "point" if rng.getString() == "" else "range"
            return Target(kind, rng.getText(), index, index, rng, label="sel")
        if chosen.supportsService("com.sun.star.text.TextTableCursor"):
            name = chosen.getRangeName()
            view = controller.getViewCursor()
            table = view.TextTable
            return Target("cells", None, table=table, cells=table.getCellRangeByName(name), label="sel")
    except Exception:
        pass
    view = controller.getViewCursor()
    index = para_index(entry, view)
    return Target("point", view.getText(), index, index, view.getStart(), label="sel")


# ---------------------------------------------------------------- reading

_style_cache = {}


def style_traits(model, name):
    """(bold, italic) of a paragraph style, so text that is bold only because of its style stays plain."""
    key = (id(model), name)
    if key not in _style_cache:
        try:
            style = model.StyleFamilies.getByName("ParagraphStyles").getByName(name)
            _style_cache[key] = (style.CharWeight >= BOLD, style.CharPosture.value != "NONE")
        except Exception:
            _style_cache[key] = (False, False)
    return _style_cache[key]


def run_markdown(portion_enum, traits=(False, False)):
    out = []
    redline = []
    while portion_enum.hasMoreElements():
        portion = portion_enum.nextElement()
        kind = portion.TextPortionType
        if kind == "Redline":
            try:
                change = portion.RedlineType
                if portion.IsStart:
                    out.append("{++" if change == "Insert" else "{--" if change == "Delete" else "")
                    redline.append(change)
                else:
                    out.append("++}" if change == "Insert" else "--}" if change == "Delete" else "")
                    if redline:
                        redline.pop()
            except Exception:
                pass
            continue
        if kind == "Text":
            text = portion.getString()
            if not text:
                continue
            core = text.replace("\t", "    ")
            stripped = core.strip()
            if stripped:
                try:
                    bold = portion.CharWeight >= BOLD and not traits[0]
                    italic = portion.CharPosture.value != "NONE" and not traits[1]
                    strike = portion.CharStrikeout not in (0, None)
                    url = portion.HyperLinkURL
                    mono = any(h in (portion.CharFontName or "").lower() for h in MONO_HINTS)
                except Exception:
                    bold = italic = strike = mono = False
                    url = ""
                lead = core[:len(core) - len(core.lstrip())]
                trail = core[len(core.rstrip()):]
                body_ = stripped
                if mono:
                    body_ = f"`{body_}`"
                if bold:
                    body_ = f"**{body_}**"
                if italic:
                    body_ = f"*{body_}*"
                if strike:
                    body_ = f"~~{body_}~~"
                if url:
                    body_ = f"[{body_}]({url})"
                core = lead + body_ + trail
            out.append(core)
        elif kind in ("TextField", "Ruby"):
            out.append(portion.getString())
        elif kind == "Footnote":
            out.append(f"[^{portion.getString() or '*'}]")
        elif kind == "Frame":
            out.append("![frame]")
        elif kind == "Annotation":
            out.append("")
    return "".join(out)


def list_prefix(para):
    try:
        if not para.NumberingIsNumber:
            return ""
        label = (para.ListLabelString or "").strip()
        level = max(0, int(para.NumberingLevel or 0))
    except Exception:
        return ""
    indent = "  " * level
    if not label or label[0] in BULLETS:
        return indent + "- "
    return indent + label + " "


def para_markdown(para, rich=True, model=None):
    level = para.OutlineLevel
    try:
        traits = style_traits(model, para.ParaStyleName) if model is not None else (False, False)
        text = run_markdown(para.createEnumeration(), traits) if rich else para.getString()
    except Exception:
        text = para.getString()
    if level and text.strip():
        return "#" * min(level, 6) + " " + text
    return list_prefix(para) + text


def table_markdown(table, limit_rows=60):
    rows = table.getRows().getCount()
    try:
        data = table.getDataArray()
    except Exception:
        data = None
    lines = []
    if data:
        for r, row in enumerate(data[:limit_rows]):
            cells = [str(c).replace("\n", " / ").replace("|", "\\|") if not isinstance(c, float) else
                     (f"{c:g}") for c in row]
            lines.append("| " + " | ".join(cells) + " |")
            if r == 0:
                lines.append("|" + "---|" * len(row))
    else:  # irregular (merged) tables: walk the named cells
        names = table.getCellNames()
        lines.append(" · ".join(f"{n}: {table.getCellByName(n).getString()}" for n in names[:200]))
    if rows > limit_rows:
        lines.append(f"… {rows - limit_rows} more rows")
    return "\n".join(lines)


def read(entry, args):
    require(entry, "writer")
    fmt = args.get("format") or "markdown"
    if fmt not in ("markdown", "text"):
        raise ToolError("Writer reads as markdown or text.")
    rich = fmt == "markdown"
    styles = bool_arg(args, "styles")
    limit = int_arg(args, "max_chars", 24000, 200, 400000)
    b = body(entry)
    target = args.get("target")
    if target and target.lower() not in ("all", "doc", "document"):
        t = resolve(entry, target)
        if t.kind in ("table", "cells"):
            table = t.table
            if t.kind == "cells":
                data = t.cells.getDataArray()
                text = "\n".join("\t".join(str(c) for c in row) for row in data)
                return {"text": f"{t.label}\n{text}"}
            return {"text": f"[table:{table.getName()}]\n" + table_markdown(table, 400)}
        if t.first is None:
            return {"text": f"[{t.label}] (outside the main text) {t.range.getString()}"}
        first, last = t.first, t.last
        if t.kind == "range" and t.range.getString():
            chosen = t.range.getString()
            note = f"Selected/matched text in p:{first}: {chosen!r}\n"
        else:
            note = ""
    else:
        first, last = 0, len(b.paras) - 1
        note = ""
    lines = []
    total = 0
    for kind, item in b.blocks:
        if kind == "p":
            if item < first or item > last:
                continue
            para = b.paras[item]
            label = f"p{item}"
            if styles:
                label += " " + para.ParaStyleName
            line = f"[{label}] " + para_markdown(para, rich, entry.model)
        else:
            # include a table when it sits between paragraphs in range
            prev = _prev_para(b, item)
            if prev is None or prev < first or prev >= last:
                continue
            line = f"[table:{item.getName()} {item.getRows().getCount()}x{item.getColumns().getCount()}]\n" + \
                table_markdown(item)
        lines.append(line)
        total += len(line) + 1
        if total > limit * 1.2:
            break
    header = f"{entry.id} · {entry.model.getTitle()} · paragraphs p:{first}-p:{last} of {len(b.paras)}\n"
    return {"text": clip(header + note + "\n".join(lines), limit)}


def _prev_para(b, table):
    previous = None
    for kind, item in b.blocks:
        if kind == "t" and item == table:
            return previous
        if kind == "p":
            previous = item
    return previous


def outline(entry):
    require(entry, "writer")
    model = entry.model
    b = body(entry)
    lines = []
    stats = []
    for name in ("PageCount", "WordCount", "CharacterCount"):
        try:
            source = model.getCurrentController() if name == "PageCount" else model
            stats.append(f"{name.replace('Count', '').lower()}s {source.getPropertyValue(name)}")
        except Exception:
            pass
    lines.append(f"{entry.id} writer · {model.getTitle()} · {len(b.paras)} paragraphs · " + " · ".join(stats))
    heads = [(i, p) for i, p in enumerate(b.paras) if p.OutlineLevel and p.getString().strip()]
    if heads:
        lines.append("Headings:")
        for i, p in heads[:200]:
            lines.append(f"{'  ' * (p.OutlineLevel - 1)}- [p{i}] {p.getString()[:90]}")
    else:
        lines.append("No headings. First lines:")
        for i, p in enumerate(b.paras[:8]):
            if p.getString().strip():
                lines.append(f"- [p{i}] {p.getString()[:90]}")
    tables = model.TextTables
    if tables.getCount():
        items = []
        for name in tables.getElementNames()[:40]:
            t = tables.getByName(name)
            items.append(f"{name} {t.getRows().getCount()}x{t.getColumns().getCount()}")
        lines.append("Tables: " + ", ".join(items))
    graphics = model.GraphicObjects
    if graphics.getCount():
        items = []
        for name in graphics.getElementNames()[:30]:
            g = graphics.getByName(name)
            where = para_index(entry, g.getAnchor())
            items.append(f"{name} {mm(g.Width)}x{mm(g.Height)}mm" + (f" @p{where}" if where is not None else ""))
        lines.append("Images: " + ", ".join(items))
    for label, access in (("Sections", "TextSections"), ("Frames", "TextFrames"), ("Bookmarks", "Bookmarks")):
        try:
            names = getattr(model, access).getElementNames()
        except Exception:
            names = ()
        if names:
            lines.append(f"{label}: " + ", ".join(names[:30]))
    comments = 0
    fields = model.TextFields.createEnumeration()
    while fields.hasMoreElements():
        if fields.nextElement().supportsService("com.sun.star.text.textfield.Annotation"):
            comments += 1
    redlines = 0
    try:
        enum_ = model.Redlines.createEnumeration()
        while enum_.hasMoreElements():
            enum_.nextElement()
            redlines += 1
    except Exception:
        pass
    styles = {}
    for p in b.paras:
        styles[p.ParaStyleName] = styles.get(p.ParaStyleName, 0) + 1
    common = sorted(styles.items(), key=lambda kv: -kv[1])[:8]
    lines.append("Paragraph styles in use: " + ", ".join(f"{k} ×{v}" for k, v in common))
    page_style = b.paras[0].PageStyleName if b.paras else "Standard"
    try:
        page = model.StyleFamilies.getByName("PageStyles").getByName(page_style)
        lines.append(f"Page: {page_style} {mm(page.Width)}x{mm(page.Height)}mm, margins "
                     f"{mm(page.TopMargin)}/{mm(page.RightMargin)}/{mm(page.BottomMargin)}/{mm(page.LeftMargin)}mm")
    except Exception:
        pass
    lines.append(f"Comments: {comments} · Tracked changes: {redlines} · Recording: "
                 f"{'on' if model.RecordChanges else 'off'}")
    return {"text": "\n".join(lines)}


def find(entry, args):
    require(entry, "writer")
    model = entry.model
    query = args["query"]
    found = model.findAll(search(model, query, bool_arg(args, "regex"), bool_arg(args, "case_sensitive"),
                                 bool_arg(args, "whole_words")))
    limit = int_arg(args, "max", 30, 1, 500)
    lines = [f"{found.getCount()} match(es) for {query!r}"]
    seen = {}
    for i in range(min(found.getCount(), limit)):
        rng = found.getByIndex(i)
        index = para_index(entry, rng)
        if index is None:
            where = "outside the main text"
            try:
                table = rng.TextTable
                if table is not None:
                    where = f"table:{table.getName()}!{rng.Cell.CellName}"
            except Exception:
                pass
            lines.append(f"- {where}: {rng.getString()[:80]!r}")
            continue
        seen[index] = seen.get(index, 0) + 1
        context = body(entry).paras[index].getString()
        hit = rng.getString()
        at = context.find(hit)
        snippet = context[max(0, at - 40): at + len(hit) + 40] if at >= 0 else context[:100]
        lines.append(f"- p:{index} (find#{_occurrence(entry, query, i)}:{query}) … {snippet} …")
    return {"text": "\n".join(lines), "count": found.getCount()}


def _occurrence(entry, query, index):
    return index + 1


# ---------------------------------------------------------------- editing

def _temp(suffix, content):
    base = Path(os.environ.get("XDG_RUNTIME_DIR", tempfile.gettempdir())) / "norvi-office"
    base.mkdir(mode=0o700, exist_ok=True)
    folder = base / "tmp"
    folder.mkdir(exist_ok=True, mode=0o700)
    handle, name = tempfile.mkstemp(suffix=suffix, dir=folder)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(content)
    return Path(name)


def insert_rich(cursor, content, fmt):
    if fmt == "html" and "<html" not in content.lower():
        content = f"<html><head><meta charset='utf-8'></head><body>{content}</body></html>"
    path = _temp(".md" if fmt == "markdown" else ".html", content)
    try:
        cursor.insertDocumentFromURL(path.as_uri(), props(FilterName="Markdown" if fmt == "markdown"
                                                          else "HTML (StarWriter)"))
    finally:
        path.unlink(missing_ok=True)


def guess_format(content, fmt):
    if fmt:
        return fmt
    if re.search(r"(^|\n)\s{0,3}(#{1,6}\s|[-*+]\s|\d+[.)]\s|>\s|```|\|.*\|)", content) or \
            re.search(r"\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\)", content):
        return "markdown"
    if re.search(r"<(p|h[1-6]|ul|ol|li|table|b|strong|em|br)\b", content, re.I):
        return "html"
    return "text"


def follow_style(model, para):
    try:
        style = model.StyleFamilies.getByName("ParagraphStyles").getByName(para.ParaStyleName)
        if para.OutlineLevel:
            return style.FollowStyle or "Text body"
    except Exception:
        pass
    return para.ParaStyleName


def insert_plain(model, text, cursor, content, style=None):
    lines = content.split("\n")
    for i, line in enumerate(lines):
        if i:
            text.insertControlCharacter(cursor, PARA_BREAK, False)
        if style:
            cursor.ParaStyleName = style
        text.insertString(cursor, line, False)


def _block_boundary(entry, t, position):
    """A collapsed cursor at the start of a fresh empty paragraph before/after the target."""
    model = entry.model
    text = model.Text
    paras = body(entry).paras
    if t.kind == "point" and t.label == "end" or (position == "after" and t.last == len(paras) - 1 and
                                                  t.kind in ("paras", "point")):
        anchor = paras[-1]
        cursor = text.createTextCursorByRange(text.getEnd())
        follower = None
    elif position == "before":
        anchor = paras[t.first]
        cursor = text.createTextCursorByRange(anchor.getStart())
        follower = anchor
    else:
        anchor = paras[t.last]
        cursor = text.createTextCursorByRange(anchor.getEnd())
        follower = paras[t.last + 1] if t.last + 1 < len(paras) else None
    empty_anchor = anchor.getString() == "" and follower is None and position != "before"
    if position == "before":
        text.insertControlCharacter(cursor, PARA_BREAK, False)
        cursor.gotoPreviousParagraph(False)
        style = anchor.ParaStyleName
    elif empty_anchor:
        style = anchor.ParaStyleName  # reuse the trailing empty paragraph
    else:
        style = follow_style(model, anchor)
        text.insertControlCharacter(cursor, PARA_BREAK, False)
    marker = None
    if follower is not None or position == "before":
        marker = model.createInstance("com.sun.star.text.Bookmark")
        marker.setName("__norvi_agent_follow")
        following = text.createTextCursorByRange(cursor.getStart())
        following.gotoNextParagraph(False)
        text.insertTextContent(following, marker, False)
    return cursor, marker, style


def _drop_stray(entry, marker):
    """Remove the empty paragraph that block insertion leaves before the following paragraph."""
    model = entry.model
    text = model.Text
    try:
        if marker is not None:
            anchor = marker.getAnchor()
            cursor = text.createTextCursorByRange(anchor.getStart())
            text.removeTextContent(marker)
            if not cursor.gotoPreviousParagraph(False):
                return
        else:
            cursor = text.createTextCursorByRange(text.getEnd())
            cursor.gotoStartOfParagraph(False)
        cursor.gotoEndOfParagraph(True)
        if cursor.getString() != "":
            return
        cursor.gotoStartOfParagraph(False)
        probe = text.createTextCursorByRange(cursor.getStart())
        if not probe.gotoPreviousParagraph(False):
            return
        probe.gotoEndOfParagraph(False)
        # Only join when the previous block is a paragraph that directly precedes the empty one.
        check = text.createTextCursorByRange(probe.getEnd())
        check.goRight(1, True)
        if check.getString() not in ("\n", "", "\r\n"):
            return
        if text.compareRegionStarts(check.getEnd(), cursor.getStart()) != 0:
            return
        joiner = text.createTextCursorByRange(probe.getEnd())
        joiner.gotoRange(cursor.getStart(), True)
        joiner.setString("")
    except Exception:
        pass


def insert_content(entry, t, content, fmt, position, style=None):
    model = entry.model
    fmt = guess_format(content, fmt)
    inline = position in ("start", "end", "replace") or t.kind == "range" or t.kind == "point" and t.label == "sel"
    if t.kind in ("table", "cells"):
        if t.kind == "cells":
            cell = t.cells.getCellByPosition(0, 0)
            cell.setString(content)
            return
        raise ToolError("Insert next to a table with a paragraph target (e.g. the paragraph after it).")
    if inline:
        rng = t.range
        holder = rng.getText()
        if position == "start":
            cursor = holder.createTextCursorByRange(rng.getStart())
        elif position == "replace" or (t.kind == "range" and position not in ("end",)):
            cursor = holder.createTextCursorByRange(rng)
            if fmt == "text":
                cursor.setString(content)
                return
            cursor.setString("")
        else:
            cursor = holder.createTextCursorByRange(rng.getEnd())
        if fmt == "text":
            insert_plain(model, holder, cursor, content, style)
        else:
            insert_rich(cursor, content, fmt)
        return
    cursor, marker, inherited = _block_boundary(entry, t, position or "after")
    if fmt == "text":
        insert_plain(model, model.Text, cursor, content, style or inherited)
        if marker is not None:
            model.Text.removeTextContent(marker)
    else:
        insert_rich(cursor, content, fmt)
        _drop_stray(entry, marker)


def delete_paras(entry, first, last):
    model = entry.model
    text = model.Text
    paras = body(entry).paras
    if first == 0 and last == len(paras) - 1:
        cursor = text.createTextCursor()
        cursor.gotoStart(False)
        cursor.gotoEnd(True)
        cursor.setString("")
        return
    for index in range(last, first - 1, -1):
        para = paras[index]
        try:
            para.dispose()
        except Exception:
            cursor = text.createTextCursorByRange(para.getStart())
            cursor.gotoEndOfParagraph(True)
            cursor.goRight(1, True)
            cursor.setString("")


def edit(entry, args):
    require(entry, "writer")
    model = entry.model
    action = args.get("action")
    suggest = bool_arg(args, "suggest")
    if action == "replace_all":
        find_text = args.get("find")
        if not find_text:
            raise ToolError("replace_all needs find (and replace).")
        descriptor = model.createReplaceDescriptor()
        descriptor.SearchString = find_text
        descriptor.ReplaceString = args.get("replace", "")
        descriptor.SearchRegularExpression = bool_arg(args, "regex")
        descriptor.SearchCaseSensitive = bool_arg(args, "case_sensitive", True)
        with editing(entry, f"Replace {find_text[:30]}", suggest=suggest):
            count = model.replaceAll(descriptor)
        return {"text": f"Replaced {count} occurrence(s).", "count": count}
    content = args.get("content")
    if action in ("insert", "replace") and content is None:
        raise ToolError(f"{action} needs content.")
    if action == "insert":
        t = resolve(entry, args.get("target"), "end")
        position = args.get("position") or ("replace" if t.label == "sel" and t.kind == "range" else "after")
        with editing(entry, "Insert text", suggest=suggest):
            insert_content(entry, t, content, args.get("format"), position, args.get("style"))
    elif action == "replace":
        t = resolve(entry, args.get("target"), "sel")
        with editing(entry, "Replace text", suggest=suggest):
            if t.kind == "paras":
                fmt = guess_format(content, args.get("format"))
                if fmt == "text" and t.first == t.last and "\n" not in content:
                    para = body(entry).paras[t.first]
                    cursor = model.Text.createTextCursorByRange(para.getStart())
                    cursor.gotoEndOfParagraph(True)
                    cursor.setString(content)
                else:
                    _replace_paras(entry, t, content, fmt, args.get("style"))
            else:
                insert_content(entry, t, content, args.get("format"), "replace", args.get("style"))
    elif action == "delete":
        target = args.get("target")
        if not target:
            raise ToolError("delete needs a target.")
        t = resolve(entry, target)
        with editing(entry, "Delete text", suggest=suggest):
            if t.kind == "paras":
                delete_paras(entry, t.first, t.last)
            elif t.kind == "table":
                t.table.dispose()
            elif t.kind == "cells":
                t.cells.setDataArray(tuple(tuple("" for _ in row) for row in t.cells.getDataArray()))
            else:
                t.range.setString("")
    else:
        raise ToolError("action must be insert, replace, delete or replace_all.")
    entry.invalidate()
    after = body(entry)
    return {"text": f"Done. The document now has {len(after.paras)} paragraphs. Re-read changed parts with "
                    f"doc_read before further targeted edits (paragraph ids may have shifted)."}


def _replace_paras(entry, t, content, fmt, style):
    """Replace paragraphs first..last with new content (markdown, html or multi-line text)."""
    model = entry.model
    first, last = t.first, t.last
    # Insert the new content after the last target paragraph, then delete the old ones.
    insert_content(entry, Target("paras", model.Text, first, last, t.range), content, fmt, "after", style)
    entry.invalidate()
    delete_paras(entry, first, last)


# ---------------------------------------------------------------- formatting

def font_props(font, model=None):
    values = {}
    if not font:
        return values
    if "family" in font:
        values["CharFontName"] = font["family"]
    if "size" in font:
        values["CharHeight"] = float(font["size"])
    if "bold" in font:
        values["CharWeight"] = BOLD if font["bold"] else 100.0
    if "italic" in font:
        values["CharPosture"] = enum("com.sun.star.awt.FontSlant", "ITALIC" if font["italic"] else "NONE")
    if "underline" in font:
        values["CharUnderline"] = 1 if font["underline"] else 0
    if "strike" in font:
        values["CharStrikeout"] = 1 if font["strike"] else 0
    if "color" in font:
        values["CharColor"] = color(font["color"])
    if "highlight" in font:
        value = color(font["highlight"])
        values["CharBackColor"] = value
        values["CharBackTransparent"] = value < 0
    if "caps" in font:
        values["CharCaseMap"] = {"none": 0, "upper": 1, "lower": 2, "title": 3, "small": 4}[font["caps"]]
    if "spacing" in font:
        values["CharKerning"] = int(round(float(font["spacing"]) * 2540 / 72))
    if font.get("superscript"):
        values["CharEscapement"] = 33
        values["CharEscapementHeight"] = 58
    if font.get("subscript"):
        values["CharEscapement"] = -33
        values["CharEscapementHeight"] = 58
    if font.get("superscript") is False and font.get("subscript") is False:
        values["CharEscapement"] = 0
        values["CharEscapementHeight"] = 100
    return values


def paragraph_props(paragraph):
    values = {}
    if not paragraph:
        return values
    if "align" in paragraph:
        values["ParaAdjust"] = enum("com.sun.star.style.ParagraphAdjust",
                                    {"left": "LEFT", "center": "CENTER", "right": "RIGHT",
                                     "justify": "BLOCK"}[paragraph["align"]])
    if "line_spacing" in paragraph:
        value = float(paragraph["line_spacing"])
        values["ParaLineSpacing"] = struct("com.sun.star.style.LineSpacing", Mode=0,
                                           Height=int(round(value * 100 if value <= 5 else value)))
    for key, name in (("space_before", "ParaTopMargin"), ("space_after", "ParaBottomMargin"),
                      ("indent_left", "ParaLeftMargin"), ("indent_right", "ParaRightMargin"),
                      ("indent_first", "ParaFirstLineIndent")):
        if key in paragraph:
            values[name] = length(paragraph[key])
    if "keep_with_next" in paragraph:
        values["ParaKeepTogether"] = bool(paragraph["keep_with_next"])
    if "page_break_before" in paragraph:
        values["BreakType"] = enum("com.sun.star.style.BreakType",
                                   "PAGE_BEFORE" if paragraph["page_break_before"] else "NONE")
    if "background" in paragraph:
        value = color(paragraph["background"])
        values["ParaBackColor"] = value
        values["ParaBackTransparent"] = value < 0
    return values


def apply(obj, values):
    errors = []
    for name, value in values.items():
        try:
            obj.setPropertyValue(name, value)
        except Exception as error:
            errors.append(f"{name}: {uno_message(error)}")
    return errors


def list_style(model, kind):
    names = set(model.StyleFamilies.getByName("NumberingStyles").getElementNames())
    choices = {"bullet": ("List 1", "Bullet •", "List Bullet"), "number": ("Numbering 123", "Numbering 1",
                                                                         "List Number")}[kind]
    for choice in choices:
        if choice in names:
            return choice
    raise ToolError(f"No {kind} list style is available in this document.")


def paragraphs_in(entry, t):
    if t.kind == "paras":
        return body(entry).paras[t.first:t.last + 1]
    if t.kind in ("range", "point") and t.range is not None:
        cursor = t.range.getText().createTextCursorByRange(t.range)
        found = []
        enum_ = cursor.createEnumeration()
        while enum_.hasMoreElements():
            item = enum_.nextElement()
            if item.supportsService(PARAGRAPH):
                found.append(item)
        return found
    return []


def format_text(entry, args):
    require(entry, "writer")
    model = entry.model
    t = resolve(entry, args.get("target"), "sel")
    if t.kind in ("table", "cells"):
        return format_table_cells(entry, t, args)
    errors = []
    with editing(entry, "Format text", suggest=bool_arg(args, "suggest")):
        paras = paragraphs_in(entry, t)
        if args.get("paragraph_style"):
            name = args["paragraph_style"]
            if not model.StyleFamilies.getByName("ParagraphStyles").hasByName(name):
                raise ToolError(f"No paragraph style named {name!r}. styles action=list family=paragraph lists them.")
            for para in paras:
                para.ParaStyleName = name
        para_values = paragraph_props(args.get("paragraph"))
        lst = args.get("list")
        if lst:
            kind = lst.get("type", "bullet")
            if kind == "none":
                para_values["NumberingStyleName"] = ""
            else:
                para_values["NumberingStyleName"] = list_style(model, kind)
            if lst.get("level"):
                para_values["NumberingLevel"] = max(0, int(lst["level"]) - 1)
        for para in paras:
            errors += apply(para, para_values)
        char_values = font_props(args.get("font"))
        if args.get("character_style"):
            char_values["CharStyleName"] = args["character_style"]
        raw = args.get("props") or {}
        if script_url(raw):
            raise ToolError("Properties cannot carry macro, script or command URLs (for example a HyperLinkURL that "
                            "runs code).")
        if char_values or raw:
            rng = t.range if t.kind in ("range", "paras") else None
            if rng is None and paras:
                rng = span(model, body(entry).paras, t.first, t.last) if t.first is not None else None
            if rng is None:
                raise ToolError("Select or target some text to format characters.")
            errors += apply(rng, char_values)
            for name, value in raw.items():
                try:
                    rng.setPropertyValue(name, value)
                except Exception:
                    try:
                        for para in paras:
                            para.setPropertyValue(name, value)
                    except Exception as error:
                        errors.append(f"{name}: {uno_message(error)}")
    result = f"Formatted {t.label} ({len(paras)} paragraph(s))."
    if errors:
        result += " Some properties were rejected: " + "; ".join(errors[:6])
    return {"text": result}


# ---------------------------------------------------------------- tables

def table_borders(kind, colour=0xBFBFC8, width=18):
    line = struct("com.sun.star.table.BorderLine2", Color=colour, OuterLineWidth=width, LineWidth=width)
    none = struct("com.sun.star.table.BorderLine2")
    border = struct("com.sun.star.table.TableBorder2")
    use = {"all": "TBLRHV", "outer": "TBLR", "horizontal": "TBH", "none": ""}[kind]
    for key, attr in (("T", "TopLine"), ("B", "BottomLine"), ("L", "LeftLine"), ("R", "RightLine"),
                      ("H", "HorizontalLine"), ("V", "VerticalLine")):
        setattr(border, attr, line if key in use else none)
        setattr(border, "Is" + attr + "Valid", True)
    return border


def table_style_names(model):
    try:
        return list(model.StyleFamilies.getByName("TableStyles").getElementNames())
    except Exception:
        return []


def apply_table_style(model, table, name):
    family = model.StyleFamilies.getByName("TableStyles")
    names = table_style_names(model)
    if name not in names:
        lookup = {}
        for candidate in names:
            lookup[candidate.lower()] = candidate
            try:
                lookup[family.getByName(candidate).DisplayName.lower()] = candidate
            except Exception:
                pass
        if name.lower() not in lookup:
            raise ToolError(f"No table style {name!r}. Available: {', '.join(names[:20])}")
        name = lookup[name.lower()]
    try:
        table.TableTemplateName = name
    except Exception:
        table.autoFormat(name)


def insert_table(entry, args):
    model = entry.model
    data = args.get("data") or [[""]]
    if not isinstance(data, list) or not data or not all(isinstance(r, list) for r in data):
        raise ToolError("data must be a 2-D array (list of rows).")
    rows = len(data)
    cols = max(len(r) for r in data)
    if rows * cols > 20000:
        raise ToolError("Tables are limited to 20,000 cells per call.")
    grid = tuple(tuple(_cell_value(r[c]) if c < len(r) else "" for c in range(cols)) for r in data)
    t = resolve(entry, args.get("target"), "end")
    table = model.createInstance("com.sun.star.text.TextTable")
    table.initialize(rows, cols)
    if args.get("name"):
        table.setName(args["name"])
    with editing(entry, "Insert table"):
        if t.kind == "point" and t.label == "end":
            cursor = model.Text.createTextCursorByRange(model.Text.getEnd())
            last = body(entry).paras[-1]
            if last.getString() != "":
                model.Text.insertControlCharacter(cursor, PARA_BREAK, False)
            model.Text.insertTextContent(cursor, table, False)
        elif t.kind in ("paras", "point", "range") and t.first is not None:
            cursor, marker, _ = _block_boundary(entry, t, args.get("position") or "after")
            model.Text.insertTextContent(cursor, table, False)
            if marker is not None:
                model.Text.removeTextContent(marker)
                _drop_empty_after(entry, table)
        else:
            raise ToolError("Insert tables relative to a paragraph target or at end.")
        _fill_table(table, grid)
        header = bool_arg(args, "header", True)
        table.RepeatHeadline = header
        try:
            table.HeaderRowCount = 1 if header else 0
        except Exception:
            pass
        style = args.get("style")
        if style:
            apply_table_style(model, table, style)
        elif header:
            table.getCellRangeByName(f"A1:{_col(cols - 1)}1").CharWeight = BOLD
        if args.get("widths"):
            set_widths(table, args["widths"])
    return {"text": f"Inserted table {table.getName()} ({rows}x{cols}). Target it as table:{table.getName()}."}


def _col(index):
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _drop_empty_after(entry, table):
    """Remove the empty paragraph a table insertion leaves behind, when other text follows it."""
    entry.invalidate()
    blocks = body(entry).blocks
    for i, (kind, item) in enumerate(blocks):
        if kind == "t" and item == table and i + 2 < len(blocks) and blocks[i + 1][0] == "p":
            para = body(entry).paras[blocks[i + 1][1]]
            if para.getString() == "":
                try:
                    para.dispose()
                except Exception:
                    pass
            break
    entry.invalidate()


def _cell_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return float(value)
    return str(value)


def _fill_table(table, grid):
    try:
        table.setDataArray(grid)
    except Exception:
        for r, row in enumerate(grid):
            for c, value in enumerate(row):
                cell = table.getCellByPosition(c, r)
                if isinstance(value, float):
                    cell.setValue(value)
                else:
                    cell.setString(value)


def set_widths(table, widths):
    total = table.TableColumnRelativeSum
    if len(widths) != table.getColumns().getCount():
        raise ToolError("widths needs one entry per column.")
    s = float(sum(widths))
    separators = list(table.TableColumnSeparators)
    position = 0.0
    for i, sep in enumerate(separators):
        position += widths[i] / s * total
        sep.Position = int(round(position))
    table.TableColumnSeparators = tuple(separators)


def format_table_cells(entry, t, args):
    cells = t.cells if t.kind == "cells" else t.table.getCellRangeByName(_full_range(t.table))
    errors = []
    with editing(entry, "Format table"):
        values = font_props(args.get("font"))
        if args.get("fill"):
            value = color(args["fill"])
            values["BackColor"] = value
            values["BackTransparent"] = value < 0
        if args.get("align"):
            values["ParaAdjust"] = enum("com.sun.star.style.ParagraphAdjust",
                                        {"left": "LEFT", "center": "CENTER", "right": "RIGHT",
                                         "justify": "BLOCK"}[args["align"]])
        if args.get("paragraph"):
            values.update(paragraph_props(args["paragraph"]))
        errors += apply(cells, values)
        if args.get("borders"):
            (t.table if t.kind == "table" else cells).setPropertyValue("TableBorder2", table_borders(args["borders"]))
    return {"text": f"Formatted {t.label}." + (" Rejected: " + "; ".join(errors[:5]) if errors else "")}


def _full_range(table):
    names = table.getCellNames()
    return f"{names[0]}:{names[-1]}"


def table_tool(entry, args):
    require(entry, "writer")
    action = args["action"]
    if action == "insert":
        return insert_table(entry, args)
    t = resolve(entry, args.get("target"), "sel")
    if t.kind not in ("table", "cells"):
        raise ToolError("Target a table: table:Name or table:Name!B2:C4 (doc_outline lists tables).")
    table = t.table
    model = entry.model
    with editing(entry, f"Table {action}"):
        if action == "set":
            data = args.get("data")
            if not data:
                raise ToolError("set needs data.")
            start = t.cells.getCellByPosition(0, 0).CellName if t.kind == "cells" else "A1"
            col0 = ord(start[0]) - 65
            row0 = int(start[1:]) - 1
            for r, row in enumerate(data):
                for c, value in enumerate(row):
                    try:
                        cell = table.getCellByPosition(col0 + c, row0 + r)
                    except Exception as error:
                        raise ToolError(f"The table has no cell at row {row0 + r + 1}, column {col0 + c + 1}; "
                                        "add rows/columns first.") from error
                    value = _cell_value(value)
                    if isinstance(value, float):
                        cell.setValue(value)
                    else:
                        cell.setString(value)
        elif action == "style":
            apply_table_style(model, table, args.get("style") or "Default Style")
        elif action == "format":
            pass
        elif action in ("add_rows", "add_columns", "delete_rows", "delete_columns"):
            count = int_arg(args, "count", 1, 1, 1000)
            group = table.getRows() if "rows" in action else table.getColumns()
            total = group.getCount()
            index = int_arg(args, "index", total + 1 if action.startswith("add") else total, 1, total + 1) - 1
            if action.startswith("add"):
                group.insertByIndex(min(index, total), count)
            else:
                group.removeByIndex(index, count)
        elif action == "merge":
            if t.kind != "cells":
                raise ToolError("merge needs table:Name!B2:C3.")
            cursor = table.createCursorByCellName(t.cells.getCellByPosition(0, 0).CellName)
            last = t.cells.getCellByPosition(t.cells.getColumns().getCount() - 1, t.cells.getRows().getCount() - 1)
            cursor.gotoCellByName(last.CellName, True)
            cursor.mergeRange()
        elif action == "delete":
            table.dispose()
            return {"text": "Deleted the table."}
        if action in ("format", "set", "style") and any(args.get(k) for k in ("font", "fill", "align", "borders")):
            format_table_cells(entry, t, args)
        if args.get("widths"):
            set_widths(table, args["widths"])
    return {"text": f"{action} done on {table.getName()} ({table.getRows().getCount()}x"
                    f"{table.getColumns().getCount()})."}


# ---------------------------------------------------------------- objects

GRAPHIC_PROVIDER = "com.sun.star.graphic.GraphicProvider"
MATH_CLSID = "078B7ABA-54FC-457F-8551-6147e776a997"


def to_url(path):
    if re.match(r"^[a-z][a-z0-9+.-]*://", path, re.I) or path.startswith("file:"):
        return path
    full = Path(path).expanduser()
    if not full.exists():
        raise ToolError(f"No such file: {path}")
    return full.resolve().as_uri()


def load_graphic(ctx, path):
    provider = ctx.ServiceManager.createInstanceWithContext(GRAPHIC_PROVIDER, ctx)
    graphic = provider.queryGraphic(props(URL=to_url(path)))
    if graphic is None:
        raise ToolError(f"Office could not read the image {path}.")
    return graphic


def graphic_size(graphic, width=None, height=None):
    size = graphic.Size100thMM
    if not size.Width or not size.Height:
        pixels = graphic.SizePixel
        size = struct("com.sun.star.awt.Size", Width=int(pixels.Width * 2540 / 96),
                      Height=int(pixels.Height * 2540 / 96))
    if width and not height:
        height = int(width * size.Height / size.Width)
    elif height and not width:
        width = int(height * size.Width / size.Height)
    elif not width and not height:
        width, height = size.Width, size.Height
        if width > 16000:
            height = int(height * 16000 / width)
            width = 16000
    return width, height


ANCHORS = {"inline": "AS_CHARACTER", "paragraph": "AT_PARAGRAPH", "page": "AT_PAGE"}
WRAPS = {"none": "NONE", "around": "DYNAMIC", "left": "LEFT", "right": "RIGHT"}
FIELDS = {"page_number": "PageNumber", "page_count": "PageCount", "date": "DateTime", "time": "DateTime",
          "title": "docinfo.Title", "author": "Author", "word_count": "WordCount"}


def make_field(model, kind):
    name = FIELDS[kind]
    field = model.createInstance("com.sun.star.text.TextField." + name)
    if kind == "page_number":
        field.NumberingType = 4  # ARABIC
        field.SubType = enum("com.sun.star.text.PageNumberType", "CURRENT")
    elif kind in ("date", "time"):
        field.IsDate = kind == "date"
        field.IsFixed = False
    elif kind == "page_count":
        field.NumberingType = 4
    elif kind == "author":
        field.FullName = True
    return field


def insertion_cursor(entry, t, position):
    """Collapsed cursor for inline objects; new paragraphs for block objects are made by callers."""
    if t.kind in ("range", "point") and t.range is not None:
        holder = t.range.getText()
        anchor = t.range.getStart() if position == "start" or position == "before" else t.range.getEnd()
        return holder, holder.createTextCursorByRange(anchor)
    if t.kind == "paras":
        para = body(entry).paras[t.last if position != "before" and position != "start" else t.first]
        holder = entry.model.Text
        anchor = para.getStart() if position in ("before", "start") else para.getEnd()
        return holder, holder.createTextCursorByRange(anchor)
    raise ToolError("Target a paragraph, text or the selection.")


def insert_object(entry, args):
    require(entry, "writer")
    model = entry.model
    kind = args["kind"]
    t = resolve(entry, args.get("target"), "sel" if kind in ("footnote", "endnote", "field", "hyperlink",
                                                             "bookmark") else "end")
    position = args.get("position") or "after"
    with editing(entry, "Insert " + kind.replace("_", " ")):
        if kind in ("page_break", "column_break"):
            if t.kind == "paras" and position == "before":
                para = body(entry).paras[t.first]
            else:
                cursor, marker, style = _block_boundary(entry, t, "after")
                if marker is not None:
                    model.Text.removeTextContent(marker)
                cursor.ParaStyleName = style
                para = cursor
            para.BreakType = enum("com.sun.star.style.BreakType",
                                  "PAGE_BEFORE" if kind == "page_break" else "COLUMN_BEFORE")
            return {"text": f"Inserted a {kind.replace('_', ' ')}."}
        if kind == "horizontal_rule":
            cursor, marker, _ = _block_boundary(entry, t, position)
            if marker is not None:
                model.Text.removeTextContent(marker)
            cursor.ParaStyleName = "Horizontal Line"
            return {"text": "Inserted a horizontal line."}
        if kind == "toc":
            cursor, marker, _ = _block_boundary(entry, t, position if args.get("target") else "before")
            if marker is not None:
                model.Text.removeTextContent(marker)
            index = model.createInstance("com.sun.star.text.ContentIndex")
            index.CreateFromOutline = True
            index.Title = args.get("text") or "Contents"
            model.Text.insertTextContent(cursor, index, False)
            index.update()
            return {"text": "Inserted and updated a table of contents."}
        if kind == "section":
            section = model.createInstance("com.sun.star.text.TextSection")
            if args.get("name"):
                section.setName(args["name"])
            columns = int_arg(args, "columns", 1, 1, 10)
            if columns > 1:
                text_columns = model.createInstance("com.sun.star.text.TextColumns")
                text_columns.setColumnCount(columns)
                section.TextColumns = text_columns
            if t.kind == "paras":
                model.Text.insertTextContent(t.range, section, True)
            else:
                cursor, marker, _ = _block_boundary(entry, t, position)
                if marker is not None:
                    model.Text.removeTextContent(marker)
                model.Text.insertTextContent(cursor, section, False)
            return {"text": f"Inserted section {section.getName()}."}
        if kind == "caption":
            cursor, marker, _ = _block_boundary(entry, t, position)
            if marker is not None:
                model.Text.removeTextContent(marker)
            cursor.ParaStyleName = "Caption" if model.StyleFamilies.getByName("ParagraphStyles").hasByName(
                "Caption") else "Standard"
            model.Text.insertString(cursor, args.get("text") or "Caption", False)
            return {"text": "Inserted a caption paragraph."}
        if kind == "bookmark":
            if t.range is None:
                raise ToolError("Target text for the bookmark.")
            mark = model.createInstance("com.sun.star.text.Bookmark")
            mark.setName(args.get("name") or "Bookmark")
            t.range.getText().insertTextContent(t.range, mark, True)
            return {"text": f"Bookmark {mark.getName()} set; target it as bm:{mark.getName()}."}
        if kind == "hyperlink":
            url = args.get("url")
            if not url:
                raise ToolError("hyperlink needs url.")
            if script_url(url):
                raise ToolError("Links that run macros, scripts or Office commands cannot be inserted.")
            if args.get("text"):
                holder, cursor = insertion_cursor(entry, t, position if t.kind != "range" else "replace")
                if t.kind == "range" and position == "replace":
                    cursor = holder.createTextCursorByRange(t.range)
                    cursor.setString(args["text"])
                else:
                    start = holder.createTextCursorByRange(cursor.getStart())
                    holder.insertString(cursor, args["text"], False)
                    start.gotoRange(cursor.getEnd(), True)
                    cursor = start
                cursor.HyperLinkURL = url
            else:
                if t.range is None or not t.range.getString():
                    raise ToolError("Target the text to link (find:… or sel), or pass text.")
                t.range.HyperLinkURL = url
            return {"text": "Hyperlink set."}
        holder, cursor = insertion_cursor(entry, t, position)
        if kind in ("footnote", "endnote"):
            note = model.createInstance("com.sun.star.text." + ("Footnote" if kind == "footnote" else "Endnote"))
            holder.insertTextContent(cursor, note, False)
            note.setString(args.get("text") or "")
            return {"text": f"Inserted a {kind}."}
        if kind == "field":
            field = make_field(model, args.get("field") or "page_number")
            holder.insertTextContent(cursor, field, False)
            return {"text": f"Inserted a {args.get('field') or 'page_number'} field."}
        if kind == "image":
            if not args.get("path"):
                raise ToolError("image needs path.")
            graphic = load_graphic(entry.ctx, args["path"])
            width, height = graphic_size(graphic, length(args.get("width")), length(args.get("height")))
            image = model.createInstance("com.sun.star.text.TextGraphicObject")
            image.Graphic = graphic
            image.AnchorType = enum("com.sun.star.text.TextContentAnchorType",
                                    ANCHORS.get(args.get("anchor") or "paragraph"))
            if args.get("wrap"):
                image.TextWrap = enum("com.sun.star.text.WrapTextMode", WRAPS[args["wrap"]])
            if t.kind == "paras" and args.get("anchor") != "inline":
                cursor, marker, _ = _block_boundary(entry, t, position)
                if marker is not None:
                    model.Text.removeTextContent(marker)
                holder = model.Text
            holder.insertTextContent(cursor, image, False)
            image.Width = width
            image.Height = height
            if args.get("anchor", "paragraph") == "paragraph":
                image.HoriOrient = const("com.sun.star.text.HoriOrientation.CENTER")
            return {"text": f"Inserted image {image.getName()} {mm(width)}x{mm(height)}mm."}
        if kind == "equation":
            obj = model.createInstance("com.sun.star.text.TextEmbeddedObject")
            obj.CLSID = MATH_CLSID
            obj.AnchorType = enum("com.sun.star.text.TextContentAnchorType", "AS_CHARACTER")
            holder.insertTextContent(cursor, obj, False)
            obj.getEmbeddedObject().Formula = args.get("text") or "a^2 + b^2 = c^2"
            return {"text": "Inserted an equation (StarMath syntax)."}
    raise ToolError(f"Unknown kind {kind!r}.")


# ---------------------------------------------------------------- pages

SIZES = {"a4": (210, 297), "letter": (215.9, 279.4), "legal": (215.9, 355.6), "a3": (297, 420),
         "a5": (148, 210), "b5": (176, 250), "tabloid": (279.4, 431.8)}


def parse_size(text):
    key = text.strip().lower()
    if key in SIZES:
        w, h = SIZES[key]
        return int(w * 100), int(h * 100)
    match = re.fullmatch(r"\s*([\d.]+\s*[a-z]*)\s*[x×]\s*([\d.]+\s*[a-z]*)\s*", key)
    if not match:
        raise ToolError(f"Unknown page size {text!r}. Use A4, Letter, Legal, A3, A5, B5, Tabloid or WxH.")
    unit = re.search(r"[a-z]+$", match.group(2))
    first = match.group(1) + ("" if re.search(r"[a-z]$", match.group(1)) or not unit else unit.group(0))
    return length(first), length(match.group(2))


def fill_with_fields(model, xtext, template, align=None):
    xtext.setString("")
    cursor = xtext.createTextCursor()
    parts = re.split(r"(\{page\}|\{pages\})", template)
    for part in parts:
        if part == "{page}":
            xtext.insertTextContent(cursor, make_field(model, "page_number"), False)
        elif part == "{pages}":
            xtext.insertTextContent(cursor, make_field(model, "page_count"), False)
        elif part:
            xtext.insertString(cursor, part, False)
    if align:
        cursor.gotoStart(False)
        cursor.gotoEnd(True)
        cursor.ParaAdjust = enum("com.sun.star.style.ParagraphAdjust", align)


def page_tool(entry, args):
    require(entry, "writer")
    model = entry.model
    name = args.get("page_style")
    if not name:
        t = resolve(entry, args.get("target"), "p:0")
        paras = paragraphs_in(entry, t) or body(entry).paras[:1]
        name = paras[0].PageStyleName
    family = model.StyleFamilies.getByName("PageStyles")
    if not family.hasByName(name):
        raise ToolError(f"No page style {name!r}. Available: {', '.join(family.getElementNames()[:12])}")
    style = family.getByName(name)
    changed = []
    with editing(entry, "Page setup", lock=False):
        if args.get("size"):
            w, h = parse_size(args["size"])
            style.Width, style.Height = w, h
            changed.append("size")
        if args.get("orientation"):
            landscape = args["orientation"] == "landscape"
            w, h = style.Width, style.Height
            if landscape != (w > h):
                style.Width, style.Height = h, w
            style.IsLandscape = landscape
            changed.append("orientation")
        margins = args.get("margins") or {}
        for key, prop in (("top", "TopMargin"), ("bottom", "BottomMargin"), ("left", "LeftMargin"),
                          ("right", "RightMargin")):
            if key in margins:
                style.setPropertyValue(prop, length(margins[key]))
                changed.append(key + " margin")
        if args.get("columns"):
            columns = model.createInstance("com.sun.star.text.TextColumns")
            columns.setColumnCount(int(args["columns"]))
            if args.get("column_gap") is not None:
                columns.AutomaticDistance = length(args["column_gap"])
            style.TextColumns = columns
            changed.append("columns")
        for part in ("header", "footer"):
            if part in args:
                value = args[part]
                prefix = part.capitalize()
                if value is False or value == "":
                    style.setPropertyValue(prefix + "IsOn", False)
                else:
                    style.setPropertyValue(prefix + "IsOn", True)
                    if isinstance(value, str):
                        fill_with_fields(model, style.getPropertyValue(prefix + "Text"), value)
                changed.append(part)
        numbers = args.get("page_numbers")
        if numbers and numbers != "none":
            part, side = numbers.split("_")
            prefix = part.capitalize()
            style.setPropertyValue(prefix + "IsOn", True)
            fill_with_fields(model, style.getPropertyValue(prefix + "Text"), "{page}",
                             {"left": "LEFT", "center": "CENTER", "right": "RIGHT"}[side])
            changed.append("page numbers")
        if args.get("background"):
            value = color(args["background"])
            if value < 0:
                style.FillStyle = enum("com.sun.star.drawing.FillStyle", "NONE")
            else:
                style.FillStyle = enum("com.sun.star.drawing.FillStyle", "SOLID")
                style.FillColor = value
            changed.append("background")
    return {"text": f"Page style {name}: {', '.join(changed) or 'no changes'}. Now {mm(style.Width)}x"
                    f"{mm(style.Height)}mm, margins {mm(style.TopMargin)}/{mm(style.RightMargin)}/"
                    f"{mm(style.BottomMargin)}/{mm(style.LeftMargin)}mm."}


# ---------------------------------------------------------------- inspect

PARA_INSPECT = ("ParaStyleName", "CharFontName", "CharHeight", "CharWeight", "CharPosture", "CharColor",
                "ParaAdjust", "ParaTopMargin", "ParaBottomMargin", "ParaLeftMargin", "ParaFirstLineIndent",
                "ParaLineSpacing", "OutlineLevel", "NumberingStyleName", "NumberingLevel", "PageStyleName",
                "BreakType")


def inspect(entry, target, names=None):
    require(entry, "writer")
    t = resolve(entry, target)
    if t.kind in ("table", "cells"):
        table = t.table
        info = {"name": table.getName(), "rows": table.getRows().getCount(),
                "columns": table.getColumns().getCount()}
        for prop in names or ("TableTemplateName", "RepeatHeadline", "Width", "TableColumnSeparators"):
            try:
                info[prop] = plain(table.getPropertyValue(prop))
            except Exception:
                pass
        return {"data": info}
    items = paragraphs_in(entry, t)[:10]
    out = []
    for para in items:
        record = {"text": para.getString()[:80]}
        for prop in names or PARA_INSPECT:
            try:
                value = para.getPropertyValue(prop)
                if prop == "CharColor":
                    value = hex_color(value)
                record[prop] = plain(value)
            except Exception:
                pass
        out.append(record)
    if t.kind == "range" and t.range is not None:
        rng = {}
        for prop in names or FONT_PROPS:
            try:
                rng[prop] = plain(t.range.getPropertyValue(prop))
            except Exception:
                pass
        return {"data": {"range_text": t.range.getString()[:200], "range": rng, "paragraphs": out}}
    return {"data": {"paragraphs": out}}
