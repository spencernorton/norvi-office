"""Office Settings: Norvi Office's settings window, opened by the header's gear.

Built like Helios Settings, with GTK 4 and libadwaita: a sidebar of sections, plain-language rows, and search
across every setting. Each row reads and writes the configuration LibreOffice itself uses (spec.py), so changes
apply as they are made, and LibreOffice's own options stay one row away.

Usage: app.py [--pipe NAME] [--page SECTION]   (--values FILE renders saved values instead of a running Office)
Without --pipe it opens the settings of the Office the desktop launcher started.
"""
import argparse
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import threading
import time
from urllib.parse import unquote, urlsplit

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import agents  # noqa: E402
import spec  # noqa: E402

APP_ID = "dev.norvi.OfficeSettings"
RESTART_NOTE = "Takes effect after Office restarts"
UNNAMED = "None is set yet, so they show “Unknown Author”."
HOME = pwd.getpwuid(os.getuid()).pw_dir
STATE_HOME = Path(os.environ.get("XDG_STATE_HOME") or Path(HOME, ".local/state"))
STATE = STATE_HOME / "norvi-office/settings.json"
RUNNING = STATE_HOME / "norvi-office/desktop/running.json"
# The launcher the desktop integration installs; its path stays the same across updates.
LAUNCHER = Path(HOME, ".local/bin/norvi-office")
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME") or Path(HOME, ".config")) / "autostart/norvi-office-ready.desktop"
READY_ENTRY = f"""[Desktop Entry]
Type=Application
Name=Office, ready in the background
Exec="{LAUNCHER}" --ready
TryExec={LAUNCHER}
NoDisplay=true
X-GNOME-Autostart-Delay=10
"""
# Office Settings opens over a document. Desktop glass blurs only the wallpaper, so a see-through window
# would show the document's text sharp under every row: this window stays opaque, like a dialog sheet. It
# outranks a desktop stylesheet that makes windows glass, so the provider sits one step above the user's.
CSS = b"""
window.norvi-office-settings.background { background-color: @window_bg_color; }
.norvi-found { background-color: alpha(@accent_bg_color, 0.22); transition: background-color 900ms ease-out; }
"""


class Snapshot:
    """Values from a file instead of a running Office, for previews, renders and tests. Nothing is changed:
    not Office, not the desktop, not an agent's configuration. Changes are only recorded."""

    def __init__(self, path):
        data = json.loads(Path(path).read_text())
        self.values = data.get("values", {})
        self.paths = data.get("paths", {})
        self.agent_status = data.get("agents")
        self.tidy_state = data.get("tidy", True)
        self.writes, self.commands = [], []

    def read(self, setting):
        return self.values.get(setting.key)

    def write(self, setting, value):
        self.values[setting.key] = value
        self.writes.append((setting.key, value))

    def path(self, value):
        return self.paths.get(value, value)

    def dispatch(self, url):
        """Recorded; an agent access command also changes the preview's state, as if Office got a Yes."""
        self.commands.append(url)
        status = self.agent_status
        if status is None or not url.startswith("dev.norvi.agent:"):
            return
        command = url.split(":", 1)[1]
        modes = {"AgentModeAsk": "ask", "AgentModeAll": "allow", "AgentModeOff": "off"}
        if command in modes:
            status["mode"] = modes[command]
        elif command == "AgentScripts":
            status["scripts"] = not status.get("scripts")
        elif command.startswith("grant?"):
            query = dict(part.split("=", 1) for part in command[6:].split("&"))
            levels = {"edit": "edit", "read": "read", "revoke": "ask"}
            status["documents"] = [[ident, kind, title, levels.get(query.get("level"), level)
                                    if ident == query.get("doc") else level]
                                   for ident, kind, title, level in status.get("documents", [])]

    def dialog_open(self):
        return False

    def tidy(self):
        return self.tidy_state

    def set_tidy(self, hidden):
        self.tidy_state = hidden


