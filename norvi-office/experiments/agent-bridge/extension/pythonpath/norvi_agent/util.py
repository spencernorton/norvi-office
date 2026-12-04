"""Small helpers shared by every tool module: errors, UNO values, units and colours."""
import os
from pathlib import Path
import re
import stat

import uno
from com.sun.star.beans import PropertyValue


class ToolError(Exception):
    """A user-facing failure: the message goes back to the agent verbatim."""

    def __init__(self, message, code="invalid"):
        super().__init__(message)
        self.code = code


SCRIPT_URL = re.compile(r"^\s*(?:macro|vnd\.sun\.star\.script|dev\.norvi\.agent|\.uno|slot|service):", re.I)


# The same URLs found anywhere in text, as an HTML href, a Markdown link, a HYPERLINK formula or a property.
# Each scheme needs its URL shape, so prose such as "Service: call us" or "macro: record it" still passes.
SCRIPT_URL_ANYWHERE = re.compile(r"(?i)(?:vnd\.sun\.star\.script:|dev\.norvi\.agent:|macro:(?:/|[a-z_]\w*\.\w)"
                                 r"|(?<![\w.])\.uno:[a-z]|\bslot:\d|\bservice:[a-z][\w-]*(?:\.[\w-]+)+"
                                 r"|\b(?:java|vb)script:)")
def readings(text):
    """The text as an importer may read it: HTML entities, Markdown backslash escapes and percent-encoding
    decoded, and with the tabs and line breaks URL parsers drop dropped too. Spaces stay, so ordinary prose
    ("Slot: 5 pm", "Service: call us") never runs together into a URL."""
    import html
    from urllib.parse import unquote
    decoded = unquote(re.sub(r"\\(.)", r"\1", html.unescape(html.unescape(text))))
    return (text, decoded, re.sub(r"[\t\r\n\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", "", decoded))


