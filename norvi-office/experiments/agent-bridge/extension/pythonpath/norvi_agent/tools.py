"""Tool dispatch (runs on Office's main thread): validation, access checks and the general tools."""
import base64
import contextlib
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import uno

from . import calc, chart, draw, review, schemas, styles, writer
from .docs import editing, frame_of, system_path, undo_titles
from .util import (ToolError, bool_arg, carries_html_code, carries_script_url, int_arg, private_dir, props,
                   pv, script_url, uno_message)


class NeedConsent(Exception):
    def __init__(self, entry, edit, waiter):
        super().__init__(entry.id)
        self.entry = entry
        self.edit = edit
        self.waiter = waiter  # registered before the bar appears, so an instant answer is never missed


TYPES = {"string": str, "boolean": bool, "integer": int, "number": (int, float), "array": list, "object": dict}


def validate(name, args):
    spec = schemas.BY_NAME.get(name)
    if spec is None:
        raise ToolError(f"Unknown tool {name!r}. Tools: {', '.join(schemas.TOOL_NAMES)}", "unknown_tool")
    if not isinstance(args, dict):
        raise ToolError("Tool arguments must be an object.")
    schema = spec["inputSchema"]
    allowed = schema["properties"]
    unknown = [k for k in args if k not in allowed]
    if unknown:
        raise ToolError(f"{name} does not take {', '.join(unknown)}. Arguments: {', '.join(allowed)}.")
    missing = [k for k in schema["required"] if args.get(k) is None]
    if missing:
        raise ToolError(f"{name} needs {', '.join(missing)}.")
    for key, value in args.items():
        rule = allowed[key]
        if value is None:
            continue
        if "enum" in rule and value not in rule["enum"]:
            raise ToolError(f"{key} must be one of: {', '.join(map(str, rule['enum']))}.")
        kinds = rule.get("type")
        if kinds:
            kinds = kinds if isinstance(kinds, list) else [kinds]
            ok = any(isinstance(value, TYPES[k]) and not (k in ("integer", "number") and isinstance(value, bool))
                     for k in kinds)
            if not ok:
                raise ToolError(f"{key} must be {' or '.join(kinds)}.")


# ---------------------------------------------------------------- entry point

def call(bridge, name, args, client="agent", nested=False):
    args = dict(args or {})
    validate(name, args)
    if name == "office_help":
        topic = (args.get("topic") or "all").lower()
        return {"text": schemas.GUIDE.get(topic, schemas.GUIDE["all"])}
    if name == "office_status":
        return status(bridge)
    if name == "office_open":
        return open_document(bridge, args, client)
    entry = bridge.docs.resolve(args.get("doc"))
    entry.client = client
    edit = schemas.needs_edit(name, args)
    if edit:
        refuse_script_urls(name, args)
    check_access(bridge, entry, edit, client)
    handler = HANDLERS[name]
    started = time.monotonic()
    result = handler(bridge, entry, args)
    bridge.activity(entry, name, args, client, time.monotonic() - started, edit)
    return result


def refuse_script_urls(name, args):
    """Nothing an agent writes may carry a URL that runs code or an Office command: not a link in HTML or
    Markdown, a HYPERLINK formula, a property or a command argument. Rich content may not bind events or carry
    script blocks either. office_python is gated on its own; office_command's command name is checked against
    the catalogue; a batch's ops are checked one by one, each under its own tool's rules."""
    if name == "office_python":
        return
    skipped = {"office_command": ("command", "search"), "office_batch": ("ops",)}.get(name, ())
    checked = {key: value for key, value in args.items() if key not in skipped}
    if carries_script_url(checked):
        raise ToolError("Agents cannot write macro, script or Office command URLs (such as vnd.sun.star.script:, "
                        "macro: or .uno:) into documents. Remove the link or describe it in words.", "script_url")
    content = args.get("content")
    if isinstance(content, str):
        # The format Writer will import with, guessed the same way when the agent gives none.
        fmt = writer.guess_format(content, args.get("format"))
        if fmt in ("html", "markdown") and carries_html_code(content, markdown=fmt == "markdown"):
            raise ToolError("HTML and Markdown content cannot contain script elements or event attributes "
                            "(onclick=, sdonclick=...). Remove them; links and formatting are fine.", "script_url")


