"""Design pack: data, generated configuration, chart styling, and (when a
LibreOffice is installed) the built extension inside a clean private profile."""
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "norvi-office/experiments/design-pack"
sys.path.insert(0, str(PACK))
sys.path.insert(0, str(PACK / "extension"))

import design_data as data  # noqa: E402
import build  # noqa: E402

HEX = re.compile(r"^#[0-9A-F]{6}$")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DataTests(unittest.TestCase):
    def test_series_palettes_have_twelve_valid_distinct_colours(self):
        for palette in (data.SERIES_LIGHT, data.SERIES_DARK):
            self.assertEqual(len(palette), 12)
            self.assertEqual(len(set(palette)), 12)
            for colour in palette:
                self.assertRegex(colour, HEX)

    def test_chart_module_carries_the_same_palette(self):
        import chart_styles
        self.assertEqual(chart_styles.SERIES_LIGHT, data.SERIES_LIGHT)
        self.assertEqual(chart_styles.SERIES_DARK, data.SERIES_DARK)
        self.assertEqual(chart_styles.SURFACE[True], data.SURFACE_DARK)

    def test_themes_have_twelve_slots_and_readable_text(self):
        def lum(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        self.assertGreaterEqual(len(data.THEMES), 6)
        for name in data.THEMES:
            slots = data.theme_slots(name)
            self.assertEqual([s for s, _ in slots], list(data.THEME_SLOTS))
            colours = dict(slots)
            for _, c in slots:
                self.assertRegex(c, HEX)
            ratio = (lum(colours["light1"]) + .05) / (lum(colours["dark1"]) + .05)
            self.assertGreater(ratio, 12, name)
            root = ET.fromstring(data.theme_xml(name))
            self.assertEqual(len(root.findall("./theme-colors/color")), 12)
            soc = ET.fromstring(data.palette_soc(name))
            self.assertEqual(len(list(soc)), 18)

    def test_theme_names_never_collide_with_stock_themes(self):
        stock = {"Beach", "Breeze", "Forest", "Libreoffice", "Ocean", "Rainbow", "Sunset"}
        for name in data.THEMES:
            self.assertNotIn(data.theme_display(name), stock)

    def test_replacement_table_covers_required_names(self):
        have = {r[0] for r in data.REPLACEMENTS}
        for needed in ("Aptos", "Aptos Display", "Aptos Narrow", "Aptos Serif", "Aptos Mono", "Calibri",
                       "Calibri Light", "Cambria", "Segoe UI", "Helvetica Neue", "SF Pro Text",
                       "SF Pro Display", "New York", "Georgia", "Avenir", "Avenir Next", "Menlo",
                       "SF Mono", "Consolas", "Palatino", "Garamond", "Century Gothic", "Book Antiqua"):
            self.assertIn(needed, have)
        for _, subs, kind in data.REPLACEMENTS:
            self.assertIn(kind, ("metric", "design"))
            self.assertTrue(subs)

    def test_font_lock_is_pinned_and_licensed(self):
        lock = json.loads((PACK / "fonts/fonts.lock.json").read_text())
        self.assertLessEqual(len(lock["families"]), 6)
        self.assertEqual({f["family"] for f in lock["families"]}, set(data.BUNDLED_FONTS))
        for family in lock["families"]:
            self.assertEqual(family["license"], "OFL-1.1")
            text = (PACK / "fonts" / family["license_file"]).read_text()
            self.assertIn("SIL OPEN FONT LICENSE", text)
            for entry in family["files"]:
                self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
                if not entry.get("from_archive"):
                    self.assertTrue(entry["url"].startswith("https://"))
        # The fonts are committed (the package build downloads nothing); each must match its pin.
        import hashlib
        pinned = {entry["name"]: entry["sha256"] for family in lock["families"] for entry in family["files"]}
        committed = {path.name: path for path in (PACK / "fonts/files").iterdir()}
        self.assertEqual(set(committed), set(pinned))
        for name, path in committed.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), pinned[name], name)
        self.assertEqual([p for p in PACK.rglob("*.[ot]tf") if p.parent != PACK / "fonts/files"], [])


