"""The managed profile package carries the agent bridge and the design pack under their own folders."""
import importlib.util
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "norvi-office/experiments/native-header"
MANIFEST = "{http://openoffice.org/2001/manifest}"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def package(path, files):
    with ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def manifest(*entries):
    rows = "".join(f'<manifest:file-entry manifest:full-path="{path}" manifest:media-type="{kind}"/>'
                   for path, kind in entries)
    return f'<manifest:manifest xmlns:manifest="http://openoffice.org/2001/manifest">{rows}</manifest:manifest>'


def icons():
    archive = BytesIO()
    with ZipFile(archive, "w") as icon_zip:
        icon_zip.writestr("links.txt", "")
    return archive


class ProfilePackageTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(HEADER))
        self.addCleanup(sys.path.remove, str(HEADER))
        self.ribbon = load("profile_package_ribbon", HEADER / "calc_ribbon.py")

    def test_extras_keep_their_relative_paths_and_the_base_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            base = folder / "NorviGlass.oxt"
            package(base, {
                "description.xml": '<description><identifier value="dev.norvi.NorviGlass"/></description>',
                "norvi_glass.xcu": '<oor:items xmlns:oor="http://openoffice.org/2001/registry"/>',
                "META-INF/manifest.xml": manifest(("norvi_glass.xcu", "application/vnd.sun.star.configuration-data")),
            })
            bridge = folder / "NorviAgentBridge.oxt"
            package(bridge, {
                "description.xml": '<description><identifier value="dev.norvi.OfficeAgentBridge"/></description>',
                "Jobs.xcu": "<jobs/>",
                "agent_bridge.py": "# component",
                "pythonpath/norvi_agent/server.py": "# module",
                "META-INF/manifest.xml": manifest(("Jobs.xcu", "application/vnd.sun.star.configuration-data"),
                                                  ("agent_bridge.py",
                                                   "application/vnd.sun.star.uno-component;type=Python")),
            })
            design = folder / "NorviDesign.oxt"
            package(design, {
                "description.xml": '<description><identifier value="dev.norvi.OfficeDesignPack"/></description>',
                "Jobs.xcu": "<design-jobs/>",
                "Paths.xcu": "%origin%/templates",
                "templates/Norvi/Report.ott": "template",
                "META-INF/manifest.xml": manifest(("Jobs.xcu", "application/vnd.sun.star.configuration-data"),
                                                  ("Paths.xcu", "application/vnd.sun.star.configuration-data")),
            })
            icon_zip = folder / "icons.zip"
            icon_zip.write_bytes(icons().getvalue())
            output = folder / "NorviDesktop.oxt"
            self.ribbon.preview_package(base, output, icons_source=icon_zip,
                                        extras=(("agent-bridge", bridge), ("design-pack", design)))
            with ZipFile(output) as merged:
                names = set(merged.namelist())
                description = merged.read("description.xml").decode()
                entries = {entry.get(MANIFEST + "full-path"): entry.get(MANIFEST + "media-type")
                           for entry in ET.fromstring(merged.read("META-INF/manifest.xml"))}
        # The base identity survives, so the launcher still recognises its own package.
        self.assertIn("dev.norvi.NorviGlass", description)
        self.assertNotIn("agent-bridge/description.xml", names)
        # Each extra keeps its tree, so %origin% and pythonpath resolve inside its folder.
        for name in ("agent-bridge/Jobs.xcu", "agent-bridge/agent_bridge.py",
                     "agent-bridge/pythonpath/norvi_agent/server.py", "design-pack/Jobs.xcu",
                     "design-pack/Paths.xcu", "design-pack/templates/Norvi/Report.ott"):
            self.assertIn(name, names)
        self.assertEqual(entries["norvi_glass.xcu"], "application/vnd.sun.star.configuration-data")
        self.assertEqual(entries["agent-bridge/agent_bridge.py"], "application/vnd.sun.star.uno-component;type=Python")
        self.assertIn("design-pack/Paths.xcu", entries)
        for path in entries:
            self.assertIn(path, names, "every manifest entry exists in the package")

    def test_the_presentation_revision_follows_the_extras(self):
        launch = (ROOT / "norvi-office/experiments/desktop/launch.py").read_text()
        self.assertIn('("agent-bridge", "NorviAgentBridge.oxt")', launch)
        self.assertIn("*extras()", launch, "an updated bridge or design pack must refresh existing profiles")
        self.assertEqual(launch.count("extras=extras()"), 2)


if __name__ == "__main__":
    unittest.main()
