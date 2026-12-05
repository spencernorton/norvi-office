"""Office Settings' link to the running Office: its configuration, and commands sent to its windows.

Settings are read and written through Office's own configuration service, so a change is the change the
Options dialog would make, takes effect where Office applies it live, and is kept in the user's profile.
"""
import os
import threading

import uno
import unohelper
from com.sun.star.beans import PropertyValue
from com.sun.star.lang import XEventListener

import spec

OPTIONS_DIALOG = "/org.openoffice.Office.OptionsDialog/OptionsDialogGroups"
# Option pages that do not apply to a Norvi desktop, hidden by the presentation package (options_tidy.xcu).
TIDY_PAGES = {
    "ProductName": ("BasicIDEOptions",),
    "LoadSave": ("VBAProperties", "HTMLCompatibility"),
    "LanguageSettings": ("SearchingInJapanese", "AsianLayout", "ComplexTextLayout"),
    "Writer": ("BasicFontsAsian", "BasicFontsCTL", "MailMerge"),
}
TIDY_GROUPS = ("WriterWeb", "Base", "Internet")


class OfficeUnavailable(Exception):
    pass


def pv(name, value):
    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


class Gone(unohelper.Base, XEventListener):
    def __init__(self, callback):
        self.callback = callback

    def disposing(self, _event):
        callback, self.callback = self.callback, None
        if callback:
            callback()