class GeneratedConfigTests(unittest.TestCase):
    def test_every_generated_registry_file_is_well_formed(self):
        for name, make in build.GENERATED_CONFIG.items():
            root = ET.fromstring(make())
            self.assertTrue(root.tag.endswith("component-data"), name)

    def test_replacement_xcu_uses_single_names_and_always(self):
        # LibreOffice 26.2 reads only the first name and ignores entries without Always.
        root = ET.fromstring(build.common_xcu())
        ns = "{http://openoffice.org/2001/registry}"
        pairs = root.findall(".//node[@%sname='FontPairs']/node" % ns)
        self.assertEqual(len(pairs), len(data.REPLACEMENTS))
        for pair in pairs:
            props = {p.get(ns + "name"): p.find("value").text for p in pair.findall("prop")}
            self.assertNotIn(";", props["SubstituteFont"])
            self.assertEqual(props["Always"], "true")

    def test_fontconfig_file_keeps_installed_originals_first(self):
        root = ET.fromstring(build.fontconfig_conf().split("?>", 1)[1].replace(
            '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">', ""))
        aliases = root.findall("alias")
        self.assertEqual(len(aliases), len(data.REPLACEMENTS))
        for alias in aliases:
            self.assertIsNotNone(alias.find("accept"))
            self.assertIsNone(alias.find("prefer"))

    def test_default_fonts_are_modern_sans_with_fallbacks(self):
        xcu = build.vcl_xcu()
        self.assertIn("LATIN_SPREADSHEET", xcu)
        self.assertIn(">Inter;", xcu)
        self.assertIn("Liberation Sans", data.SANS_BODY)

    def test_chart_default_series_matches_palette(self):
        values = re.search(r"<value>([^<]+)</value>", build.chart_xcu()).group(1).split()
        self.assertEqual([int(v) for v in values], [int(c[1:], 16) for c in data.SERIES_LIGHT])

    def test_default_templates_cover_the_three_main_modules(self):
        xcu = build.setup_xcu()
        for service in ("TextDocument", "SpreadsheetDocument", "PresentationDocument"):
            self.assertIn(service, xcu)
        self.assertIn("%origin%/defaults/", xcu)


class ChartStyleTests(unittest.TestCase):
    def test_palette_functions(self):
        import chart_styles
        self.assertEqual(chart_styles.series_palette("clean", False, 3), list(data.SERIES_LIGHT[:3]))
        self.assertEqual(chart_styles.series_palette("clean", True, 2), list(data.SERIES_DARK[:2]))
        mono = chart_styles.series_palette("mono", False, 5)
        self.assertEqual(len(set(mono)), 5)
        soft = chart_styles.series_palette("soft", False, 2)
        self.assertNotEqual(soft, list(data.SERIES_LIGHT[:2]))
        self.assertEqual(len(chart_styles.series_palette("bold", False, 14)), 14)
        with self.assertRaises(ValueError):
            chart_styles.apply_chart_style(object(), "nope")

    def test_import_has_no_side_effects_and_no_third_party_imports(self):
        import ast
        tree = ast.parse((PACK / "extension/chart_styles.py").read_text())
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imports.add(node.module.split(".")[0])
        self.assertEqual(imports, {"uno"})
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual(top, [], "uno is imported lazily, never at module level")

    def test_apply_to_a_fake_model_sets_the_basics(self):
        import chart_styles

        class Props:
            def __init__(self, **start):
                self.p = dict(start)

            def setPropertyValue(self, n, v):
                self.p[n] = v

            def getPropertyValue(self, n):
                if n in self.p:
                    return self.p[n]
                raise KeyError(n)

        class Axis(Props):
            def __init__(self):
                super().__init__()
                self.grid = Props()

            def getGridProperties(self):
                return self.grid

            def getSubGridProperties(self):
                return Props()

        class Series(Props):
            pass

        class ChartType:
            def __init__(self, series, name="com.sun.star.chart2.ColumnChartType"):
                self.series, self.name, self.props = series, name, Props()

            def getChartType(self):
                return self.name

            def getDataSeries(self):
                return self.series

            def setPropertyValue(self, n, v):
                self.props.setPropertyValue(n, v)

            def getPropertyValue(self, n):
                return self.props.getPropertyValue(n)

        class Coord(Props):
            def __init__(self, types):
                super().__init__(DimensionCount=2)
                self.types, self.axes = types, {}

            def getChartTypes(self):
                return self.types

            def getAxisByDimension(self, d, i):
                return self.axes.setdefault((d, i), Axis())

        class Diagram(Props):
            def __init__(self, coord):
                super().__init__()
                self.coord, self.wall, self.floor = coord, Props(), Props()

            def getCoordinateSystems(self):
                return [self.coord]

            def getWall(self):
                return self.wall

            def getFloor(self):
                return self.floor

            def getLegend(self):
                return None

        class Doc(Props):
            def __init__(self, diagram):
                super().__init__()
                self.diagram, self.page = diagram, Props()

            def getFirstDiagram(self):
                return self.diagram

            def getPageBackground(self):
                return self.page

            def getTitleObject(self):
                return None

        series = [Series(), Series()]
        doc = Doc(Diagram(Coord([ChartType(series)])))
        report = chart_styles.apply_chart_style(doc, "clean")
        self.assertEqual(report["kind"], "column")
        self.assertEqual(series[0].p["Color"], int(data.SERIES_LIGHT[0][1:], 16))
        self.assertEqual(series[1].p["Color"], int(data.SERIES_LIGHT[1][1:], 16))
        self.assertEqual(str(doc.diagram.wall.p["FillStyle"]).count("NONE"), 1)
        grid = doc.diagram.coord.axes[(1, 0)].grid.p
        self.assertEqual(grid["LineWidth"], 0)  # hairline
        self.assertEqual(grid["LineColor"], int(chart_styles.HAIR[False][1:], 16))


