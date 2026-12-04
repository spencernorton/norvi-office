"""Writer's style buttons, the Extensions tab and the commands behind them, without a running Office.

The live behaviour (a click applies the style, the button shows the cursor's style, the access switch shows
its state and still asks before raising access) is qualified by scripts/qualify_ribbon_commands.py on the
installed candidate and by the agent bridge's qualify.py.
"""
from hashlib import sha256
import importlib.util
from io import BytesIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "norvi-office/experiments/native-header"
PACK = ROOT / "norvi-office/experiments/design-pack"
BRIDGE = ROOT / "norvi-office/experiments/agent-bridge/extension"
try:
    import uno
    HAVE_UNO = True
except ImportError:
    uno = None
    HAVE_UNO = False


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ribbon = load("ribbon_under_test", HEADER / "calc_ribbon.py")
samples = load("samples_under_test", HEADER / "style_samples.py")
MODULE_FILES = {module: ribbon.SOURCE.parents[2] / module / "ui/notebookbar.ui" for module in ribbon.MODULES}
PINNED = all(path.is_file() and sha256(path.read_bytes()).hexdigest() == ribbon.MODULES[module]["hash"]
             for module, path in MODULE_FILES.items()) and ribbon.SOURCE.is_file() and \
    sha256(ribbon.SOURCE.read_bytes()).hexdigest() == ribbon.SOURCE_HASH


def objects(tree, **match):
    return [node for node in tree.iter("object") if all(node.get(key) == value for key, value in match.items())]


def props(node):
    return {item.get("name").replace("-", "_"): item.text for item in node.findall("property")}


def actions(node):
    return [props(item).get("action_name") for item in node.iter("object") if props(item).get("action_name")]


def classes(node):
    return [item.get("name") for item in node.findall("style/class")]