def motion_extension():
    """The desktop extension behind smooth motion, named as its own metadata names it; None without it."""
    try:
        return json.loads((HERE.parent / "motion/metadata.json").read_text())["uuid"]
    except (OSError, ValueError, KeyError):
        return None


def run_async(work, done):
    """Run Office work off the interface thread, then report back on it."""
    def worker():
        try:
            result, error = work(), None
        except Exception as caught:  # shown to the user as a toast
            result, error = None, caught
        GLib.idle_add(done, result, error)
    threading.Thread(target=worker, daemon=True).start()


def message(error):
    return str(getattr(error, "Message", "") or error) or type(error).__name__


def folder_label(value):
    if not value:
        return "Not set"
    if value.startswith("file://"):
        path = unquote(urlsplit(value).path)
        return "~" + path[len(HOME):] if path == HOME or path.startswith(HOME + "/") else path
    return value


def running_pipe():
    """The private pipe of the Office the desktop launcher started, if one is recorded."""
    try:
        return json.loads(RUNNING.read_text()).get("pipe")
    except (OSError, ValueError, AttributeError):
        return None


def remembered_page():
    try:
        return json.loads(STATE.read_text()).get("page")
    except (OSError, ValueError, AttributeError):
        return None


def remember_page(page):
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"page": page}) + "\n")
    except OSError:
        pass