class BuildTests(unittest.TestCase):
    def test_build_without_templates_is_complete_and_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            oxt = build.build(Path(tmp) / "NorviDesign.oxt", templates=False)
            with ZipFile(oxt) as z:
                names = set(z.namelist())
                manifest = ET.fromstring(z.read("META-INF/manifest.xml"))
                for entry in manifest:
                    path = [v for k, v in entry.attrib.items() if k.endswith("full-path")][0]
                    self.assertIn(path, names)
                for must in ("description.xml", "chart_styles.py", "table_styles.py", "design_pack.py",
                             "Paths.xcu", "Jobs.xcu"):
                    self.assertIn(must, names)
                # Substitution is the fontconfig file's job: the table would override installed originals.
                self.assertNotIn("Common.xcu", names)
                self.assertEqual(sum(n.endswith(".theme") for n in names), len(data.THEMES))
                self.assertEqual(sum(n.endswith(".soc") for n in names), len(data.THEMES))
                for n in names:
                    if n.endswith((".xcu", ".xml", ".theme", ".soc")):
                        ET.fromstring(z.read(n))
                self.assertFalse(any(n.endswith((".ttf", ".otf")) for n in names))
                text = "".join(z.read(n).decode() for n in names if n.endswith((".py", ".xcu", ".xml")))
                self.assertNotIn("/home/", text)
                self.assertNotIn("/var/tmp", text)

    def test_fetch_script_refuses_a_bad_checksum(self):
        fetch = load("fetch_fonts", PACK / "fonts/fetch_fonts.py")
        with self.assertRaises(SystemExit):
            fetch.verify("x", b"abc", "0" * 64)
        fetch.verify("x", b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


class InstallJobTests(unittest.TestCase):
    def test_table_styles_are_installed_once_per_version(self):
        stubs = {name: types.ModuleType(name) for name in (
            "uno", "unohelper", "com", "com.sun", "com.sun.star", "com.sun.star.task", "table_styles")}
        stubs["unohelper"].Base = type("Base", (), {})
        stubs["unohelper"].ImplementationHelper = lambda: types.SimpleNamespace(addImplementation=lambda *_: None)
        stubs["com.sun.star.task"].XJob = type("XJob", (), {})
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, stubs):
            job = load("install_job", PACK / "extension/design_pack.py")
            extension, user = Path(directory, "extension"), Path(directory, "user")
            (user / "config").mkdir(parents=True)
            extension.mkdir()
            (extension / "table_styles.py").write_text("version = 1\n")
            installed = []

            def install(_ctx):
                installed.append(1)
                (user / "config/autotbl.fmt").write_text("styles")
                return ["Norvi"]
            stubs["table_styles"].install_calc_autoformats = install
            with patch.object(job, "extension_dir", return_value=str(extension)), \
                    patch.object(job, "profile_user_dir", return_value=str(user)):
                self.assertEqual(job.install(None)["autoformats"], ["Norvi"])
                self.assertNotIn("autoformats", job.install(None), "A start opened the hidden spreadsheet again")
                (extension / "table_styles.py").write_text("version = 2\n")
                job.install(None)
                (user / "config/autotbl.fmt").unlink()
                job.install(None)
            self.assertEqual(len(installed), 3)