def check_access(bridge, entry, edit, client):
    # Documents an agent opened hold an ordinary edit grant, so Off, Deny and Stop apply to them too.
    level = bridge.access.level(entry.id)
    if level == "off":
        raise ToolError("Agent access is turned off in Office (Tools ▸ Add-ons ▸ Agent Access).", "access_off")
    if level == "denied":
        raise ToolError("The user declined access to this document. Ask them to allow it from Tools ▸ Add-ons ▸ "
                        "Agent Access if they want you to continue.", "access_denied")
    if level == "edit" or (level == "read" and not edit):
        return
    waiter = bridge.access.waiter(entry.id)
    bridge.consent.ask(entry, client, edit)
    raise NeedConsent(entry, edit, waiter)


def by_kind(entry, writer_fn=None, calc_fn=None, draw_fn=None):
    if entry.kind == "writer" and writer_fn:
        return writer_fn
    if entry.kind == "calc" and calc_fn:
        return calc_fn
    if entry.kind in ("impress", "draw") and draw_fn:
        return draw_fn
    raise ToolError(f"This tool does not support {entry.kind} documents.", "wrong_kind")


# ---------------------------------------------------------------- status and open

def office_version(ctx):
    try:
        provider = ctx.ServiceManager.createInstanceWithContext("com.sun.star.configuration.ConfigurationProvider",
                                                                ctx)
        node = provider.createInstanceWithArguments("com.sun.star.configuration.ConfigurationAccess",
                                                    (pv("nodepath", "/org.openoffice.Setup/Product"),))
        return node.getByName("ooSetupVersionAboutBox")
    except Exception:
        return "?"


def selection_summary(entry):
    try:
        if entry.kind == "writer":
            t = writer.selection(entry)
            text = t.range.getString() if t.range is not None else ""
            where = f"p:{t.first}" if t.first is not None else t.label
            return f"{where}" + (f" selected {text[:60]!r}" if text else " (cursor)")
        if entry.kind == "calc":
            return calc.resolve(entry, "sel")[2]
        if entry.kind in ("impress", "draw"):
            index, page, shape, _ = draw.resolve(entry, "sel")
            return f"slide:{index + 1}" + (f", shape {shape.Name or draw.shape_kind(shape)}" if shape is not None else "")
    except Exception:
        return ""
    return ""


def details(entry):
    model = entry.model
    try:
        if entry.kind == "writer":
            pages = model.getCurrentController().getPropertyValue("PageCount")
            return f"{pages} page(s), {model.getPropertyValue('WordCount')} words"
        if entry.kind == "calc":
            return f"{model.Sheets.getCount()} sheet(s), active {calc.active_sheet(model).getName()}"
        if entry.kind in ("impress", "draw"):
            return f"{model.getDrawPages().getCount()} slide(s)"
    except Exception:
        return ""
    return ""


def status(bridge):
    docs = bridge.docs.all()
    active = bridge.docs.active()
    access = bridge.access
    mode = access.mode + (" (all documents allowed this session)" if access.allow_all else "")
    lines = [f"Norvi Office agent bridge {schemas.VERSION} · LibreOffice {office_version(bridge.ctx)} · "
             f"access {mode}" + (" · scripts allowed" if access.allow_scripts else "")]
    if not docs:
        lines.append("No documents are open. office_open opens or creates one.")
    for entry in docs:
        model = entry.model
        level = access.level(entry.id) or "ask"
        flags = ["opened by an agent"] if entry.opened_by_agent else []
        try:
            if model.isModified():
                flags.append("modified")
            if model.isReadonly():
                flags.append("read-only")
        except Exception:
            pass
        path = system_path(model.getURL()) or "unsaved"
        marker = "*" if active is not None and entry is active else " "
        lines.append(f"{marker} {entry.id} {entry.kind} · {model.getTitle()} · {path}"
                     + (f" · {', '.join(flags)}" if flags else "") + f" · {details(entry)} · access {level}")
        # The selection is document content: only for documents the agent may read.
        summary = selection_summary(entry) if level in ("edit", "read") else None
        if summary:
            lines.append(f"    selection: {summary}")
    lines.append("* = active document (the default for every tool)")
    return {"text": "\n".join(lines)}


