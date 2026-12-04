"""Norvi Office ribbon commands (dev.norvi.ribbon:…): Writer's style buttons and Get more.

A style button applies its style through Writer's own command (.uno:StyleApply), so undo, the
Styles deck and recorded macros see the ordinary command. Writer's built-in style commands never
tell a ribbon button which style the cursor is in, so this dispatch does: it follows the document's
paragraph and character style status and tells each button whether its style is the current one.

Registered as the UNO service `dev.norvi.design.RibbonCommands` (ProtocolHandler.xcu).
"""
import uno
import unohelper
from com.sun.star.beans import PropertyValue
from com.sun.star.frame import FeatureStateEvent, XDispatch, XDispatchProvider, XStatusListener
from com.sun.star.lang import XInitialization

PROTOCOL = "dev.norvi.ribbon:"
IMPLEMENTATION = "dev.norvi.design.RibbonCommands"

# Command path -> (programmatic style name, style family). The programmatic names are the same in
# every interface language; Writer shows translated names for some of them.
STYLES = {
    "BodyText": ("Text body", "ParagraphStyles"),
    "Heading1": ("Heading 1", "ParagraphStyles"),
    "Heading2": ("Heading 2", "ParagraphStyles"),
    "Heading3": ("Heading 3", "ParagraphStyles"),
    "Heading4": ("Heading 4", "ParagraphStyles"),
    "Title": ("Title", "ParagraphStyles"),
    "Subtitle": ("Subtitle", "ParagraphStyles"),
    "Quote": ("Quotations", "ParagraphStyles"),
    "Code": ("Preformatted Text", "ParagraphStyles"),
    "Caption": ("Caption", "ParagraphStyles"),
    "Default": ("Standard", "ParagraphStyles"),
    "Emphasis": ("Emphasis", "CharacterStyles"),
    "Strong": ("Strong Emphasis", "CharacterStyles"),
}
# Applying "Standard" in the character family removes a character style (Writer's "No Character Style").
NO_CHARACTER_STYLE = "Standard"
GET_EXTENSIONS = "GetExtensions"
EXTENSIONS_SITE = "https://extensions.libreoffice.org/"
# Writer's status feeds: the paragraph style (with its programmatic name), the character style, and
# whether styles can be applied here at all (not in a read-only document, for example).
PARAGRAPH, CHARACTER, APPLY = ".uno:ParaStyle", ".uno:CharStyle", ".uno:StyleApply"


def command(url):
    """The command path of a dev.norvi.ribbon: URL, or None for anything else."""
    if not url.startswith(PROTOCOL):
        return None
    path = url[len(PROTOCOL):].split("?", 1)[0].split("#", 1)[0]
    return path if path in STYLES or path == GET_EXTENSIONS else None


def pv(name, value):
    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


def parse(ctx, text):
    url = uno.createUnoStruct("com.sun.star.util.URL")
    url.Complete = text
    transformer = ctx.ServiceManager.createInstanceWithContext("com.sun.star.util.URLTransformer", ctx)
    return transformer.parseStrict(url)[1]


def template(state):
    """(programmatic name, display name) from a frame.status.Template state; (None, None) when mixed."""
    if state is None or not hasattr(state, "StyleName"):
        return None, None
    return (getattr(state, "StyleNameIdentifier", "") or None), (state.StyleName or None)