@unittest.skipUnless(shutil.which("soffice") and shutil.which("unopkg") and not os.environ.get("NORVI_SKIP_LO"),
                     "LibreOffice required")
class RealOfficeTests(unittest.TestCase):
    """Build the extension with templates and exercise it in a clean profile."""

    @classmethod
    def setUpClass(cls):
        try:
            import uno  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("python3-uno required")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.oxt = build.build(cls.dir / "NorviDesign.oxt", templates=True)
        sys.path.insert(0, str(PACK / "scripts"))
        import lab
        cls.lab = lab
        # first start runs the job (themes, autoformats); the second one is the real session
        cls.lab.Session(cls.dir / "profile", 2411, extensions=[cls.oxt]).close()
        cls.session = cls.lab.Session(cls.dir / "profile", 2412, fresh=False)

    @classmethod
    def tearDownClass(cls):
        cls.session.close()
        cls.tmp.cleanup()

    def test_templates_appear_in_the_template_manager(self):
        groups = self.lab.list_templates(self.session)
        self.assertEqual(set(groups["Norvi"]), {"Report", "Letter", "Brief", "Budget", "Aurora", "Paper",
                                                "Studio"})

    def test_new_documents_use_the_modern_defaults(self):
        doc = self.session.new("writer")
        style = doc.StyleFamilies.getByName("ParagraphStyles").getByName("Standard")
        self.assertEqual((style.CharFontName, style.CharHeight), ("Inter", 10.5))
        doc.close(True)
        doc = self.session.new("calc")
        self.assertEqual(doc.StyleFamilies.getByName("CellStyles").getByName("Default").CharFontName, "Inter")
        doc.close(True)
        doc = self.session.new("impress")
        self.assertTrue(doc.MasterPages.getByIndex(0).Name.startswith("Paper"))
        doc.close(True)

    def test_startup_job_installed_themes_and_autoformats(self):
        themes = sorted(p.name for p in (self.dir / "profile/user/themes").glob("*.theme"))
        self.assertEqual(len(themes), len(data.THEMES))
        formats = self.session.smgr.createInstanceWithContext(
            "com.sun.star.sheet.TableAutoFormats", self.session.ctx)
        for name in ("Norvi Minimal", "Norvi Banded", "Norvi Accent", "Norvi Grid", "Norvi Dark"):
            self.assertTrue(formats.hasByName(name), name)

    def test_chart_styles_apply_to_every_kind_without_complaint(self):
        import chart_styles
        doc = self.session.new("calc")
        sheet = doc.Sheets.getByIndex(0)
        self.lab.fill_table(sheet, 0, 0, [["", "A", "B"], ["x", 1, 2], ["y", 3, 4], ["z", 5, 6]])
        for i, kind in enumerate(("column", "stacked", "bar", "line", "area", "pie", "donut",
                                  "scatter", "combo")):
            chart = self.lab.make_chart(doc, sheet, "c%d" % i, kind, "A1:C4", 5, 30 + i * 3, 80, 60)
            report = chart_styles.apply_chart_style(chart, "bold", dark=(i % 2 == 0))
            self.assertEqual(report["series"] > 0, True, kind)
            self.assertEqual(chart.getFirstDiagram().getWall().getPropertyValue("LineStyle").value, "NONE")
        doc.close(True)

    def test_writer_applies_a_norvi_table_style_from_the_profile_list(self):
        doc = self.session.new("writer")
        table = doc.createInstance("com.sun.star.text.TextTable")
        table.initialize(3, 3)
        doc.Text.insertTextContent(doc.Text.End, table, False)
        table.autoFormat("Norvi Accent")
        self.assertEqual(table.getCellByName("A1").BackColor, int("7460D4", 16))
        doc.close(True)


if __name__ == "__main__":
    unittest.main()