FACTORIES = {"writer": "private:factory/swriter", "calc": "private:factory/scalc",
             "impress": "private:factory/simpress", "draw": "private:factory/sdraw"}


def to_url(path):
    """A local file's URL. Other URLs could reach macros or protocol handlers, so office_open refuses them."""
    if re.match(r"^[a-z][a-z0-9+.-]*:", path, re.I):
        if not path.lower().startswith("file:"):
            raise ToolError("office_open opens local files. Give a path (or a file: URL).", "not_a_file")
        return path
    full = Path(path).expanduser()
    if not full.is_absolute():
        full = Path.home() / full
    return full.resolve().as_uri()


def open_document(bridge, args, client):
    if bridge.access.mode == "off":
        raise ToolError("Agent access is turned off in Office (Tools ▸ Add-ons ▸ Agent Access).", "access_off")
    desktop = bridge.docs.desktop
    load = []
    if args.get("new"):
        url = FACTORIES[args["new"]]
    elif args.get("template"):
        url = to_url(args["template"])
        load.append(pv("AsTemplate", True))
    elif args.get("path"):
        url = to_url(args["path"])
        if url.startswith("file:") and not Path(uno.fileUrlToSystemPath(url)).exists():
            raise ToolError(f"No such file: {args['path']}")
    else:
        raise ToolError("office_open needs path, new or template.")
    if bool_arg(args, "read_only"):
        load.append(pv("ReadOnly", True))
    already = []
    components = desktop.getComponents().createEnumeration()
    while components.hasMoreElements():
        already.append(components.nextElement())
    model = desktop.loadComponentFromURL(url, "_default", 0, tuple(load))
    if model is None:
        raise ToolError("Office could not open that document.")
    entry = bridge.docs.entry(model)
    if any(model == other for other in already):
        # Office returns the open copy. The user's choice for it stands: opening it again grants nothing.
        level = bridge.access.level(entry.id) or "ask"
        return {"text": f"{entry.id} ({entry.kind}) {model.getTitle()} is already open (access {level}). It is now "
                        "the active document.", "doc": entry.id}
    entry.opened_by_agent = True
    bridge.access.decide(entry.id, "edit")
    return {"text": f"Opened {entry.id} ({entry.kind}) {model.getTitle()}. It is now the active document.",
            "doc": entry.id}


# ---------------------------------------------------------------- read dispatchers

def outline(bridge, entry, args):
    return by_kind(entry, writer.outline, calc.outline, draw.outline)(entry)


def read(bridge, entry, args):
    if entry.kind == "math":
        return {"text": entry.model.Formula}
    return by_kind(entry, writer.read, calc.read, draw.read)(entry, args)


def find(bridge, entry, args):
    return by_kind(entry, writer.find, calc.find, draw.find)(entry, args)


def inspect(bridge, entry, args):
    return by_kind(entry, writer.inspect, calc.inspect, draw.inspect)(entry, args.get("target"), args.get("props"))


# ---------------------------------------------------------------- rendering

def runtime_dir(*parts):
    # The user's runtime folder, never a shared temp folder; each level must be private, as the socket's is.
    folder = private_dir(Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "norvi-office")
    for part in parts:
        folder = private_dir(folder / part)
    if parts == ("renders",):
        renders = sorted(folder.glob("*.png"), key=lambda item: item.stat().st_mtime)
        for old in renders[:-50]:
            old.unlink(missing_ok=True)
    return folder


def filter_data(**values):
    return uno.Any("[]com.sun.star.beans.PropertyValue", tuple(pv(k, v) for k, v in values.items()))


