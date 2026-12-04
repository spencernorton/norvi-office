"""The user's side of access: a bar at the top of the document asks once; another shows who is editing."""
import uno

from .util import ToolError

ASK = "dev.norvi.agent.ask"
ACTIVE = "dev.norvi.agent.active"
INFO, SUCCESS, WARNING = 0, 1, 2


def pair(label, url):
    return uno.createUnoStruct("com.sun.star.beans.StringPair", label, url)


class Consent:
    def __init__(self, bridge):
        self.bridge = bridge
        self.announced = set()

    @staticmethod
    def controller(entry):
        controller = entry.model.getCurrentController()
        if controller is None or not hasattr(controller, "appendInfobar"):
            raise ToolError("Office cannot ask the user about this document (it has no window). The user can "
                            "allow agents for all documents in Tools ▸ Add-ons ▸ Agent Access.", "consent_unavailable")
        return controller

    def url(self, doc, level):
        # The session key proves the click came from this bar, not from a link in a document.
        return f"dev.norvi.agent:grant?doc={doc}&level={level}&key={self.bridge.key}"

    def ask(self, entry, client, edit):
        controller = self.controller(entry)
        doc = entry.id
        buttons = (pair("Allow", self.url(doc, "edit")),
                   pair("Read only", self.url(doc, "read")),
                   pair("Allow all documents", self.url(doc, "all")),
                   pair("Deny", self.url(doc, "deny")))
        # One line: LibreOffice draws an infobar's secondary text as a dark box under GTK dark themes.
        primary = f"{client} wants to {'edit' if edit else 'read'} this document." + (
            " Ctrl+Z undoes each step." if edit else "")
        try:
            if controller.hasInfobar(ASK):
                controller.updateInfobar(ASK, primary, "", INFO)
                return
            controller.appendInfobar(ASK, primary, "", INFO, buttons, True)
        except Exception as error:
            raise ToolError("Office could not show the access request. Allow agents from Tools ▸ Add-ons ▸ Agent "
                            "Access instead.", "consent_unavailable") from error

    def decided(self, entry, level):
        if entry is None:
            return
        try:
            controller = entry.model.getCurrentController()
            if controller.hasInfobar(ASK):
                controller.removeInfobar(ASK)
            if level in ("edit", "all"):
                self.show_active(entry, "Agents can edit this document" if level == "edit"
                                 else "Agents can edit open documents this session")
            elif level == "read":
                self.show_active(entry, "Agents can read this document")
            elif level in ("revoke", "deny"):
                if controller.hasInfobar(ACTIVE):
                    controller.removeInfobar(ACTIVE)
                self.announced.discard(entry.id)
        except Exception:
            pass

    def show_active(self, entry, text):
        controller = entry.model.getCurrentController()
        stop = (pair("Stop", self.url(entry.id, "revoke")),)
        text = text + ". Ctrl+Z undoes each of their steps."
        if controller.hasInfobar(ACTIVE):
            controller.updateInfobar(ACTIVE, text, "", SUCCESS)
        else:
            controller.appendInfobar(ACTIVE, text, "", SUCCESS, stop, True)
        self.announced.add(entry.id)

    def working(self, entry, client):
        if entry.id in self.announced:
            return
        try:
            self.show_active(entry, f"{client} is editing this document")
        except Exception:
            pass