class Office:
    def __init__(self, pipe):
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        try:
            self.ctx = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
        except Exception as error:
            raise OfficeUnavailable(str(getattr(error, "Message", error)) or type(error).__name__) from error
        manager = self.ctx.ServiceManager
        self.provider = manager.createInstanceWithContext("com.sun.star.configuration.ConfigurationProvider", self.ctx)
        self.desktop = manager.createInstanceWithContext("com.sun.star.frame.Desktop", self.ctx)
        self.helper = manager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", self.ctx)
        self.lock = threading.Lock()
        self.measures_metric = None

    def on_gone(self, callback):
        """Call back, on a bridge thread, when the connection to this Office ends: Office closed, restarted
        or failed."""
        local = uno.getComponentContext()
        factory = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.BridgeFactory", local)
        self.gone = Gone(callback)
        for bridge in factory.getExistingBridges():
            bridge.addEventListener(self.gone)

    def node(self, path, update=False):
        service = "com.sun.star.configuration.ConfigurationUpdateAccess" if update else \
            "com.sun.star.configuration.ConfigurationAccess"
        return self.provider.createInstanceWithArguments(service, (pv("nodepath", path),))

    def metric(self):
        """Whether this Office measures in metric. LibreOffice decides by its locale's measurement system: the
        locale set for number and date formats, or else the process locale (LC_ALL, LC_CTYPE, LANG)."""
        if self.measures_metric is None:
            tag = self.node("/org.openoffice.Setup/L10N").getPropertyValue("ooSetupSystemLocale") or next(
                (os.environ[name] for name in ("LC_ALL", "LC_CTYPE", "LANG") if os.environ.get(name)), "")
            language, _, rest = tag.split(".")[0].replace("_", "-").partition("-")
            locale = uno.createUnoStruct("com.sun.star.lang.Locale")
            if language in ("", "C", "POSIX"):
                language, rest = "en", "US"
            locale.Language, locale.Country = language, rest.split("-")[0]
            data = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.i18n.LocaleData2", self.ctx)
            self.measures_metric = data.getLocaleItem(locale).measurementSystem != "US"
        return self.measures_metric

    def prop(self, setting):
        """The property LibreOffice reads for a setting here (units differ in non-metric locales)."""
        return setting.nonmetric if setting.nonmetric and not self.metric() else setting.prop

    def read(self, setting):
        with self.lock:
            node = self.node(setting.node)
            value = node.getPropertyValue(self.prop(setting))
            for other in setting.also:
                value = value and node.getPropertyValue(other)
            return value

    def write(self, setting, value):
        """Store a value as the property's declared type, then commit it to the profile."""
        with self.lock:
            node = self.node(setting.node, update=True)
            for prop in (self.prop(setting), *setting.also):
                kind = node.getPropertySetInfo().getPropertyByName(prop).Type.typeName
                if kind in ("short", "long", "hyper"):
                    value = int(round(value))
                elif kind == "double":
                    value = float(value)
                uno.invoke(node, "setPropertyValue", (prop, uno.Any(kind, value)))
            node.commitChanges()
            if setting.key in spec.OPEN_WINDOWS:
                self.show_in_open_windows(setting, value)

    def show_in_open_windows(self, setting, value):
        """A display setting also changes in the windows already open, as the Options dialog would do."""
        writer = setting.node.startswith(spec.WRITER)
        service = "com.sun.star.text.TextDocument" if writer else "com.sun.star.sheet.SpreadsheetDocument"
        frames = self.desktop.getFrames()
        for index in range(frames.getCount()):
            try:
                controller = frames.getByIndex(index).getController()
                if controller is None or not controller.getModel().supportsService(service):
                    continue
                view = controller.getViewSettings() if writer else controller
                view.setPropertyValue(spec.OPEN_WINDOWS[setting.key], bool(value))
            except Exception:
                continue  # a window closing meanwhile, or one without this view setting

    def path(self, value):
        """A folder setting as a file URL: Office keeps some as variables, such as $(work)."""
        if not value or "$(" not in value:
            return value
        with self.lock:
            substitution = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.util.PathSubstitution",
                                                                             self.ctx)
            return substitution.substituteVariables(value, False)

    def frame(self):
        frame = self.desktop.getCurrentFrame()
        if frame is None:
            frames = self.desktop.getFrames()
            frame = frames.getByIndex(0) if frames.getCount() else None
        return frame

    def dispatch(self, url):
        """Send a command to the active Office window, as its own menus would. Dialogs it opens are modal in
        Office, so callers run this off the interface thread."""
        frame = self.frame()
        if frame is None:
            raise OfficeUnavailable("No Office window is open")
        frame.getContainerWindow().setFocus()
        self.helper.executeDispatch(frame, url, "", 0, ())

    def dialog_open(self):
        """Whether Office shows a window besides its documents' own, such as a question it is asking."""
        toolkit = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.awt.Toolkit", self.ctx)
        frames = self.desktop.getFrames()
        documents = [frames.getByIndex(index).getContainerWindow() for index in range(frames.getCount())]
        for index in range(toolkit.getTopWindowCount()):
            try:
                window = toolkit.getTopWindow(index)
                if window is not None and window.isVisible() and not any(window == own for own in documents):
                    return True
            except Exception:
                continue  # closing meanwhile
        return False

    def hidden(self, path):
        try:
            return bool(self.node(path).getPropertyValue("Hide"))
        except Exception:
            # Not configured at all: LibreOffice shows the page.
            return False

    def tidy(self):
        """Whether the LibreOffice options hide the pages that do not apply here."""
        with self.lock:
            return all(self.hidden(f"{OPTIONS_DIALOG}/{group}") for group in TIDY_GROUPS) and all(
                self.hidden(f"{OPTIONS_DIALOG}/{group}/Pages/{page}")
                for group, pages in TIDY_PAGES.items() for page in pages)

    def set_hidden(self, parent, name, hidden):
        """Hide or show one options group or page, adding its entry to the set when nothing configured it."""
        container = self.node(parent, update=True)
        if not container.hasByName(name):
            container.insertByName(name, container.createInstance())
        container.getByName(name).setPropertyValue("Hide", hidden)
        container.commitChanges()

    def set_tidy(self, hidden):
        with self.lock:
            for group in TIDY_GROUPS:
                self.set_hidden(OPTIONS_DIALOG, group, hidden)
            for group, pages in TIDY_PAGES.items():
                if not self.node(OPTIONS_DIALOG).hasByName(group):
                    if not hidden:
                        continue  # nothing hides its pages
                    self.set_hidden(OPTIONS_DIALOG, group, False)  # the group stays; only its pages go
                for page in pages:
                    self.set_hidden(f"{OPTIONS_DIALOG}/{group}/Pages", page, hidden)