def pdf_to_png(pdf, width, page=1):
    out = pdf.with_suffix("")
    subprocess.run(["pdftoppm", "-png", "-singlefile", "-f", str(page), "-l", str(page), "-scale-to-x", str(width),
                    "-scale-to-y", "-1", str(pdf), str(out)], check=True, timeout=60,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pdf.unlink(missing_ok=True)
    return out.with_suffix(".png")


def render(bridge, entry, args):
    width = int_arg(args, "width", 1000, 120, 2400)
    target = (args.get("target") or "").strip()
    folder = runtime_dir("renders")
    stamp = time.strftime("%H%M%S")
    model = entry.model
    if target.lower().startswith("chart:"):
        shape = chart.chart_shape(entry, target[6:])
        if shape is None:
            raise ToolError(f"No chart {target[6:]!r}.")
        out = folder / f"{entry.id}-chart-{stamp}.png"
        _export_shape(bridge, shape, out, width)
        return _image(out, f"Chart {target[6:]}")
    if entry.kind == "writer":
        match = re.fullmatch(r"(?:page:)?(\d+)", target) if target else None
        if match:
            page = int(match.group(1))
        else:
            try:
                page = model.getCurrentController().getViewCursor().getPage()
            except Exception:
                page = 1
        style = model.getStyleFamilies().getByName("PageStyles").getByName(
            writer.body(entry).paras[0].PageStyleName if writer.body(entry).paras else "Standard")
        height = int(width * style.Height / style.Width)
        out = folder / f"{entry.id}-page{page}-{stamp}.png"
        uno.invoke(model, "storeToURL", (out.as_uri(), (pv("FilterName", "writer_png_Export"),
                                                        pv("FilterData", filter_data(PixelWidth=width,
                                                                                     PixelHeight=height,
                                                                                     PageRange=str(page))))))
        return _image(out, f"Page {page} of {model.getCurrentController().getPropertyValue('PageCount')}")
    if entry.kind == "calc":
        sheet, rng, label = calc.resolve(entry, target or "used")
        rng = calc.clamp_to_used(sheet, rng)
        pdf = folder / f"{entry.id}-range-{stamp}.pdf"
        with quiet_page(model, sheet):
            uno.invoke(model, "storeToURL", (pdf.as_uri(), (pv("FilterName", "calc_pdf_Export"),
                                                            pv("FilterData", filter_data(Selection=rng)))))
        return _image(trim(pdf_to_png(pdf, width * 2)), f"{calc.label(model, rng)}")
    if entry.kind in ("impress", "draw"):
        number = None
        match = re.search(r"(\d+)", target)
        if match:
            number = int(match.group(1))
        index, page = draw.page_at(entry, number)
        out = folder / f"{entry.id}-slide{index + 1}-{stamp}.png"
        _export_shape(bridge, page, out, width, int(width * page.Height / page.Width))
        return _image(out, f"Slide {index + 1} of {model.getDrawPages().getCount()}")
    raise ToolError("Rendering supports Writer, Calc, Impress and Draw.")


@contextlib.contextmanager
def quiet_page(model, sheet):
    """Render a range without the sheet's print header and footer; leave no undo step or modified flag."""
    manager = model.getUndoManager()
    modified = model.isModified()
    style = None
    saved = None
    try:
        manager.lock()
        style = model.getStyleFamilies().getByName("PageStyles").getByName(sheet.PageStyle)
        saved = (style.HeaderIsOn, style.FooterIsOn)
        style.HeaderIsOn = False
        style.FooterIsOn = False
    except Exception:
        style = None
    try:
        yield
    finally:
        if style is not None and saved is not None:
            style.HeaderIsOn, style.FooterIsOn = saved
        try:
            manager.unlock()
        except Exception:
            pass
        model.setModified(modified)


def trim(path, pad=24):
    """Crop a rendered page to its content (when Pillow is available) so agents see the range, not paper."""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return path
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        box = ImageChops.difference(rgb, Image.new("RGB", rgb.size, (255, 255, 255))).getbbox()
        if box:
            left, top, right, bottom = box
            rgb.crop((max(0, left - pad), max(0, top - pad), min(rgb.width, right + pad),
                      min(rgb.height, bottom + pad))).save(path)
    return path


def _export_shape(bridge, source, out, width, height=None):
    ctx = bridge.ctx
    exporter = ctx.ServiceManager.createInstanceWithContext("com.sun.star.drawing.GraphicExportFilter", ctx)
    exporter.setSourceDocument(source)
    data = {"PixelWidth": width}
    if height:
        data["PixelHeight"] = height
    else:
        size = source.getSize()
        data["PixelHeight"] = max(1, int(width * size.Height / max(1, size.Width)))
    uno.invoke(exporter, "filter", ((pv("URL", out.as_uri()), pv("MediaType", "image/png"),
                                     pv("FilterData", filter_data(**data))),))


def _image(path, caption):
    data = path.read_bytes()
    return {"text": f"{caption}: {path}", "images": [{"mime": "image/png",
                                                      "data": base64.b64encode(data).decode("ascii")}],
            "path": str(path)}


# ---------------------------------------------------------------- save, undo, command, python, batch

FILTERS = {
    "writer": {"odt": "writer8", "docx": "MS Word 2007 XML", "doc": "MS Word 97", "pdf": "writer_pdf_Export",
               "rtf": "Rich Text Format", "txt": "Text (encoded)", "html": "HTML (StarWriter)", "md": "Markdown",
               "epub": "EPUB", "png": "writer_png_Export", "ott": "writer8_template"},
    "calc": {"ods": "calc8", "xlsx": "Calc MS Excel 2007 XML", "xls": "MS Excel 97",
             "csv": "Text - txt - csv (StarCalc)", "pdf": "calc_pdf_Export", "html": "HTML (StarCalc)",
             "png": "calc_png_Export", "ots": "calc8_template"},
    "impress": {"odp": "impress8", "pptx": "Impress MS PowerPoint 2007 XML", "ppt": "MS PowerPoint 97",
                "pdf": "impress_pdf_Export", "png": "impress_png_Export", "svg": "impress_svg_Export",
                "otp": "impress8_template"},
    "draw": {"odg": "draw8", "pdf": "draw_pdf_Export", "png": "draw_png_Export", "svg": "draw_svg_Export"},
}


def save(bridge, entry, args):
    model = entry.model
    action = args["action"]
    if action == "close":
        if model.isModified() and not bool_arg(args, "discard_changes"):
            raise ToolError("The document has unsaved changes. Save first, or pass discard_changes=true if the user "
                            "agreed to lose them.")
        model.setModified(False) if bool_arg(args, "discard_changes") else None
        title = model.getTitle()
        model.close(True)
        return {"text": f"Closed {title}."}
    if action == "save":
        if not model.hasLocation():
            raise ToolError("The document has never been saved; use action save_as with a path.")
        model.store()
        return {"text": f"Saved {system_path(model.getURL())}."}
    path = args.get("path")
    fmt = (args.get("format") or (Path(path).suffix[1:] if path else "")).lower()
    filters = FILTERS.get(entry.kind, {})
    if fmt not in filters:
        raise ToolError(f"Formats for {entry.kind}: {', '.join(filters)}.")
    if not path:
        base = Path(system_path(model.getURL()) or Path.home() / "Documents" / model.getTitle())
        path = str(base.with_suffix("." + fmt))
    target = Path(path).expanduser()
    if not target.is_absolute():
        origin = system_path(model.getURL())
        target = (Path(origin).parent if origin else Path.home()) / target
    if target.exists() and not bool_arg(args, "overwrite"):
        raise ToolError(f"{target} exists. Pass overwrite=true to replace it.")
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = [pv("FilterName", filters[fmt]), pv("Overwrite", True)]
    if args.get("pages") and fmt in ("pdf", "png"):
        descriptor.append(pv("FilterData", filter_data(PageRange=str(args["pages"]))))
    if action == "save_as":
        uno.invoke(model, "storeAsURL", (target.as_uri(), tuple(descriptor)))
        return {"text": f"Saved as {target}; the document now lives there."}
    uno.invoke(model, "storeToURL", (target.as_uri(), tuple(descriptor)))
    return {"text": f"Exported {fmt} to {target}.", "path": str(target)}


def undo(bridge, entry, args):
    manager = entry.model.getUndoManager()
    action = args["action"]
    if action == "history":
        undo_list = list(manager.getAllUndoActionTitles())[:15]
        redo_list = list(manager.getAllRedoActionTitles())[:15]
        return {"text": "Undo (newest first): " + (" | ".join(undo_list) or "nothing") +
                        "\nRedo: " + (" | ".join(redo_list) or "nothing")}
    steps = int_arg(args, "steps", 1, 1, 100)
    done = 0
    for _ in range(steps):
        if action == "undo" and manager.isUndoPossible():
            title = manager.getCurrentUndoActionTitle()
            manager.undo()
        elif action == "redo" and manager.isRedoPossible():
            title = manager.getCurrentRedoActionTitle()
            manager.redo()
        else:
            break
        done += 1
    entry.invalidate()
    return {"text": f"{action.capitalize()}: {done} step(s)." + (f" Last: {title}" if done else "")}


_catalog = {}


def command_catalog(bridge, entry):
    ctx = bridge.ctx
    smgr = ctx.ServiceManager
    module = smgr.createInstanceWithContext("com.sun.star.frame.ModuleManager", ctx).identify(entry.model)
    if module not in _catalog:
        commands = smgr.createInstanceWithContext("com.sun.star.frame.UICommandDescription", ctx).getByName(module)
        items = []
        for name in commands.getElementNames():
            try:
                info = {p.Name: p.Value for p in commands.getByName(name)}
            except Exception:
                continue
            label = (info.get("Label") or "").replace("~", "")
            tip = (info.get("TooltipLabel") or "").replace("~", "")
            items.append((name, label, tip))
        _catalog[module] = items
    return _catalog[module]


# Commands an agent may not dispatch, from a review of every command Office lists. Following a URL can reach
# any protocol handler, including the access commands; the rest run macros or scripts, send documents or run
# SQL, or change Office itself. office_open opens files. Commands Office does not list are refused too.
REFUSED_COMMANDS = {
    ".uno:Open", ".uno:OpenUrl", ".uno:OpenHyperlinkOnCursor", ".uno:OpenFromWriter", ".uno:OpenFromCalc",
    ".uno:OpenRemote", ".uno:ExecHyperlinks",
    ".uno:RunMacro", ".uno:RunBasic", ".uno:ChooseMacro", ".uno:MacroDialog", ".uno:MacroManager",
    ".uno:MacroOrganizer", ".uno:ScriptOrganizer", ".uno:BasicIDEAppear", ".uno:MacroRecorder", ".uno:LoadBasic",
    ".uno:CompileBasic", ".uno:SaveBasicAs", ".uno:ExecuteMacroField", ".uno:AssignMacro", ".uno:InsertScript",
    ".uno:TableEvents", ".uno:MacroSignature", ".uno:ExpandGlossary", ".uno:EditGlossary",
    ".uno:SendMail", ".uno:SendMailDocAsMS", ".uno:SendMailDocAsOOo", ".uno:SendMailDocAsPDF",
    ".uno:MailMergeEmailDocuments", ".uno:MailMergePrintDocuments", ".uno:MailMergeSaveDocuments",
    ".uno:MailMergeCreateDocuments", ".uno:SbaExecuteSql", ".uno:SbaNativeSql", ".uno:DBDirectSQL",
    ".uno:ExecuteReport",
    ".uno:AdditionsDialog", ".uno:ExtensionManager", ".uno:OptionsTreeDialog", ".uno:InsertObjectFloatingFrame",
}


def command(bridge, entry, args):
    if args.get("search"):
        words = [w for w in args["search"].lower().split() if w]
        hits = []
        for name, label, tip in command_catalog(bridge, entry):
            if name in REFUSED_COMMANDS:
                continue
            hay = f"{name} {label} {tip}".lower()
            if all(w in hay for w in words):
                hits.append((len(label) if label else 999, name, label))
        hits.sort()
        lines = [f"{name} — {label}" for _, name, label in hits[:40]]
        return {"text": f"{len(hits)} command(s) match {args['search']!r}\n" + "\n".join(lines)}
    name = args.get("command")
    if not name:
        raise ToolError("Give command (e.g. .uno:Bold) or search.")
    if not name.startswith(".uno:"):
        name = ".uno:" + name
    if name in REFUSED_COMMANDS or "?" in name:
        raise ToolError(f"{name} follows links, runs macros or scripts, sends documents or changes Office, so "
                        "agents cannot run it. Use office_open to open a file.", "refused_command")
    if script_url(args.get("args")):
        raise ToolError("Command arguments cannot carry macro, script or command URLs.", "refused_command")
    listed = {item: label for item, label, _ in command_catalog(bridge, entry)}
    if name not in listed:
        raise ToolError(f"{name} is not a command this document lists. Find one with office_command search=...",
                        "unknown_command")
    if not args.get("args") and listed[name].endswith("..."):
        raise ToolError(f"{name} opens a dialog ({listed[name]}) and would wait for the user. Pass its arguments "
                        "or use a dedicated tool.")
    frame = frame_of(entry)
    if frame is None:
        raise ToolError("The document has no window to run commands in.")
    arguments = tuple(pv(k, v) for k, v in (args.get("args") or {}).items())
    helper = bridge.ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", bridge.ctx)
    with editing(entry, name[5:], lock=False):
        result = helper.executeDispatch(frame, name, "", 0, arguments)
    state = getattr(result, "State", None)
    outcome = {0: "failed", 1: "succeeded", 2: "ran (no result reported)"}.get(state, "ran")
    return {"text": f"{name} {outcome}."}


def python(bridge, entry, args):
    if not bridge.access.allow_scripts:
        raise ToolError("The user has not allowed agent scripts. They can enable it in Office: Tools ▸ Add-ons ▸ "
                        "Agent Access ▸ Allow Agent Scripts. Use the dedicated tools meanwhile.", "scripts_disabled")
    code = args["code"]
    timeout = min(120.0, float(args.get("timeout") or 20))
    deadline = time.monotonic() + timeout
    scope = {"doc": entry.model, "model": entry.model, "ctx": bridge.ctx, "smgr": bridge.ctx.ServiceManager,
             "desktop": bridge.docs.desktop, "uno": uno, "pv": pv, "props": props, "result": None,
             "__name__": "norvi_agent_script"}
    output = io.StringIO()

    def tracer(frame, event, arg):
        if time.monotonic() > deadline:
            raise TimeoutError(f"The script ran longer than {timeout:g} s and was stopped.")
        return tracer

    try:
        compiled = compile(code, "<agent script>", "exec")
    except SyntaxError as error:
        raise ToolError(f"Syntax error: {error}") from error
    with editing(entry, "Script", lock=False):
        with contextlib.redirect_stdout(output):
            sys.settrace(tracer)
            try:
                exec(compiled, scope)
            except TimeoutError as error:
                raise ToolError(str(error), "timeout") from error
            except Exception as error:
                raise ToolError(f"{type(error).__name__}: {uno_message(error)}\n{output.getvalue()[-4000:]}") from error
            finally:
                sys.settrace(None)
    text = output.getvalue()
    if scope.get("result") is not None:
        text += ("\n" if text else "") + "result: " + repr(scope["result"])[:20000]
    return {"text": text[-40000:] or "(no output)"}


NOT_IN_BATCH = {"office_batch", "office_open", "office_status", "office_help"}
# Undo cannot take these back, so an atomic batch refuses them.
NOT_ATOMIC = {"office_save", "office_undo", "office_python", "office_command"}


def batch(bridge, entry, args):
    ops = args.get("ops") or []
    if not ops:
        raise ToolError("ops is empty.")
    if len(ops) > 200:
        raise ToolError("At most 200 ops per batch.")
    label = args.get("label") or f"{len(ops)} edits"
    atomic = bool_arg(args, "atomic")
    # Check every op, and the user's consent for every document, before anything changes. A batch that
    # waits for consent then starts from the beginning with nothing done twice.
    plan = []
    for i, op in enumerate(ops, 1):
        tool = op.get("tool") if isinstance(op, dict) else None
        sub = dict(op.get("args") or {}) if isinstance(op, dict) else {}
        if tool in NOT_IN_BATCH:
            raise ToolError(f"Op {i}: {tool} is not allowed inside a batch. Nothing ran.")
        if atomic and tool in NOT_ATOMIC:
            raise ToolError(f"Op {i}: {tool} cannot be undone, so it cannot be part of an atomic batch. Nothing ran.")
        takes_doc = "doc" in schemas.BY_NAME.get(tool, {}).get("inputSchema", {}).get("properties", {})
        if args.get("doc") and "doc" not in sub and takes_doc:
            sub["doc"] = args["doc"]
        try:
            validate(tool, sub)
            if schemas.needs_edit(tool, sub):
                refuse_script_urls(tool, sub)
            target = bridge.docs.resolve(sub.get("doc")) if takes_doc else entry
        except ToolError as error:
            raise ToolError(f"Op {i} ({tool}): {error} Nothing ran.", error.code) from error
        if atomic and target is not entry:
            raise ToolError(f"Op {i}: an atomic batch works on one document; this op targets {target.id}. "
                            "Nothing ran.")
        target.client = entry.client
        check_access(bridge, target, schemas.needs_edit(tool, sub), entry.client)
        plan.append((i, tool, sub, target))
    results = []
    failed = False
    before = undo_titles(entry)
    with editing(entry, label, lock=False):
        for i, tool, sub, target in plan:
            try:
                # Consent was settled above; if it changed meanwhile, stop here rather than start over.
                check_access(bridge, target, schemas.needs_edit(tool, sub), entry.client)
                result = HANDLERS[tool](bridge, target, sub)
                text = result.get("text") or str(result.get("data", ""))
                results.append(f"{i}. {tool}: {text[:600]}")
            except NeedConsent:
                results.append(f"{i}. {tool}: ERROR access to {target.id} changed during the batch")
                failed = True
                break
            except ToolError as error:
                results.append(f"{i}. {tool}: ERROR {error}")
                failed = True
                break
            except Exception as error:
                results.append(f"{i}. {tool}: ERROR {type(error).__name__}: {uno_message(error)}")
                failed = True
                break
    rolled_back = False
    if failed and atomic:
        after = undo_titles(entry)
        if after and after[0] == "Agent: " + label[:60] and after[1:len(before) + 1] == before[:len(after) - 1]:
            entry.model.getUndoManager().undo()
            rolled_back = True
    summary = f"Batch {label!r}: {len(results)} of {len(ops)} op(s) ran" + (", stopped at an error" if failed else "")
    if rolled_back:
        summary += "; rolled back (atomic)"
    elif failed and atomic:
        summary += "; could not roll back (the undo history changed), so check the document"
    return {"text": summary + "\n" + "\n".join(results)}


HANDLERS = {
    "doc_outline": outline, "doc_read": read, "doc_find": find, "doc_render": render, "doc_inspect": inspect,
    "writer_edit": lambda b, e, a: writer.edit(e, a),
    "writer_format": lambda b, e, a: writer.format_text(e, a),
    "writer_table": lambda b, e, a: writer.table_tool(e, a),
    "writer_insert": lambda b, e, a: writer.insert_object(e, a),
    "writer_page": lambda b, e, a: writer.page_tool(e, a),
    "calc_write": lambda b, e, a: calc.write(e, a),
    "calc_format": lambda b, e, a: calc.format_cells(e, a),
    "calc_sheet": lambda b, e, a: calc.sheet_tool(e, a),
    "chart": lambda b, e, a: chart.tool(e, a),
    "slides": lambda b, e, a: draw.slides_tool(e, a),
    "shapes": lambda b, e, a: draw.shapes_tool(e, a),
    "review": lambda b, e, a: review.tool(e, a),
    "styles": lambda b, e, a: styles.tool(e, a),
    "office_save": save, "office_undo": undo, "office_command": command, "office_python": python,
    "office_batch": batch,
}