@unittest.skipUnless(PINNED, "the pinned official notebookbar layouts are required")
class RibbonLayoutTests(unittest.TestCase):
    def setUp(self):
        self.trees = {module: ET.fromstring(ribbon.module_ribbon(module)) for module in ribbon.MODULES}
        self.trees["scalc"] = ET.fromstring(ribbon.ribbon({"GTK_THEME": "Yaru-purple-dark"}, native=True))

    def test_writer_style_buttons_replace_the_fixed_preview(self):
        tree = self.trees["swriter"]
        self.assertNotIn(".uno:StylesPreview", actions(tree))
        section = objects(tree, id="Home-Section-NorviStyles")[0]
        gallery = objects(section, id="NorviStyleGallery")[0]
        self.assertEqual(gallery.get("class"), "sfxlo-PriorityHBox")
        # The Home tab folds whole groups by position and would measure an uninitialised priority box at full
        # width: the gallery asks for the Styles menu's width only and expands into the rest.
        self.assertEqual(props(gallery).get("width_request"), str(ribbon.STYLES_BUTTON_WIDTH))
        self.assertEqual(props(gallery).get("hexpand"), "True")
        home = objects(tree, id="Home")[0]
        last = home.findall("child")[-1]
        self.assertIs(last.find("object"), section)
        self.assertEqual(last.find("packing/property[@name='expand']").text, "True")
        pairs = [child.find("object") for child in gallery.findall("child")][:-1]
        self.assertEqual([actions(pair) for pair in pairs],
                         [["dev.norvi.ribbon:" + path for path in pair] for pair in ribbon.STYLE_PAIRS])
        # The first pair stays longest; the Styles menu has no priority, so it never folds.
        self.assertEqual([classes(pair) for pair in pairs],
                         [[f"priority-{6 - index}"] for index in range(6)])
        button = gallery.findall("child")[-1].find("object")
        self.assertEqual(button.get("id"), "Home-StylesButton:Norvi Styles")
        self.assertEqual(classes(button), [])
        menu = objects(tree, id="Norvi Styles")[0]
        listed = actions(menu)
        styles = [path for group in ribbon.STYLE_MENU for path in group]
        self.assertEqual(listed, ["dev.norvi.ribbon:" + path for path in styles] + list(ribbon.STYLE_ACTIONS))
        # Every tile and menu entry has a handler in the design pack.
        handler = load("ribbon_handler_paths", PACK / "extension/ribbon_commands.py") if HAVE_UNO else None
        if handler:
            self.assertEqual(set(handler.STYLES), set(styles))

    def test_every_tabbed_module_gets_the_grouped_extensions_tab(self):
        expected = [*ribbon.EXTENSIONS_TAB["agent"], *ribbon.EXTENSIONS_TAB["document"][0],
                    *ribbon.EXTENSIONS_TAB["document"][1], *ribbon.EXTENSIONS_TAB["switch"],
                    *ribbon.EXTENSIONS_TAB["scripts"], *ribbon.EXTENSIONS_TAB["manager"], *ribbon.EXTENSIONS_TAB["more"]]
        for module, tree in self.trees.items():
            with self.subTest(module=module):
                page = objects(tree, id="Extension Tab")[0]
                self.assertEqual([child.find("object").get("id") for child in page.findall("child")], ["Extension"])
                merged = objects(page, id="Extension")[0]
                self.assertEqual(actions(merged), expected)
                groups = [child.find("object") for child in merged.findall("child")]
                self.assertEqual(groups[-1].get("id"), "AddonCommand")
                button = objects(merged, id="Extension-ExtensionButton:Menu Addons")[0]
                self.assertEqual(props(button)["label"], "Add-on menus")
                self.assertFalse(objects(tree, id="Extension-Menu"))
                # No size group names a widget that is gone.
                remaining = {node.get("id") for node in tree.iter("object")}
                for group in tree.iter("widgets"):
                    for item in group:
                        self.assertIn(item.get("name"), remaining)
                label = objects(tree, id="ExtensionLabel")[0]
                self.assertEqual(props(label)["label"], "E~xtensions")

    def test_the_visual_preview_keeps_the_stock_extensions_tab(self):
        # The preview installs only the presentation package, without the handlers of the Norvi buttons.
        tree = ET.fromstring(ribbon.ribbon({"GTK_THEME": "Yaru-purple-dark"}, native=False))
        self.assertTrue(objects(tree, id="Extension-Menu"))
        self.assertFalse([action for action in actions(tree) if action.startswith("dev.norvi.")])

    def test_every_norvi_command_has_labels_and_artwork(self):
        described = {url: (label, menu) for _, url, label, menu, _ in ribbon.RIBBON_COMMANDS}
        artwork = set(ribbon.ICONS) | set(samples.load()["samples"])
        for module, tree in self.trees.items():
            for url in actions(tree):
                if not url.startswith("dev.norvi."):
                    continue
                with self.subTest(module=module, url=url):
                    self.assertIn(url, described)
                    path = url.split(":", 1)[1]
                    if path not in ribbon.TEXT_ONLY and path != "Heading4":
                        # The engine names a custom command's icon after its URL path, in lower case.
                        self.assertIn(path.lower(), artwork)


