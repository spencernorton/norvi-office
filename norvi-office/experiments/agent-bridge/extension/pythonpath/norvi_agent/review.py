"""Comments and tracked changes."""
from .docs import editing
from .util import ToolError, struct

ANNOTATION = "com.sun.star.text.textfield.Annotation"


def _writer_comments(model):
    found = []
    fields = model.getTextFields().createEnumeration()
    while fields.hasMoreElements():
        field = fields.nextElement()
        if field.supportsService(ANNOTATION):
            found.append(field)
    return found


def _when(value):
    try:
        return f"{value.Year:04d}-{value.Month:02d}-{value.Day:02d} {value.Hours:02d}:{value.Minutes:02d}"
    except Exception:
        return ""


def _now():
    import time
    now = time.localtime()
    return struct("com.sun.star.util.DateTime", Year=now.tm_year, Month=now.tm_mon, Day=now.tm_mday,
                  Hours=now.tm_hour, Minutes=now.tm_min, Seconds=now.tm_sec, NanoSeconds=0, IsUTC=False)


def _comment_id(field, index):
    try:
        return field.Name or str(index)
    except Exception:
        return str(index)


def _find_comment(model, ident):
    comments = _writer_comments(model)
    for i, field in enumerate(comments, 1):
        if str(ident) in (_comment_id(field, i), str(i)):
            return field
    raise ToolError(f"No comment {ident!r}. review action=comments lists them.")


def tool(entry, args):
    model = entry.model
    action = args["action"]
    author = args.get("author") or entry.client or "Agent"
    if action in ("track_on", "track_off"):
        with editing(entry, "Track changes", lock=False):
            model.RecordChanges = action == "track_on"
        return {"text": f"Change tracking {'on' if action == 'track_on' else 'off'}."}
    if entry.kind == "writer":
        return _writer(entry, args, action, author)
    if entry.kind == "calc":
        return _calc(entry, args, action, author)
    if entry.kind in ("impress", "draw"):
        return _slides(entry, args, action, author)
    raise ToolError("Review tools need Writer, Calc, Impress or Draw.")


def _writer(entry, args, action, author):
    from .writer import para_index, resolve
    model = entry.model
    if action == "comments":
        lines = []
        for i, field in enumerate(_writer_comments(model), 1):
            anchor = field.getAnchor()
            where = para_index(entry, anchor)
            state = " (resolved)" if getattr(field, "Resolved", False) else ""
            parent = f" ↳ reply to {field.ParentName}" if getattr(field, "ParentName", "") else ""
            lines.append(f"- id {_comment_id(field, i)} · {field.Author} · {_when(field.DateTimeValue)}"
                         f"{state}{parent} · on p:{where} {anchor.getString()[:50]!r}: {field.Content}")
        return {"text": f"{len(lines)} comment(s)\n" + "\n".join(lines)}
    if action == "changes":
        lines = []
        try:
            redlines = model.getRedlines().createEnumeration()
        except Exception:
            redlines = None
        i = 0
        while redlines is not None and redlines.hasMoreElements():
            red = redlines.nextElement()
            i += 1
            try:
                start, end = red.RedlineStart, red.RedlineEnd
                cursor = start.getText().createTextCursorByRange(start)
                cursor.gotoRange(end, True)
                text = cursor.getString()
                where = para_index(entry, start)
            except Exception:
                text, where = "", None
            note = f" · {red.RedlineComment}" if red.RedlineComment else ""
            lines.append(f"- id {i} · {red.RedlineType} · {red.RedlineAuthor}{note} · {_when(red.RedlineDateTime)}"
                         f" · p:{where} {text[:80]!r}")
        return {"text": f"{i} tracked change(s); recording is {'on' if model.RecordChanges else 'off'}\n" +
                        "\n".join(lines)}
    with editing(entry, "Review " + action, lock=False):
        if action == "comment":
            t = resolve(entry, args.get("target"), "sel")
            rng = t.range
            if rng is None:
                raise ToolError("Target text for the comment (p:N, find:…, sel).")
            field = model.createInstance(ANNOTATION)
            field.Author = author
            field.Content = args.get("text") or ""
            field.DateTimeValue = _now()
            holder = rng.getText()
            cursor = holder.createTextCursorByRange(rng)
            holder.insertTextContent(cursor, field, bool(cursor.getString()))
            return {"text": f"Comment added on {t.label} (id {field.Name})."}
        if action == "reply":
            parent = _find_comment(model, args.get("id"))
            field = model.createInstance(ANNOTATION)
            field.Author = author
            field.Content = args.get("text") or ""
            field.DateTimeValue = _now()
            try:
                field.ParentName = parent.Name
            except Exception:
                pass
            anchor = parent.getAnchor()
            anchor.getText().insertTextContent(anchor.getEnd(), field, False)
            return {"text": f"Replied to comment {args.get('id')}."}
        if action == "resolve":
            field = _find_comment(model, args.get("id"))
            field.Resolved = True
            return {"text": f"Resolved comment {args.get('id')}."}
        if action == "delete_comment":
            field = _find_comment(model, args.get("id"))
            field.getAnchor().getText().removeTextContent(field)
            return {"text": f"Deleted comment {args.get('id')}."}
        if action in ("accept_all", "reject_all"):
            _dispatch(entry, ".uno:AcceptAllTrackedChanges" if action == "accept_all" else
                      ".uno:RejectAllTrackedChanges")
            return {"text": f"{'Accepted' if action == 'accept_all' else 'Rejected'} all tracked changes."}
        if action in ("accept", "reject"):
            ident = int(args.get("id") or 0)
            redlines = model.getRedlines().createEnumeration()
            i = 0
            while redlines.hasMoreElements():
                red = redlines.nextElement()
                i += 1
                if i == ident:
                    controller = model.getCurrentController()
                    try:
                        start = red.RedlineStart
                        cursor = start.getText().createTextCursorByRange(start)
                        cursor.gotoRange(red.RedlineEnd, True)
                        controller.select(cursor)
                    except Exception:
                        controller.select(red)
                    _dispatch(entry, ".uno:AcceptTrackedChange" if action == "accept" else ".uno:RejectTrackedChange")
                    return {"text": f"{action.capitalize()}ed change {ident}."}
            raise ToolError(f"No tracked change {ident}. review action=changes lists them.")
    raise ToolError(f"Unknown review action {action!r}.")