def carries_script_url(value):
    """True when any string inside a value contains, in any reading, a URL that runs code or an Office command."""
    if isinstance(value, str):
        return any(SCRIPT_URL_ANYWHERE.search(reading) for reading in readings(value))
    if isinstance(value, dict):
        return any(carries_script_url(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(carries_script_url(item) for item in value)
    return False


# Attributes that bind code in HTML, including LibreOffice's own sdon… events and sdlibrary/sdmodule Basic.
EVENT_ATTRIBUTE = re.compile(r"(?i)^(?:on[a-z]+|sdon[a-z]+|sdevent[\w-]*|sdlibrary|sdmodule)$")
# A tag starts with < directly followed by a name that ends at a space, a slash, > or the end, as LibreOffice's
# HTML tokenizer reads it; "x < y" is not a tag.
TAG_START = re.compile(r"<([a-z][a-z0-9-]*)(?=[\s/>]|$)", re.I)
SPACE = " \t\r\n\f"


def tag_attributes(text):
    """(attribute names of every tag, whether every tag closed), read as a lenient HTML parser would: quoted
    values are skipped, so words inside them never count as attributes. One forward pass: each character is read
    once, and the next tag is looked for only after the end of this one.

    A tag or quoted value still open at the end is reported, not guessed at: LibreOffice's importer rewinds an
    unterminated tag and parses what it held, so the caller refuses such content rather than follow it."""
    size = len(text)
    names = []
    position = 0
    while position < size:
        start = TAG_START.search(text, position)
        if start is None:
            break
        i = start.end()
        while i < size and text[i] != ">":
            if text[i] in SPACE or text[i] in "/=":
                i += 1
                continue
            if text[i] in "\"'":
                end = text.find(text[i], i + 1)
                if end < 0:
                    return names, False
                i = end + 1
                continue
            j = i
            while j < size and text[j] not in SPACE and text[j] not in "/>=\"'":
                j += 1
            names.append(text[i:j])
            i = j
            while i < size and text[i] in SPACE:
                i += 1
            if i < size and text[i] == "=":
                i += 1
                while i < size and text[i] in SPACE:
                    i += 1
                if i < size and text[i] in "\"'":
                    end = text.find(text[i], i + 1)
                    if end < 0:
                        return names, False
                    i = end + 1
                else:
                    while i < size and text[i] not in SPACE and text[i] != ">":
                        i += 1
        if i >= size:
            return names, False
        position = i + 1
    return names, True


def carries_html_code(text):
    """True when HTML, or HTML inside Markdown, has a script element or an event attribute on a real tag.
    Plain text such as "onboarding=done" is not a tag. Markdown is read whole: telling code from raw HTML would
    mean re-implementing the importer's parser, and a mismatch is a way through. A code example that shows such
    a tag is refused too; it can be written escaped (&lt;script&gt;)."""
    from html.parser import HTMLParser

    if not isinstance(text, str):
        return False
    names, closed = tag_attributes(text)
    if not closed or re.search(r"(?i)<\s*script\b", text) or any(EVENT_ATTRIBUTE.match(name) for name in names):
        return True

    class Tags(HTMLParser):
        found = False

        def handle_starttag(self, tag, attrs):
            if tag == "script" or any(EVENT_ATTRIBUTE.match(name or "") for name, _ in attrs):
                self.found = True

        handle_startendtag = handle_starttag

    parser = Tags(convert_charrefs=True)
    try:
        parser.feed(text)
        parser.close()
    except Exception:
        return True
    return parser.found


def script_url(value):
    """True when a value (or anything inside it) is a URL that runs code or an Office command."""
    if isinstance(value, str):
        return bool(SCRIPT_URL.match(value))
    if isinstance(value, dict):
        return any(script_url(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(script_url(item) for item in value)
    return False


def private_dir(folder):
    """The folder, created if needed, only when it is the user's own, closed to everyone else and not a link."""
    folder = Path(folder)
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ToolError(f"{folder} must be a private folder of yours (mode 0700, not a link).", "unsafe_folder")
    return folder


def pv(name, value):
    prop = PropertyValue()
    prop.Name = name
    prop.Value = value
    return prop


def props(**values):
    return tuple(pv(name, value) for name, value in values.items())


def enum(type_name, value):
    return uno.Enum(type_name, value)


def const(name):
    return uno.getConstantByName(name)


def struct(type_name, **fields):
    value = uno.createUnoStruct(type_name)
    for key, item in fields.items():
        setattr(value, key, item)
    return value


def uno_message(error):
    message = getattr(error, "Message", None) or str(error)
    return message.strip() or type(error).__name__


# ---------------------------------------------------------------- lengths

UNITS = {"mm": 100.0, "cm": 1000.0, "in": 2540.0, "inch": 2540.0, "pt": 2540.0 / 72, "px": 2540.0 / 96,
         "": 100.0}
LENGTH_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*(mm|cm|in|inch|pt|px)?\s*$", re.I)


def length(value, default_unit="mm"):
    """A length in 1/100 mm from a number (default unit) or a string with a unit."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ToolError("A length must be a number or a string such as 12mm.")
    if isinstance(value, (int, float)):
        return int(round(value * UNITS[default_unit]))
    match = LENGTH_RE.match(str(value))
    if not match:
        raise ToolError(f"Cannot read the length {value!r}. Use millimetres or a unit: 12mm, 2.5cm, 1in, 18pt.")
    unit = (match.group(2) or default_unit).lower()
    return int(round(float(match.group(1)) * UNITS[unit]))


def mm(hundredths):
    return round(hundredths / 100.0, 1)


def describe_length(hundredths):
    return f"{hundredths / 1000.0:.1f}cm"


# ---------------------------------------------------------------- colours

CSS = {
    "black": 0x000000, "white": 0xFFFFFF, "gray": 0x808080, "grey": 0x808080, "silver": 0xC0C0C0,
    "red": 0xFF0000, "maroon": 0x800000, "orange": 0xFFA500, "yellow": 0xFFFF00, "olive": 0x808000,
    "lime": 0x00FF00, "green": 0x008000, "teal": 0x008080, "aqua": 0x00FFFF, "cyan": 0x00FFFF,
    "blue": 0x0000FF, "navy": 0x000080, "purple": 0x800080, "fuchsia": 0xFF00FF, "magenta": 0xFF00FF,
    "pink": 0xFFC0CB, "brown": 0xA52A2A, "gold": 0xFFD700, "indigo": 0x4B0082, "violet": 0xEE82EE,
    "slategray": 0x708090, "slategrey": 0x708090, "darkgray": 0xA9A9A9, "lightgray": 0xD3D3D3,
    "lightgrey": 0xD3D3D3, "whitesmoke": 0xF5F5F5, "gainsboro": 0xDCDCDC, "crimson": 0xDC143C,
    "coral": 0xFF7F50, "tomato": 0xFF6347, "salmon": 0xFA8072, "khaki": 0xF0E68C, "beige": 0xF5F5DC,
    "ivory": 0xFFFFF0, "lavender": 0xE6E6FA, "plum": 0xDDA0DD, "orchid": 0xDA70D6, "tan": 0xD2B48C,
    "chocolate": 0xD2691E, "sienna": 0xA0522D, "skyblue": 0x87CEEB, "steelblue": 0x4682B4,
    "royalblue": 0x4169E1, "dodgerblue": 0x1E90FF, "cornflowerblue": 0x6495ED, "midnightblue": 0x191970,
    "darkblue": 0x00008B, "seagreen": 0x2E8B57, "forestgreen": 0x228B22, "darkgreen": 0x006400,
    "mintcream": 0xF5FFFA, "turquoise": 0x40E0D0, "darkred": 0x8B0000, "firebrick": 0xB22222,
    "darkorange": 0xFF8C00, "goldenrod": 0xDAA520, "rebeccapurple": 0x663399, "darkslategray": 0x2F4F4F,
}
# The Norvi document palette (accent1 = Norvi lavender). Charts and presets share it.
ACCENTS = [0x6E5BD6, 0x1F9E89, 0xE58A2B, 0x3B7DD8, 0xD64A6B, 0x7A9A3A]
HEX_RE = re.compile(r"^#?([0-9a-f]{3}|[0-9a-f]{6})$", re.I)
RGB_RE = re.compile(r"^rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$", re.I)


def color(value):
    """An RGB int (or -1 for none) from #hex, rgb(), CSS names, accentN or none."""
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("none", "transparent", "auto", "automatic"):
        return -1
    if text in CSS:
        return CSS[text]
    if text.startswith("accent") and text[6:].isdigit() and 1 <= int(text[6:]) <= len(ACCENTS):
        return ACCENTS[int(text[6:]) - 1]
    match = HEX_RE.match(text)
    if match:
        digits = match.group(1)
        if len(digits) == 3:
            digits = "".join(c * 2 for c in digits)
        return int(digits, 16)
    match = RGB_RE.match(text)
    if match:
        r, g, b = (min(255, int(x)) for x in match.groups())
        return (r << 16) | (g << 8) | b
    raise ToolError(f"Cannot read the colour {value!r}. Use #RRGGBB, a CSS name, accent1..accent6 or none.")


def hex_color(value):
    if value is None or value < 0:
        return "none"
    return f"#{value & 0xFFFFFF:06X}"


# ---------------------------------------------------------------- values

def plain(value, depth=0):
    """Convert a UNO value into JSON-friendly data for doc_inspect."""
    if depth > 3:
        return "…"
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, uno.Enum):
        return value.value
    if isinstance(value, uno.Char):
        return value.value
    if isinstance(value, uno.ByteSequence):
        return f"<{len(value.value)} bytes>"
    if isinstance(value, (tuple, list)):
        items = [plain(item, depth + 1) for item in value[:20]]
        if len(value) > 20:
            items.append(f"… {len(value) - 20} more")
        return items
    type_name = getattr(value, "typeName", None)
    if type_name:  # a UNO struct
        fields = {}
        for name in dir(value):
            if name.startswith("_") or name in ("typeName", "value"):
                continue
            try:
                item = getattr(value, name)
            except Exception:
                continue
            if callable(item):
                continue
            fields[name] = plain(item, depth + 1)
        return fields
    if hasattr(value, "getImplementationName"):
        try:
            return f"<{value.getImplementationName()}>"
        except Exception:
            return "<object>"
    return repr(value)[:200]


def clip(text, limit):
    if limit and len(text) > limit:
        return text[:limit] + f"\n… [truncated: {len(text) - limit} more characters; narrow the target or raise max_chars]"
    return text


def bool_arg(args, key, default=False):
    value = args.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in ("true", "yes", "1", "on")
    return bool(value)


def int_arg(args, key, default=None, minimum=None, maximum=None):
    value = args.get(key, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ToolError(f"{key} must be a whole number.")
    try:
        number = int(value)
    except ValueError as error:
        raise ToolError(f"{key} must be a whole number.") from error
    if minimum is not None and number < minimum or maximum is not None and number > maximum:
        raise ToolError(f"{key} must be between {minimum} and {maximum}.")
    return number


def column_index(letters):
    """0-based column index from letters (A -> 0) or a 1-based number."""
    if isinstance(letters, int):
        return letters - 1
    text = str(letters).strip().upper()
    if text.isdigit():
        return int(text) - 1
    if not re.fullmatch(r"[A-Z]{1,3}", text):
        raise ToolError(f"Not a column: {letters!r}")
    index = 0
    for char in text:
        index = index * 26 + (ord(char) - 64)
    return index - 1


def column_name(index):
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


NUMERIC = {"float", "double", "byte", "short", "unsigned short", "long", "unsigned long", "hyper"}


def set_typed(obj, name, value):
    """setPropertyValue with numbers sent as the property's declared UNO type.

    Chart2 objects keep a Python float as a double; a CharHeight or CharWeight stored that way makes
    LibreOffice 26.2.7's xlsx and pptx export fail (IOException 0xc10).
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            info = obj.getPropertySetInfo()
            if info.hasPropertyByName(name):
                type_name = info.getPropertyByName(name).Type.typeName
                if type_name in NUMERIC:
                    number = float(value) if type_name in ("float", "double") else int(round(value))
                    uno.invoke(obj, "setPropertyValue", (name, uno.Any(type_name, number)))
                    return
        except Exception:
            pass
    obj.setPropertyValue(name, value)