class CommandDescriptionTests(unittest.TestCase):
    def test_labels_are_registered_without_undeclared_types(self):
        source = (ROOT / "norvi-office/extension/norvi_glass.xcu").read_bytes()
        for app in ("calc", "writer"):
            output = ribbon.localize_commands(source, app)
            # ElementTree drops unused namespace declarations, so an xs: type would make unopkg fail.
            self.assertNotIn(b"xs:int", output)
            tree = ET.fromstring(output)
            registry = "{http://openoffice.org/2001/registry}"
            nodes = {node.get(registry + "name"): node for node in tree.iter("node")}
            for component, url, label, menu, tooltip in ribbon.RIBBON_COMMANDS:
                node = nodes[url]
                fields = {prop.get(registry + "name"): prop.find("value").text for prop in node.findall("prop")}
                self.assertEqual((fields["Label"], fields["ContextLabel"], fields["TooltipLabel"]),
                                 (label, menu, tooltip))
                self.assertEqual(fields["Properties"], "0" if url.split(":")[1] in ribbon.TEXT_ONLY else "1")
                parent = next(item for item in tree.iter("item") if node in list(item))
                self.assertEqual(parent.get(registry + "path"),
                                 f"/org.openoffice.Office.UI.{component}/UserInterface/Commands")

    def test_access_commands_match_the_bridge_and_its_menu(self):
        bridge_source = (BRIDGE / "agent_bridge.py").read_text()
        for path, *_ in ribbon.AGENT_COMMANDS:
            self.assertIn(f'"{path}"', bridge_source)
        addons = (BRIDGE / "Addons.xcu").read_text()
        # The ribbon lays out its own agent buttons, so the add-on toolbar merge adds none.
        self.assertNotIn("OfficeNotebookBar", addons)
        self.assertIn("dev.norvi.agent:status", addons)

    @unittest.skipUnless(ribbon.SYSTEM_ICONS.is_file(), "the official Sifr theme is required")
    def test_new_artwork_names_do_not_shadow_official_icons(self):
        with ZipFile(ribbon.SYSTEM_ICONS) as theme:
            official = {Path(name).stem.removeprefix("lc_") for name in theme.namelist() if name.startswith("cmd/lc_")}
            official |= {line.split()[0].removeprefix("cmd/lc_").rsplit(".", 1)[0]
                         for line in theme.read("links.txt").decode().splitlines()
                         if line.startswith("cmd/lc_")}
        new = {path.lower() for _, url, *_ in ribbon.RIBBON_COMMANDS for path in [url.split(":", 1)[1]]}
        new |= {"norviaddonmenus"} | set(samples.load()["samples"])
        # Extension Manager keeps its real command and deliberately takes the new puzzle.
        self.assertEqual(new & official, set())
        self.assertIn("extensionmanager", official)