def _dispatch(entry, command):
    ctx = entry.ctx
    helper = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", ctx)
    helper.executeDispatch(entry.model.getCurrentController().getFrame(), command, "", 0, ())


def _calc(entry, args, action, author):
    from .calc import quote_sheet, resolve
    from .util import column_name
    model = entry.model
    if action == "comments":
        lines = []
        for name in model.Sheets.getElementNames():
            notes = model.Sheets.getByName(name).getAnnotations()
            for i in range(notes.getCount()):
                note = notes.getByIndex(i)
                a = note.getPosition()
                lines.append(f"- {quote_sheet(name)}!{column_name(a.Column)}{a.Row + 1} · {note.getAuthor()} · "
                             f"{note.getString()}")
        return {"text": f"{len(lines)} comment(s)\n" + "\n".join(lines)}
    if action == "changes":
        return {"text": "Calc change tracking: use track_on/track_off; accept_all/reject_all apply to all changes."}
    with editing(entry, "Review " + action, lock=False):
        if action == "comment":
            sheet, rng, text = resolve(entry, args.get("target"), "sel")
            address = rng.getCellByPosition(0, 0).getCellAddress()
            sheet.getAnnotations().insertNew(address, args.get("text") or "")
            return {"text": f"Comment added on {text}."}
        if action == "delete_comment":
            sheet, rng, text = resolve(entry, args.get("target") or args.get("id"), "sel")
            notes = sheet.getAnnotations()
            address = rng.getCellByPosition(0, 0).getCellAddress()
            for i in range(notes.getCount()):
                position = notes.getByIndex(i).getPosition()
                if (position.Column, position.Row) == (address.Column, address.Row):
                    notes.removeByIndex(i)
                    return {"text": f"Deleted the comment on {text}."}
            raise ToolError(f"No comment on {text}.")
        if action in ("accept_all", "reject_all"):
            _dispatch(entry, ".uno:AcceptAllChanges" if action == "accept_all" else ".uno:RejectAllChanges")
            return {"text": "Done."}
    raise ToolError("Calc review supports comments, comment, delete_comment, track_on/off, accept_all, reject_all.")


def _slides(entry, args, action, author):
    from .draw import resolve
    model = entry.model
    if action == "comments":
        lines = []
        pages = model.getDrawPages()
        for p in range(pages.getCount()):
            items = pages.getByIndex(p).createAnnotationEnumeration()
            k = 0
            while items.hasMoreElements():
                note = items.nextElement()
                k += 1
                lines.append(f"- slide:{p + 1} #{k} · {note.Author} · {note.TextRange.getString()}")
        return {"text": f"{len(lines)} comment(s)\n" + "\n".join(lines)}
    with editing(entry, "Review " + action, lock=False):
        if action == "comment":
            index, page, shape, _ = resolve(entry, args.get("target"))
            note = page.createAndInsertAnnotation()
            note.Author = author
            note.TextRange.setString(args.get("text") or "")
            if shape is not None:
                p = shape.getPosition()
                note.Position = struct("com.sun.star.geometry.RealPoint2D", X=p.X / 100.0, Y=p.Y / 100.0)
            return {"text": f"Comment added on slide {index + 1}."}
        if action == "delete_comment":
            index, page, _, _ = resolve(entry, args.get("target"))
            items = page.createAnnotationEnumeration()
            k = 0
            wanted = int(args.get("id") or 1)
            while items.hasMoreElements():
                note = items.nextElement()
                k += 1
                if k == wanted:
                    page.removeAnnotation(note)
                    return {"text": f"Deleted comment {wanted} on slide {index + 1}."}
            raise ToolError("No such comment.")
    raise ToolError("Impress review supports comments, comment and delete_comment.")