class StyleWatch(unohelper.Base, XStatusListener):
    """One per window: Writer's style status, fanned out to that window's style buttons."""

    def __init__(self, ctx, frame, source):
        self.ctx = ctx
        self.frame = frame
        self.source = source
        self.listeners = []   # [listener, url, path, last state sent]
        self.bound = []       # (dispatch, url) of Writer's feeds
        self.enabled = False
        self.paragraph = (None, None)
        self.character = (None, None)
        self.names = {}       # programmatic name -> display name, per family

    def add(self, listener, url, path):
        entry = [listener, url, path, None]
        self.listeners.append(entry)
        if not self.bound:
            self.bind()   # Writer answers at once with the current state.
        if any(item is entry for item in self.listeners):
            self.send(entry)

    def remove(self, listener, url):
        self.listeners = [entry for entry in self.listeners
                          if not (entry[0] == listener and entry[1].Complete == url.Complete)]
        if not self.listeners:
            self.unbind()

    def bind(self):
        # Writer answers each subscription at once, and a button that went away is dropped while it answers.
        # Then the watch stops: it is either bound to every feed or to none, so the next button binds again.
        for feed in (APPLY, PARAGRAPH, CHARACTER):
            if not self.listeners:
                break
            url = parse(self.ctx, feed)
            try:
                dispatch = self.frame.queryDispatch(url, "", 0)
            except Exception:
                dispatch = None
            if dispatch is not None:
                self.bound.append((dispatch, url))
                dispatch.addStatusListener(self, url)
        if not self.listeners:
            self.unbind()

    def unbind(self):
        bound, self.bound = self.bound, []
        for dispatch, url in bound:
            try:
                dispatch.removeStatusListener(self, url)
            except Exception:
                pass

    def display_name(self, name, family):
        key = (family, name)
        if key not in self.names:
            try:
                styles = self.frame.getController().getModel().getStyleFamilies().getByName(family)
                self.names[key] = styles.getByName(name).DisplayName
            except Exception:
                self.names[key] = name
        return self.names[key]

    def current(self, path):
        name, family = STYLES[path]
        programmatic, display = self.paragraph if family == "ParagraphStyles" else self.character
        if programmatic:
            return programmatic == name
        return display is not None and display == self.display_name(name, family)

    def state(self, path):
        return self.enabled, self.current(path)

    def send(self, entry):
        listener, url, path, last = entry
        state = self.state(path)
        if state == last:
            return
        event = FeatureStateEvent()
        event.FeatureURL = url
        event.Source = self.source
        event.IsEnabled = state[0]
        event.Requery = False
        event.State = state[1]   # A bool: the ribbon shows the button pressed.
        try:
            listener.statusChanged(event)
            entry[3] = state
        except Exception:
            # A closed window's button: forget it, and stop following Writer when no button is left.
            self.listeners = [other for other in self.listeners if other is not entry]
            if not self.listeners:
                self.unbind()

    def statusChanged(self, event):
        feed = event.FeatureURL.Complete
        if feed == APPLY:
            self.enabled = bool(event.IsEnabled)
        elif feed == PARAGRAPH:
            self.paragraph = template(event.State) if event.IsEnabled else (None, None)
        elif feed == CHARACTER:
            self.character = template(event.State) if event.IsEnabled else (None, None)
        else:
            return
        for entry in list(self.listeners):
            self.send(entry)

    def disposing(self, event):
        # The document behind a feed went away (a reload, or the window closing). Let go of the others too,
        # so the next button binds all three again rather than following part of Writer's state.
        if any(dispatch == event.Source for dispatch, _ in self.bound):
            self.bound = [(dispatch, url) for dispatch, url in self.bound if dispatch != event.Source]
            self.unbind()


class RibbonCommands(unohelper.Base, XInitialization, XDispatchProvider, XDispatch):
    def __init__(self, ctx):
        self.ctx = ctx
        self.frame = None
        self.watch = None

    def initialize(self, arguments):
        if arguments:
            self.frame = arguments[0]

    def queryDispatch(self, url, _target, _flags):
        return self if command(url.Complete) else None

    def queryDispatches(self, requests):
        return tuple(self.queryDispatch(r.FeatureURL, r.FrameName, r.SearchFlags) for r in requests)

    def dispatch(self, url, _arguments):
        path = command(url.Complete)
        if path == GET_EXTENSIONS:
            self.open_extensions_site()
        elif path in STYLES and self.frame is not None:
            self.apply(path)

    def apply(self, path):
        name, family = STYLES[path]
        # A character style that is already applied comes off again, as Bold and Italic do.
        if family == "CharacterStyles" and self.watch is not None and self.watch.current(path):
            name = NO_CHARACTER_STYLE
        helper = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", self.ctx)
        helper.executeDispatch(self.frame, APPLY, "", 0, (pv("Style", name), pv("FamilyName", family)))

    def extensions_site(self):
        try:
            provider = self.ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.configuration.ConfigurationProvider", self.ctx)
            node = provider.createInstanceWithArguments(
                "com.sun.star.configuration.ConfigurationAccess",
                (pv("nodepath", "/org.openoffice.Office.ExtensionManager/ExtensionRepositories"),))
            link = node.WebsiteLink
        except Exception:
            link = ""
        # Only a web page: the setting is user-editable, and this opens it with the desktop's handler.
        return link if link.startswith("https://") else EXTENSIONS_SITE

    def installation_allowed(self):
        try:
            provider = self.ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.configuration.ConfigurationProvider", self.ctx)
            node = provider.createInstanceWithArguments(
                "com.sun.star.configuration.ConfigurationAccess",
                (pv("nodepath", "/org.openoffice.Office.ExtensionManager/ExtensionSecurity"),))
            return not node.DisableExtensionInstallation
        except Exception:
            return True

    def open_extensions_site(self):
        if not self.installation_allowed():
            return
        shell = self.ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.system.SystemShellExecute", self.ctx)
        shell.execute(self.extensions_site(), "", 1)   # URIS_ONLY

    def addStatusListener(self, listener, url):
        path = command(url.Complete)
        if path in STYLES and self.frame is not None:
            if self.watch is None:
                self.watch = StyleWatch(self.ctx, self.frame, self)
            self.watch.add(listener, url, path)
        elif path == GET_EXTENSIONS:
            event = FeatureStateEvent()
            event.FeatureURL = url
            event.Source = self
            event.IsEnabled = self.installation_allowed()
            event.Requery = False
            listener.statusChanged(event)

    def removeStatusListener(self, listener, url):
        if self.watch is not None and command(url.Complete) in STYLES:
            self.watch.remove(listener, url)


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(RibbonCommands, IMPLEMENTATION, ("com.sun.star.frame.ProtocolHandler",))