class SettingsWindow(Adw.ApplicationWindow):
    def __init__(self, app, office, first=None):
        super().__init__(application=app, title="Office Settings")
        self.add_css_class("norvi-office-settings")
        self.set_default_size(1120, 800)
        self.set_size_request(500, 360)  # narrower, the choices on the right are cut to a letter
        self.office = office
        self.preview = isinstance(office, Snapshot)
        self.rows = []      # (category, group, setting, row), in display order, for search
        self.later = set()  # keys of settings that apply after Office restarts
        self.by_key = {}
        self.values = {}
        self.groups = {}
        self.agent_rows = {}
        self.updating_agents = False
        self.toasts = Adw.ToastOverlay()

        self.stack = Adw.ViewStack()
        for category in spec.CATEGORIES:
            page = Adw.PreferencesPage()
            if category.description:
                page.set_description(category.description)
            for group in category.groups:
                page.add(self.build_group(category, group))
            self.stack.add_titled_with_icon(page, category.key, category.title, category.icon)
        self.bind_requirements()
        self.show_unnamed()
        self.results = Adw.PreferencesPage()
        self.results_group = None
        self.content = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.content.add_named(self.stack, "categories")
        self.content.add_named(self.results, "results")
        self.toasts.set_child(self.content)

        self.search = Gtk.SearchEntry(placeholder_text="Search settings", margin_start=12, margin_end=12,
                                      margin_bottom=6)
        self.search.connect("search-changed", self.on_search)
        self.search.connect("activate", self.on_search_activate)
        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sidebar_box.append(self.search)
        switcher = Adw.ViewSwitcherSidebar(stack=self.stack, vexpand=True)
        switcher.connect("activated", self.on_switcher)
        sidebar_box.append(switcher)
        sidebar_view = Adw.ToolbarView(content=sidebar_box)
        sidebar_view.add_top_bar(Adw.HeaderBar())
        sidebar = Adw.NavigationPage(title="Office Settings", child=sidebar_view)

        content_view = Adw.ToolbarView(content=self.toasts)
        content_view.add_top_bar(Adw.HeaderBar())
        self.content_page = Adw.NavigationPage(title="General", child=content_view)
        self.split = Adw.NavigationSplitView(sidebar=sidebar, content=self.content_page, min_sidebar_width=230,
                                             max_sidebar_width=280)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640sp"))
        narrow.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(narrow)
        self.set_content(self.split)

        self.stack.connect("notify::visible-child-name", self.on_category)
        keys = {category.key for category in spec.CATEGORIES}
        first = first if first in keys else remembered_page()
        if first in keys:
            self.stack.set_visible_child_name(first)
        self.on_category()
        self.connect("notify::is-active", self.on_active)
        self.search.set_key_capture_widget(self)
        shortcuts = Gtk.ShortcutController(scope=Gtk.ShortcutScope.GLOBAL)
        for trigger, callback in (("<Control>f", lambda *_: self.search.grab_focus() or True),
                                  ("<Control>w", lambda *_: self.close() or True)):
            shortcuts.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                                action=Gtk.CallbackAction.new(callback)))
        self.add_controller(shortcuts)
        self.refresh_agents()

    # ------------------------------------------------------------------ building

    def build_group(self, category, group):
        box = Adw.PreferencesGroup(title=group.title)
        if group.description:
            box.set_description(group.description)
        self.groups[(category.key, group.title)] = box
        for setting in group.settings:
            if setting.restart or category.restart:
                self.later.add(setting.key)
            if setting.kind in ("agent_documents", "agent_clients"):
                self.agent_rows[setting.kind] = box
                continue
            row = self.build_row(setting)
            if row is None:
                continue
            row.set_use_markup(False)  # labels such as "Printing & PDF" are plain text
            box.add(row)
            self.rows.append((category, group, setting, row))
            self.by_key[setting.key] = row
        return box

    def build_row(self, setting):
        builder = getattr(self, "row_" + setting.kind, None)
        return builder(setting) if builder else None

    def subtitle(self, setting, note=""):
        scope = f"For {setting.scope}" if setting.scope else ""
        return " · ".join(part for part in (note or setting.subtitle, scope, RESTART_NOTE if setting.restart else "")
                          if part)

    def read(self, setting):
        try:
            value = self.office.read(setting)
        except Exception:
            value = None
        self.values[setting.key] = value
        return value

    def readable(self, row, ok):
        row.norvi_readable = ok
        row.set_sensitive(ok)

    def row_switch(self, setting):
        row = Adw.SwitchRow(title=setting.label, subtitle=self.subtitle(setting))
        value = self.read(setting)
        self.readable(row, value is not None)
        row.set_active(bool(value) != setting.invert)
        row.connect("notify::active", lambda r, _p: self.store(setting, r.get_active() != setting.invert))
        return row

    def row_choice(self, setting):
        options = [tuple(option) + ("",) * (3 - len(option)) for option in setting.options]
        value = self.read(setting)
        if value is None and setting.unset_value is not None:
            value = setting.unset_value
        if value is None:
            options.insert(0, (None, setting.unset or "Not set", ""))
        elif value not in [option[0] for option in options]:
            options.insert(0, (value, f"Other ({value})", ""))
        row = Adw.ComboRow(title=setting.label, use_subtitle=False)
        row.set_model(Gtk.StringList.new([label for _, label, _ in options]))
        row.set_selected([option[0] for option in options].index(value))
        row.set_subtitle(self.subtitle(setting, options[row.get_selected()][2]))

        def changed(r, _p):
            chosen, _label, note = options[r.get_selected()]
            r.set_subtitle(self.subtitle(setting, note))
            if chosen is not None:
                self.store(setting, chosen)
        row.connect("notify::selected", changed)
        return row

    def row_number(self, setting):
        value = self.read(setting)
        row = Adw.SpinRow.new_with_range(setting.lo, setting.hi, setting.step)
        row.set_title(setting.label)
        row.set_subtitle(" · ".join(part for part in (setting.unit, self.subtitle(setting)) if part))
        row.set_digits(setting.digits)
        self.readable(row, value is not None)
        if value is not None:
            row.set_value(value / setting.scale)
        row.connect("notify::value", lambda r, _p: self.store(setting, r.get_value() * setting.scale))
        return row

    def row_text(self, setting):
        row = Adw.EntryRow(title=setting.label, show_apply_button=True)
        row.set_text(self.read(setting) or "")
        if setting.subtitle:
            row.set_tooltip_text(setting.subtitle)

        def apply(r):
            if self.store(setting, r.get_text()):
                self.values[setting.key] = r.get_text()
                self.show_unnamed()
        row.connect("apply", apply)
        return row

    def resolve(self, value):
        try:
            return self.office.path(value)
        except Exception:
            return value

    def row_folder(self, setting):
        state = {"uri": self.resolve(self.read(setting))}
        row = Adw.ActionRow(title=setting.label)

        def show():
            row.set_subtitle(" · ".join(part for part in (setting.subtitle, folder_label(state["uri"])) if part))
        show()

        def chosen(dialog, result):
            try:
                picked = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if picked is not None and self.store(setting, picked.get_uri()):
                state["uri"] = picked.get_uri()
                show()

        def choose(_button):
            dialog = Gtk.FileDialog(title=setting.label, modal=True)
            if state["uri"] and state["uri"].startswith("file://"):
                dialog.set_initial_folder(Gio.File.new_for_uri(state["uri"]))
            dialog.select_folder(self, None, chosen)
        button = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Choose a folder")
        button.add_css_class("flat")
        button.connect("clicked", choose)
        row.add_suffix(button)
        row.set_activatable_widget(button)
        return row

    def row_action(self, setting):
        row = Adw.ActionRow(title=setting.label, subtitle=" · ".join(
            part for part in (setting.subtitle, "Opens in Office") if part), activatable=True)
        row.add_suffix(Gtk.Image.new_from_icon_name("adw-external-link-symbolic"))
        row.connect("activated", lambda _r: self.hand_over(setting.command))
        return row

    def row_motion(self, setting):
        row = Adw.SwitchRow(title=setting.label, subtitle=setting.subtitle)
        self.readable(row, motion_extension() is not None)
        row.set_active(self.motion_enabled())
        row.connect("notify::active", lambda r, _p: self.set_motion(r.get_active()))
        return row

    def row_ready(self, setting):
        row = Adw.SwitchRow(title=setting.label, subtitle=setting.subtitle)
        self.readable(row, LAUNCHER.is_file())
        row.set_active(AUTOSTART.is_file())
        row.connect("notify::active", lambda r, _p: self.set_ready(r.get_active()))
        return row

    def row_tidy(self, setting):
        row = Adw.SwitchRow(title=setting.label, subtitle=setting.subtitle)
        try:
            row.set_active(self.office.tidy())
            self.readable(row, True)
        except Exception:
            self.readable(row, False)
        row.connect("notify::active", lambda r, _p: self.guard(lambda: self.office.set_tidy(r.get_active())))
        return row

    def row_agent_mode(self, setting):
        row = Adw.ActionRow(title=setting.label)
        toggles = Adw.ToggleGroup(valign=Gtk.Align.CENTER, can_shrink=False)
        for name, label in (("ask", "Ask first"), ("allow", "All documents"), ("off", "Off")):
            toggles.add(Adw.Toggle(name=name, label=label))
        row.add_suffix(toggles)
        self.agent_rows["mode"] = toggles
        self.agent_rows["mode_row"] = row
        toggles.connect("notify::active-name", self.on_agent_mode)
        return row

    def row_agent_scripts(self, setting):
        row = Adw.SwitchRow(title=setting.label, subtitle=setting.subtitle)
        self.agent_rows["scripts"] = row
        row.connect("notify::active", self.on_agent_scripts)
        return row

    def bind_requirements(self):
        """A setting that only applies while another is on (or off) is dimmed otherwise."""
        for _category, _group, setting, row in self.rows:
            source = self.by_key.get(setting.requires.lstrip("!")) if setting.requires else None
            if source is None:
                continue
            wanted = not setting.requires.startswith("!")

            def update(*_args, row=row, source=source, wanted=wanted):
                row.set_sensitive(getattr(row, "norvi_readable", True) and source.get_active() == wanted)
            source.connect("notify::active", update)
            update()

    def show_unnamed(self):
        you = self.groups.get(("general", "You"))
        if you is None:
            return
        named = any(self.values.get(key) for key in ("given_name", "surname"))
        base = next(group.description for category in spec.CATEGORIES for group in category.groups
                    if category.key == "general" and group.title == "You")
        you.set_description(base if named else f"{base} {UNNAMED}")

    # ------------------------------------------------------------------ changes

    def guard(self, work):
        try:
            work()
            return True
        except Exception as error:
            self.toast(f"Could not change it: {message(error)}")
            return False

    def store(self, setting, value):
        stored = self.guard(lambda: self.office.write(setting, value))
        if stored:
            self.values[setting.key] = value
            if setting.key in self.later:
                self.toast(f"{setting.label}: {RESTART_NOTE.lower()}")
        return stored

    def toast(self, text):
        toast = Adw.Toast(title=text, timeout=4)
        toast.set_use_markup(False)
        self.toasts.add_toast(toast)

    def command(self, url, then=None):
        """A command Office carries out without a dialog of its own."""
        def done(_result, error):
            if error is not None:
                self.toast(f"Office did not do it: {message(error)}")
            if then:
                then()
        run_async(lambda: self.office.dispatch(url), done)

    def hand_over(self, url):
        """Open one of Office's own dialogs. Office opens it over its window, so this window closes first: it
        would otherwise cover the dialog. The gear reopens Office Settings on the same section."""
        if self.preview:
            self.toast("Preview: this opens one of Office's own dialogs")
            return
        self.set_visible(False)

        def done(_result, error):
            if error is not None:
                self.present()
                self.toast(f"Office did not open it: {message(error)}")
            else:
                self.close()
        run_async(lambda: self.office.dispatch(url), done)

    def ask_in_office(self, url):
        """Raising agent access asks in Office. Step aside while Office asks, then come back with the answer."""
        if self.preview:
            self.toast("Preview: Office asks you first; this shows the change as if you said Yes")
            self.command(url, then=self.refresh_agents)
            return
        self.set_visible(False)

        def wait():
            self.office.dispatch(url)
            until = time.monotonic() + 600
            while time.monotonic() < until and self.office.dialog_open():
                time.sleep(0.4)

        def done(_result, error):
            self.present()
            if error is not None:
                self.toast(f"Office did not do it: {message(error)}")
            self.refresh_agents()
        run_async(wait, done)

    def motion_enabled(self):
        try:
            shell, uuid = Gio.Settings.new("org.gnome.shell"), motion_extension()
            return uuid in shell.get_strv("enabled-extensions") and uuid not in shell.get_strv("disabled-extensions")
        except Exception:
            return False

    def set_motion(self, active):
        if self.preview:
            self.toast("Preview: the desktop's motion setting was not changed")
            return
        try:
            subprocess.run(["gnome-extensions", "enable" if active else "disable", motion_extension()],
                           check=True, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            self.toast("The desktop did not accept the motion setting")

    def set_ready(self, active):
        if self.preview:
            self.toast("Preview: the login setting was not changed")
            return
        try:
            if active:
                AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
                AUTOSTART.write_text(READY_ENTRY)
            else:
                AUTOSTART.unlink(missing_ok=True)
        except OSError as error:
            self.toast(f"The login setting was not changed: {error.strerror}")

    # ------------------------------------------------------------------ agents

    def agent_status(self):
        if isinstance(self.office, Snapshot):
            return self.office.agent_status
        return agents.status()

    def refresh_agents(self):
        run_async(self.agent_status, lambda status, _error: self.show_agents(status))

    def show_agents(self, status):
        self.updating_agents = True
        try:
            self.agent_status_seen = status
            mode, row = self.agent_rows.get("mode"), self.agent_rows.get("mode_row")
            if mode is not None:
                row.set_sensitive(status is not None)
                if status:
                    mode.set_active_name(agents.switch_position(status))
                    row.set_subtitle("All documents are allowed until Office closes"
                                     if status.get("all_documents_session") else
                                     {"ask": "Agents ask before working in each document",
                                      "allow": "Agents work in every open document without asking",
                                      "off": "Agents cannot work in any document"}.get(status["mode"], ""))
                else:
                    row.set_subtitle("The agent bridge is not running in this Office")
            scripts = self.agent_rows.get("scripts")
            if scripts is not None:
                scripts.set_sensitive(status is not None)
                scripts.set_active(bool(status and status.get("scripts")))
            self.show_documents(status)
            self.show_clients()
        finally:
            self.updating_agents = False

    def replace_rows(self, box, rows):
        for old in getattr(box, "norvi_rows", []):
            box.remove(old)
        box.norvi_rows = rows
        for row in rows:
            box.add(row)

    def show_documents(self, status):
        box = self.agent_rows.get("agent_documents")
        if box is None:
            return
        documents = (status or {}).get("documents", [])
        states = {"edit": "Can edit", "read": "Can read", "ask": "Asks first", "off": "Off", "deny": "Denied"}
        choices = (("edit", "Allow editing"), ("read", "Read only"), ("revoke", "Stop"))
        rows = []
        if not documents:
            empty = Adw.ActionRow(title="No documents are open" if status else "Not available", sensitive=False)
            rows.append(empty)
        for ident, kind, title, level in documents:
            row = Adw.ComboRow(title=title, subtitle=kind.capitalize(), use_subtitle=False)
            row.set_use_markup(False)
            row.set_model(Gtk.StringList.new([states.get(level, level)] + [label for _, label in choices]))
            row.set_selected(0)

            def picked(r, _p, document=ident):
                index = r.get_selected()
                if index > 0 and not self.updating_agents:
                    level = choices[index - 1][0]
                    if level == r.norvi_level:
                        self.refresh_agents()  # already so: nothing to ask
                    elif agents.grant_asks(level):
                        self.ask_in_office(agents.grant_command(document, level))
                    else:
                        self.command(agents.grant_command(document, level), then=self.refresh_agents)
            row.norvi_level = level
            row.connect("notify::selected", picked)
            rows.append(row)
        self.replace_rows(box, rows)

    def show_clients(self):
        box = self.agent_rows.get("agent_clients")
        if box is None:
            return
        rows = []
        for client, name, description in agents.CLIENTS:
            row = Adw.ActionRow(title=name, subtitle=description)
            if agents.registered(client):
                done = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
                done.append(Gtk.Label(label="Set up", css_classes=["dim-label"]))
                done.append(Gtk.Image.new_from_icon_name("object-select-symbolic"))
                row.add_suffix(done)
            elif agents.installed(client):
                button = Gtk.Button(label="Set up", valign=Gtk.Align.CENTER,
                                    tooltip_text=f"Add Norvi Office to {name}'s tools")
                button.connect("clicked", lambda _b, c=client: self.register(c))
                row.add_suffix(button)
            else:
                row.add_suffix(Gtk.Label(label="Not installed", css_classes=["dim-label"]))
            rows.append(row)
        self.replace_rows(box, rows)

    def register(self, client):
        if self.preview:
            self.toast("Preview: nothing was set up")
            return

        def done(result, error):
            self.toast(message(error) if error else (result.splitlines()[-1] if result else "Set up"))
            self.show_clients()
        run_async(lambda: agents.register(client), done)

    def on_agent_mode(self, toggles, _p):
        if self.updating_agents:
            return
        wanted = toggles.get_active_name()
        seen = getattr(self, "agent_status_seen", None)
        current = agents.switch_position(seen) if seen else None
        if wanted == current:
            return
        url = agents.mode_command(wanted)
        if agents.mode_asks(wanted, current):
            self.ask_in_office(url)
        else:
            self.command(url, then=self.refresh_agents)

    def on_agent_scripts(self, row, _p):
        if self.updating_agents:
            return
        if row.get_active():
            self.ask_in_office("dev.norvi.agent:AgentScripts")
        else:
            self.command("dev.norvi.agent:AgentScripts", then=self.refresh_agents)

    # ------------------------------------------------------------------ navigation

    def on_switcher(self, *_):
        self.search.set_text("")
        self.split.set_show_content(True)

    def on_category(self, *_):
        page = self.stack.get_page(self.stack.get_visible_child())
        self.content_page.set_title(page.get_title() if page else "Office Settings")
        if not self.preview:
            remember_page(self.stack.get_visible_child_name())

    def on_active(self, *_):
        if self.is_active():
            self.refresh_agents()

    def matches(self, query):
        rows = {setting.key: row for _category, _group, setting, row in self.rows}
        return [(category, group, setting, rows[setting.key]) for category, group, setting in
                spec.search(query, [(category, group, setting) for category, group, setting, _row in self.rows])]

    def on_search(self, entry):
        query = entry.get_text().strip().lower()
        if not query:
            self.content.set_visible_child_name("categories")
            self.on_category()
            return
        if self.results_group is not None:
            self.results.remove(self.results_group)
        self.results_group = Adw.PreferencesGroup()
        found = self.matches(query)
        for category, group, setting, row in found:
            result = Adw.ActionRow(use_markup=False, activatable=True)  # plain text before any is set
            result.set_title(setting.label)
            result.set_subtitle(f"{category.title} ▸ {group.title}")
            result.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            result.connect("activated", lambda _r, c=category, w=row: self.reveal(c, w))
            self.results_group.add(result)
        self.results_group.set_title(f"{len(found)} matching setting{'s' if len(found) != 1 else ''}"
                                     if found else "No settings match")
        self.results.add(self.results_group)
        self.results.scroll_to_top()
        self.content.set_visible_child_name("results")
        self.content_page.set_title("Search")
        self.first_result = found[0] if found else None

    def on_search_activate(self, _entry):
        if getattr(self, "first_result", None):
            category, _group, _setting, row = self.first_result
            self.reveal(category, row)

    def reveal(self, category, row):
        self.search.set_text("")
        self.stack.set_visible_child_name(category.key)
        self.split.set_show_content(True)

        def focus():
            row.grab_focus()
            row.add_css_class("norvi-found")
            GLib.timeout_add(1600, lambda: row.remove_css_class("norvi-found") or False)
            return False
        GLib.idle_add(focus)


class App(Adw.Application):
    def office_gone(self):
        for window in self.get_windows():
            window.destroy()
        self.quit()
        return False

    def __init__(self, args):
        # A preview runs on its own: as one application with the real window, either could open the other.
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE if args.values
                         else Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.args = args

    def do_startup(self):
        Adw.Application.do_startup(self)
        display = Gdk.Display.get_default()
        Gtk.IconTheme.get_for_display(display).add_search_path(str(HERE / "icons"))
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS, -1)
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window()
        if window is not None:
            window.present()
            return
        if self.args.values:
            window = SettingsWindow(self, Snapshot(self.args.values), self.args.page)
            window.set_title("Office Settings (preview)")
            window.present()
            return
        else:
            from office import Office, OfficeUnavailable
            try:
                pipe = self.args.pipe or running_pipe()
                if not pipe:
                    raise OfficeUnavailable("no Office was started from the desktop")
                office = Office(pipe)
                # Settings belong to this Office: when it closes or restarts, the window goes too, and the
                # gear opens a fresh one connected to the new Office.
                office.on_gone(lambda: GLib.idle_add(self.office_gone))
            except OfficeUnavailable as error:
                holder = Adw.ApplicationWindow(application=self, title="Office Settings")
                dialog = Adw.AlertDialog(heading="Office is not running",
                                         body=f"Open Office, then use its settings button. ({error})")
                dialog.add_response("close", "Close")
                dialog.connect("response", lambda *_: self.quit())
                holder.present()
                dialog.present(holder)
                return
        SettingsWindow(self, office, self.args.page).present()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--pipe", help="the private pipe of the Office to configure")
    source.add_argument("--values", help="render saved values instead of a running Office")
    parser.add_argument("--page", help="section to open")
    args = parser.parse_args(argv)
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Office Settings")
    return App(args).run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
