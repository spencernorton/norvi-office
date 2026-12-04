#!/usr/bin/env python3
"""Build NorviDesign.oxt.

    python3 build.py dist/NorviDesign.oxt                 # config + themes + palettes + templates
    python3 build.py dist/NorviDesign.oxt --no-templates  # skip the headless LibreOffice step
    python3 build.py dist/NorviDesign.oxt --fonts DIR     # also bundle the fonts fetched into DIR

Everything configurable comes from design_data.py, so the registry files, the
themes, the palettes and the tests cannot drift apart. Templates are generated
by scripts/make_templates.py in a private headless LibreOffice profile.
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import design_data as data  # noqa: E402

OOR = ('xmlns:oor="http://openoffice.org/2001/registry" '
       'xmlns:xs="http://www.w3.org/2001/XMLSchema"')
CONFIG_TYPE = "application/vnd.sun.star.configuration-data"
PYTHON_TYPE = "application/vnd.sun.star.uno-component;type=Python"


def _first(font_list):
    return font_list.split(";")[0]


def _long(hexstr):
    return str(int(hexstr.lstrip("#"), 16))


def vcl_xcu():
    """Default fonts per role for Latin text (module defaults for new
    documents and for imports that name no font)."""
    roles = {
        "LATIN_TEXT": data.SANS_BODY, "LATIN_HEADING": data.SANS_HEAD,
        "LATIN_DISPLAY": data.SANS_HEAD, "LATIN_PRESENTATION": data.SANS_BODY,
        "LATIN_SPREADSHEET": data.SANS_BODY, "LATIN_FIXED": data.MONO,
    }
    props = "\n".join(
        '        <prop oor:name="%s" oor:type="xs:string" oor:op="fuse"><value>%s</value></prop>' % (k, escape(v))
        for k, v in roles.items())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<oor:component-data %s oor:name="VCL" oor:package="org.openoffice">\n'
            '  <node oor:name="DefaultFonts">\n'
            '    <node oor:name="en" oor:op="fuse">\n%s\n    </node>\n  </node>\n'
            '</oor:component-data>\n' % (OOR, props))


def writer_xcu():
    names = {"Standard": _first(data.SANS_BODY), "Heading": _first(data.SANS_HEAD),
             "List": _first(data.SANS_BODY), "Caption": _first(data.SANS_BODY),
             "Index": _first(data.SANS_BODY)}
    props = "\n".join('    <prop oor:name="%s" oor:op="fuse"><value>%s</value></prop>' % kv
                      for kv in names.items())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<oor:component-data %s oor:name="Writer" oor:package="org.openoffice.Office">\n'
            '  <node oor:name="DefaultFont">\n%s\n  </node>\n</oor:component-data>\n' % (OOR, props))


def chart_xcu():
    values = " ".join(_long(c) for c in data.SERIES_LIGHT)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<oor:component-data %s oor:name="Chart" oor:package="org.openoffice.Office">\n'
            '  <node oor:name="DefaultColor">\n'
            '    <prop oor:name="Series" oor:op="fuse"><value>%s</value></prop>\n'
            '  </node>\n</oor:component-data>\n' % (OOR, values))


def common_xcu():
    """Font replacement table: Office / Mac names -> open equivalents.

    Verified on 26.2: LibreOffice reads only the first name of SubstituteFont
    (no fallback list), and an entry without `Always` never fires because
    fontconfig always offers *some* substitute first. So the entries are
    single names with Always=true; an installed original would be overridden
    too. The fontconfig file (fontconfig_conf) is the better path: it keeps
    an installed original, and carries the whole fallback chain."""
    pairs = []
    for name, subs, _kind in data.REPLACEMENTS:
        pairs.append(
            '      <node oor:name=%s oor:op="replace">\n'
            '        <prop oor:name="ReplaceFont"><value>%s</value></prop>\n'
            '        <prop oor:name="SubstituteFont"><value>%s</value></prop>\n'
            '        <prop oor:name="OnScreenOnly"><value>false</value></prop>\n'
            '        <prop oor:name="Always"><value>true</value></prop>\n'
            '      </node>' % (quoteattr(name), escape(name), escape(subs.split(';')[0])))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<oor:component-data %s oor:name="Common" oor:package="org.openoffice.Office">\n'
            '  <node oor:name="Font">\n    <node oor:name="Substitution">\n'
            '      <prop oor:name="Replacement" oor:op="fuse"><value>true</value></prop>\n'
            '      <node oor:name="FontPairs">\n%s\n      </node>\n    </node>\n  </node>\n'
            '</oor:component-data>\n' % (OOR, "\n".join(pairs)))


def fontconfig_conf():
    """The same table as a fontconfig file. `accept` means: the substitutes
    come after the requested family, so an installed original still wins and
    the chain is walked in order."""
    rows = []
    for name, subs, kind in data.REPLACEMENTS:
        rows.append("  <!-- %s: %s -->\n  <alias binding=\"same\">\n    <family>%s</family>\n"
                    "    <accept>\n%s\n    </accept>\n  </alias>"
                    % (name, "metric-compatible" if kind == "metric" else "closest open design",
                       escape(name), "\n".join("      <family>%s</family>" % escape(f)
                                                for f in subs.split(";"))))
    return ('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
            '<!-- Norvi Office design pack: open equivalents for Office and Apple font names.\n'
            '     Generated by design-pack/build.py from design_data.REPLACEMENTS. -->\n'
            '<fontconfig>\n%s\n</fontconfig>\n' % "\n".join(rows))


FACTORIES = (("com.sun.star.text.TextDocument", "writer.ott"),
             ("com.sun.star.sheet.SpreadsheetDocument", "calc.ots"),
             ("com.sun.star.presentation.PresentationDocument", "impress.otp"))


def setup_xcu():
    """Default templates: File > New uses these."""
    nodes = "\n".join(
        '    <node oor:name="%s" oor:op="fuse">\n'
        '      <prop oor:name="ooSetupFactoryTemplateFile" oor:op="fuse">'
        '<value>%%origin%%/defaults/%s</value></prop>\n    </node>' % kv
        for kv in FACTORIES)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<oor:component-data %s oor:name="Setup" oor:package="org.openoffice">\n'
            '  <node oor:name="Office">\n  <node oor:name="Factories">\n%s\n  </node>\n  </node>\n'
            '</oor:component-data>\n' % (OOR, nodes))


# Office/Apple font names are substituted by the fontconfig file (fontconfig_conf), which keeps an
# installed original. common_xcu's replacement table needs Always=true and would override it, so the
# extension does not ship it.
GENERATED_CONFIG = {"VCL.xcu": vcl_xcu, "Writer.xcu": writer_xcu, "Chart.xcu": chart_xcu,
                    "Setup.xcu": setup_xcu}
ASSETS = HERE / "assets"
STATIC_CONFIG = ("Paths.xcu", "Jobs.xcu", "ProtocolHandler.xcu")
PYTHON = ("design_pack.py", "ribbon_commands.py")
PLAIN_PY = ("chart_styles.py", "table_styles.py")


def manifest(config_names, python_names):
    rows = ['  <manifest:file-entry manifest:full-path="%s" manifest:media-type="%s"/>'
            % (n, CONFIG_TYPE) for n in config_names]
    rows += ['  <manifest:file-entry manifest:full-path="%s" manifest:media-type="%s"/>'
             % (n, PYTHON_TYPE) for n in python_names]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<manifest:manifest xmlns:manifest="http://openoffice.org/2001/manifest">\n%s\n'
            '</manifest:manifest>\n' % "\n".join(rows))


def stage(target, templates=True, fonts=None, scratch=None):
    """Write the extension tree into `target` (an existing empty directory)."""
    src = HERE / "extension"
    for name in STATIC_CONFIG + PYTHON + PLAIN_PY + ("description.xml",):
        shutil.copy2(src / name, target / name)
    for name, make in GENERATED_CONFIG.items():
        (target / name).write_text(make(), encoding="utf-8")
    (target / "META-INF").mkdir()
    (target / "META-INF/manifest.xml").write_text(
        manifest(sorted(list(GENERATED_CONFIG) + list(STATIC_CONFIG)), PYTHON), encoding="utf-8")
    shutil.copy2(HERE / "design_data.py", target / "design_data.py")
    (target / "themes").mkdir()
    (target / "palettes").mkdir()
    for name in data.THEMES:
        display = data.theme_display(name)
        (target / "themes" / (display + ".theme")).write_text(data.theme_xml(name), encoding="utf-8")
        (target / "palettes" / (display + " Colors.soc")).write_text(data.palette_soc(name),
                                                                     encoding="utf-8")
    if templates:
        # Committed, generated templates: the package build runs no LibreOffice and stays reproducible.
        for folder in ("templates", "defaults"):
            shutil.copytree(ASSETS / folder, target / folder)
    else:
        (target / "templates").mkdir()
        (target / "defaults").mkdir()
    if fonts:
        (target / "fonts").mkdir()
        for font in sorted(Path(fonts).glob("*")):
            if font.suffix.lower() in (".ttf", ".otf"):
                shutil.copy2(font, target / "fonts" / font.name)
        licenses = HERE / "fonts/licenses"
        if licenses.is_dir():
            shutil.copytree(licenses, target / "fonts/licenses")


def regenerate_templates(scratch=None):
    """Maintainer step: render the templates with headless LibreOffice into assets/ (then commit them)."""
    with tempfile.TemporaryDirectory(prefix="norvi-design-templates-") as tmp:
        out = Path(tmp) / "out"
        (out / "templates").mkdir(parents=True)
        (out / "defaults").mkdir()
        subprocess.run([sys.executable, str(HERE / "scripts/make_templates.py"), "--out", str(out),
                        "--scratch", str(scratch or Path(tmp) / "lo")], check=True)
        for folder in ("templates", "defaults"):
            shutil.rmtree(ASSETS / folder, ignore_errors=True)
            shutil.copytree(out / folder, ASSETS / folder)
    return ASSETS


def build(output, templates=True, fonts=None):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="norvi-design-stage-") as tmp:
        target = Path(tmp) / "oxt"
        target.mkdir()
        stage(target, templates=templates, fonts=fonts, scratch=Path(tmp) / "lo")
        if output.exists():
            output.unlink()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for path in sorted(target.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(target).as_posix())
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--no-templates", action="store_true")
    parser.add_argument("--regenerate-templates", action="store_true",
                        help="render the templates into assets/ with headless LibreOffice, then build")
    parser.add_argument("--fonts", type=Path, help="directory with fetched font files to bundle")
    parser.add_argument("--fontconfig", type=Path, help="also write the fontconfig alias file here")
    args = parser.parse_args()
    if args.regenerate_templates:
        regenerate_templates()
    if args.fontconfig:
        args.fontconfig.parent.mkdir(parents=True, exist_ok=True)
        args.fontconfig.write_text(fontconfig_conf(), encoding="utf-8")
    print(build(args.output, templates=not args.no_templates, fonts=args.fonts))