class StyleSampleTests(unittest.TestCase):
    def test_every_sample_renders_in_the_ribbon_colours(self):
        data = samples.load()
        self.assertEqual(set(data["samples"]), set(samples.SAMPLES))
        self.assertEqual(data["size"], [samples.WIDTH, samples.HEIGHT])
        colours = {"ink": "#111111", "quiet": "#222222", "accent": "#333333", "field": ("#444444", ".5")}
        for name, (face, size, tracking, role, decoration) in samples.SAMPLES.items():
            with self.subTest(sample=name):
                svg = ET.fromstring(samples.svg(name, colours, data))
                self.assertEqual((svg.get("width"), svg.get("height")), (str(samples.WIDTH), str(samples.HEIGHT)))
                path = svg.find("{http://www.w3.org/2000/svg}path")
                self.assertEqual(path.get("fill"), colours[role])
                rects = svg.findall("{http://www.w3.org/2000/svg}rect")
                self.assertEqual(len(rects), 0 if decoration is None else 1)
                if decoration == "rule":
                    self.assertEqual(rects[0].get("fill"), "#333333")

    def test_committed_outlines_match_the_installed_fonts(self):
        try:
            import fontTools  # noqa: F401
        except ImportError:
            self.skipTest("fontTools is not installed")
        data = samples.load()
        for face, (path, _) in samples.FONTS.items():
            if not path.is_file() or sha256(path.read_bytes()).hexdigest() != data["fonts"][face]:
                self.skipTest(f"{face} differs from the font the outlines were made from")
        self.assertEqual(samples.generate(), data)

    def test_package_carries_the_samples_at_every_size(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base, icons, output = root / "base.oxt", root / "icons.zip", root / "out.oxt"
            with ZipFile(base, "w") as archive:
                archive.writestr("norvi_glass.xcu", (ROOT / "norvi-office/extension/norvi_glass.xcu").read_bytes())
            with ZipFile(icons, "w") as archive:
                archive.writestr("links.txt", "cmd/lc_heading1.svg cmd/lc_other.svg\n")
            for appearance, ink in (("dark", ribbon.INK), ("light", "#2e3436")):
                target = root / f"{appearance}-{output.name}"
                ribbon.preview_package(base, target, "writer", icons, appearance)
                style = "sifr_dark_svg" if appearance == "dark" else "sifr_svg"
                with ZipFile(target) as package, ZipFile(BytesIO(package.read(f"iconsets/images_{style}.zip"))) as theme:
                    self.assertNotIn(b"cmd/lc_heading1.svg", theme.read("links.txt"))
                    for name in samples.SAMPLES:
                        for prefix in ("sc_", "lc_", "32/"):
                            artwork = theme.read(f"cmd/{prefix}{name}.svg")
                            if samples.SAMPLES[name][3] == "ink":
                                self.assertIn(f'fill="{ink}"'.encode(), artwork)
                    self.assertIn(b"stroke-width=\"1.55\"", theme.read("cmd/lc_agentaccess.svg"))
                    config = package.read("norvi_glass.xcu")
                    self.assertIn(b"dev.norvi.ribbon:Heading1", config)
                    self.assertIn(b"dev.norvi.agent:AgentModeOff", config)


class FakeListener:
    def __init__(self, fail=False):
        self.events = []
        self.fail = fail

    def statusChanged(self, event):
        if self.fail:
            raise RuntimeError("disposed")
        self.events.append(event)


class FakeDispatch:
    def __init__(self):
        self.listeners = []

    def addStatusListener(self, listener, url):
        self.listeners.append((listener, url.Complete))

    def removeStatusListener(self, listener, url):
        self.listeners.remove((listener, url.Complete))


class AnsweringDispatch(FakeDispatch):
    """Writer's dispatch: it sends the current state from within addStatusListener."""

    def addStatusListener(self, listener, url):
        super().addStatusListener(listener, url)
        listener.statusChanged(SimpleNamespace(FeatureURL=SimpleNamespace(Complete=url.Complete), IsEnabled=True,
                                               State=None))


class FakeFrame:
    def __init__(self, dispatch=None):
        self.feeds = {}
        self.dispatch = dispatch or FakeDispatch
        display = {"Emphasis": "Emphasis", "Strong Emphasis": "Strong"}
        family = SimpleNamespace(getByName=lambda name: SimpleNamespace(DisplayName=display.get(name, name)))
        model = SimpleNamespace(getStyleFamilies=lambda: SimpleNamespace(getByName=lambda _family: family))
        self.controller = SimpleNamespace(getModel=lambda: model)

    def queryDispatch(self, url, _target, _flags):
        return self.feeds.setdefault(url.Complete, self.dispatch())

    def getController(self):
        return self.controller


def url(text):
    """A real com.sun.star.util.URL: the handlers put it into real FeatureStateEvents."""
    value = uno.createUnoStruct("com.sun.star.util.URL")
    value.Complete = text
    return value


@unittest.skipUnless(HAVE_UNO, "PyUNO is required")
class RibbonCommandTests(unittest.TestCase):
    def setUp(self):
        self.commands = load("ribbon_commands_under_test", PACK / "extension/ribbon_commands.py")
        self.commands.parse = lambda _ctx, text: url(text)

    def status(self, feed, enabled=True, **template):
        return SimpleNamespace(FeatureURL=SimpleNamespace(Complete=feed), IsEnabled=enabled,
                               State=SimpleNamespace(**template) if template else None)

    def test_only_known_paths_are_commands(self):
        command = self.commands.command
        self.assertEqual(command("dev.norvi.ribbon:Heading1"), "Heading1")
        self.assertEqual(command("dev.norvi.ribbon:Strong?x=1#y"), "Strong")
        self.assertEqual(command("dev.norvi.ribbon:GetExtensions"), "GetExtensions")
        for other in ("dev.norvi.ribbon:Nope", "dev.norvi.agent:Heading1", ".uno:StyleApply", "dev.norvi.ribbon:"):
            self.assertIsNone(command(other))

    def test_buttons_show_the_cursor_styles_and_follow_changes(self):
        frame = FakeFrame()
        handler = self.commands.RibbonCommands(None)
        handler.initialize((frame,))
        listeners = {path: FakeListener() for path in ("Heading1", "BodyText", "Strong", "Emphasis")}
        for path, listener in listeners.items():
            handler.addStatusListener(listener, url("dev.norvi.ribbon:" + path))
        # One watcher per window, bound once to Writer's three feeds.
        self.assertEqual(sorted(frame.feeds), [".uno:CharStyle", ".uno:ParaStyle", ".uno:StyleApply"])
        self.assertTrue(all(len(feed.listeners) == 1 for feed in frame.feeds.values()))
        watch = handler.watch
        watch.statusChanged(self.status(".uno:StyleApply"))
        watch.statusChanged(self.status(".uno:ParaStyle", StyleName="Heading 1", StyleNameIdentifier="Heading 1"))
        watch.statusChanged(self.status(".uno:CharStyle", StyleName="Strong", StyleNameIdentifier=""))
        last = {path: (listener.events[-1].IsEnabled, listener.events[-1].State)
                for path, listener in listeners.items()}
        self.assertEqual(last, {"Heading1": (True, True), "BodyText": (True, False),
                                "Strong": (True, True), "Emphasis": (True, False)})
        # The programmatic name decides when Writer reports one, so a translated display name still matches.
        watch.statusChanged(self.status(".uno:ParaStyle", StyleName="Textkörper", StyleNameIdentifier="Text body"))
        self.assertEqual(listeners["BodyText"].events[-1].State, True)
        self.assertEqual(listeners["Heading1"].events[-1].State, False)
        # Unchanged states are not sent again.
        count = len(listeners["Emphasis"].events)
        watch.statusChanged(self.status(".uno:ParaStyle", StyleName="Body Text", StyleNameIdentifier="Text body"))
        self.assertEqual(len(listeners["Emphasis"].events), count)
        # Read-only: every button is disabled.
        watch.statusChanged(self.status(".uno:StyleApply", enabled=False))
        self.assertTrue(all(listener.events[-1].IsEnabled is False for listener in listeners.values()))
        # A mixed selection names no style.
        watch.statusChanged(self.status(".uno:ParaStyle"))
        self.assertEqual(listeners["BodyText"].events[-1].State, False)
        for path, listener in listeners.items():
            handler.removeStatusListener(listener, url("dev.norvi.ribbon:" + path))
        self.assertTrue(all(not feed.listeners for feed in frame.feeds.values()))

    def test_a_closed_window_button_is_forgotten(self):
        frame = FakeFrame()
        handler = self.commands.RibbonCommands(None)
        handler.initialize((frame,))
        handler.addStatusListener(FakeListener(fail=True), url("dev.norvi.ribbon:Title"))
        # The last button gone: the watcher stops following Writer's feeds.
        self.assertEqual(handler.watch.listeners, [])
        self.assertTrue(all(not feed.listeners for feed in frame.feeds.values()))
        handler.addStatusListener(FakeListener(fail=True), url("dev.norvi.ribbon:Title"))
        live = FakeListener()
        handler.addStatusListener(live, url("dev.norvi.ribbon:Title"))
        self.assertEqual([entry[0] for entry in handler.watch.listeners], [live])
        self.assertTrue(all(len(feed.listeners) == 1 for feed in frame.feeds.values()))

    def test_a_button_dropped_while_writer_answers_leaves_no_partial_watch(self):
        frame = FakeFrame(AnsweringDispatch)
        handler = self.commands.RibbonCommands(None)
        handler.initialize((frame,))
        handler.addStatusListener(FakeListener(fail=True), url("dev.norvi.ribbon:Title"))
        self.assertEqual((handler.watch.listeners, handler.watch.bound), ([], []))
        self.assertTrue(all(not feed.listeners for feed in frame.feeds.values()))
        live = FakeListener()
        handler.addStatusListener(live, url("dev.norvi.ribbon:Title"))
        self.assertEqual(sorted(url.Complete for _, url in handler.watch.bound),
                         [".uno:CharStyle", ".uno:ParaStyle", ".uno:StyleApply"])
        self.assertTrue(live.events)
        # A feed's document going away releases the others, so the next button binds all three again.
        dispatch = handler.watch.bound[0][0]
        handler.watch.disposing(SimpleNamespace(Source=dispatch))
        self.assertEqual(handler.watch.bound, [])
        handler.addStatusListener(FakeListener(), url("dev.norvi.ribbon:Code"))
        self.assertEqual(len(handler.watch.bound), 3)

    def test_a_click_applies_the_style_and_a_second_click_removes_a_character_style(self):
        frame = FakeFrame()
        handler = self.commands.RibbonCommands(SimpleNamespace(ServiceManager=None))
        handler.initialize((frame,))
        calls = []
        helper = SimpleNamespace(executeDispatch=lambda *arguments: calls.append(arguments))
        handler.ctx = SimpleNamespace(ServiceManager=SimpleNamespace(
            createInstanceWithContext=lambda name, _ctx: helper))
        handler.dispatch(url("dev.norvi.ribbon:Quote"), ())
        _, command, _, _, arguments = calls[-1]
        self.assertEqual(command, ".uno:StyleApply")
        self.assertEqual([(item.Name, item.Value) for item in arguments],
                         [("Style", "Quotations"), ("FamilyName", "ParagraphStyles")])
        listener = FakeListener()
        handler.addStatusListener(listener, url("dev.norvi.ribbon:Emphasis"))
        handler.watch.statusChanged(self.status(".uno:CharStyle", StyleName="Emphasis"))
        handler.dispatch(url("dev.norvi.ribbon:Emphasis"), ())
        self.assertEqual([(item.Name, item.Value) for item in calls[-1][4]],
                         [("Style", "Standard"), ("FamilyName", "CharacterStyles")])
        handler.dispatch(url("dev.norvi.ribbon:Unknown"), ())
        self.assertEqual(len(calls), 2)

    def test_get_more_opens_only_a_web_page(self):
        handler = self.commands.RibbonCommands(None)
        for configured, expected in (("https://example.org/x", "https://example.org/x"),
                                     ("file:///etc/passwd", self.commands.EXTENSIONS_SITE),
                                     ("", self.commands.EXTENSIONS_SITE)):
            node = SimpleNamespace(WebsiteLink=configured)
            provider = SimpleNamespace(createInstanceWithArguments=lambda *_: node)
            handler.ctx = SimpleNamespace(ServiceManager=SimpleNamespace(
                createInstanceWithContext=lambda *_: provider))
            self.assertEqual(handler.extensions_site(), expected)


@unittest.skipUnless(HAVE_UNO, "PyUNO is required")
class AgentRibbonTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(BRIDGE / "pythonpath"))
        self.addCleanup(sys.path.remove, str(BRIDGE / "pythonpath"))
        self.bridge = load("agent_bridge_under_test", BRIDGE / "agent_bridge.py")
        self.runtime = self.bridge.runtime
        self.access = SimpleNamespace(mode="ask", allow_scripts=False, allow_all=False)
        self.addCleanup(setattr, self.runtime, "bridge", self.runtime.bridge)
        self.runtime.bridge = SimpleNamespace(access=self.access)
        self.bridge._buttons.clear()
        self.calls = []
        self.addCleanup(self.bridge._buttons.clear)

    def handler(self):
        handler = self.bridge.Handler.__new__(self.bridge.Handler)
        handler.ctx, handler.frame = None, None
        return handler

    def test_ribbon_commands_stand_for_menu_commands_without_the_bar_key(self):
        handler = self.handler()
        with patch.object(self.runtime, "command", side_effect=lambda *a, **k: self.calls.append((a, k))):
            handler.dispatch(url("dev.norvi.agent:AgentAllowHere?key=secret&level=all"), ())
            handler.dispatch(url("dev.norvi.agent:AgentModeAll"), ())
            handler.dispatch(url("dev.norvi.agent:AgentModeAsk"), ())   # already Ask: nothing to do
            handler.dispatch(url("dev.norvi.agent:grant?level=edit&key=secret"), ())
        self.assertEqual([(a[2], k) for a, k in self.calls], [
            ("dev.norvi.agent:grant?level=edit", {"quiet": True}),
            ("dev.norvi.agent:mode?value=allow", {"quiet": True}),
            ("dev.norvi.agent:grant?level=edit&key=secret", {}),
        ])
        self.assertEqual(self.bridge.ribbon_path("dev.norvi.agent:Nope"), None)
        self.assertEqual(self.bridge.ribbon_path("dev.norvi.ribbon:AgentScripts"), None)

    def test_buttons_show_the_switch_and_follow_every_change(self):
        handler = self.handler()
        listeners = {path: FakeListener() for path in ("AgentModeAsk", "AgentModeOff", "AgentScripts",
                                                        "AgentAllowHere", "AgentAccess")}
        for path, listener in listeners.items():
            handler.addStatusListener(listener, url("dev.norvi.agent:" + path))

        def state():
            return {path: (listener.events[-1].IsEnabled, listener.events[-1].State)
                    for path, listener in listeners.items()}
        self.assertEqual(state(), {"AgentModeAsk": (True, True), "AgentModeOff": (True, False),
                                   "AgentScripts": (True, False), "AgentAllowHere": (True, None),
                                   "AgentAccess": (True, None)})

        def menu_turns_off(*_arguments, **_options):
            self.access.mode = "off"
        with patch.object(self.runtime, "command", side_effect=menu_turns_off):
            handler.dispatch(url("dev.norvi.agent:mode?value=off"), ())
        # A change from the menu reaches the ribbon; with access off, grants for one document wait.
        self.assertEqual(state()["AgentModeOff"], (True, True))
        self.assertEqual(state()["AgentModeAsk"], (True, False))
        self.assertEqual(state()["AgentAllowHere"], (False, None))
        self.runtime.bridge = None
        self.bridge.broadcast()
        self.assertEqual(state()["AgentAccess"], (True, None))
        self.assertEqual(state()["AgentModeOff"], (False, None))
        handler.removeStatusListener(listeners["AgentScripts"], url("dev.norvi.agent:AgentScripts"))
        self.assertEqual(len(self.bridge._buttons), 4)

    def test_ask_ends_a_session_allow_all_and_the_switch_shows_it(self):
        handler = self.handler()
        self.access.allow_all = True
        listeners = {path: FakeListener() for path in ("AgentModeAsk", "AgentModeAll")}
        for path, listener in listeners.items():
            handler.addStatusListener(listener, url("dev.norvi.agent:" + path))
        # "Allow all documents" from a bar keeps the mode at Ask, but every document is allowed.
        self.assertEqual(listeners["AgentModeAll"].events[-1].State, True)
        self.assertEqual(listeners["AgentModeAsk"].events[-1].State, False)

        def ask(*_arguments, **_options):
            self.access.allow_all = False
        with patch.object(self.runtime, "command", side_effect=ask) as command:
            handler.dispatch(url("dev.norvi.agent:AgentModeAsk"), ())
        command.assert_called_once()
        self.assertEqual(command.call_args.args[2], "dev.norvi.agent:mode?value=ask")
        self.assertEqual(listeners["AgentModeAsk"].events[-1].State, True)
        self.assertEqual(listeners["AgentModeAll"].events[-1].State, False)

    def test_quiet_skips_notes_but_never_a_question(self):
        runtime = self.runtime
        active = SimpleNamespace(access=SimpleNamespace(mode="ask", allow_scripts=False, allow_all=False),
                                 key="k", docs=SimpleNamespace(entry=lambda _model: None), save_config=lambda: None)
        asked, noted = [], []
        with patch.object(runtime, "start", return_value=active), \
                patch.object(runtime, "confirm", side_effect=lambda _f, text: asked.append(text) or False), \
                patch.object(runtime, "message", side_effect=lambda _f, text, **_k: noted.append(text)):
            runtime.command(None, None, "dev.norvi.agent:mode?value=allow", quiet=True)
            runtime.command(None, None, "dev.norvi.agent:scripts", quiet=True)
            self.assertEqual((active.access.mode, active.access.allow_scripts), ("ask", False))
            self.assertEqual(len(asked), 2)
            runtime.command(None, None, "dev.norvi.agent:mode?value=off", quiet=True)
            self.assertEqual(active.access.mode, "off")
            self.assertEqual(noted, [])
            runtime.command(None, None, "dev.norvi.agent:mode?value=ask", quiet=True)
            self.assertEqual(active.access.mode, "off")
            self.assertEqual(len(asked), 3)
            runtime.command(None, None, "dev.norvi.agent:mode?value=off")
            self.assertEqual(noted, ["Agent access is off."])


if __name__ == "__main__":
    unittest.main()
