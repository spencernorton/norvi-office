# Norvi design pack (experimental)

An optional LibreOffice extension, `NorviDesign.oxt`, that brings the look of
documents closer to Pages, Keynote and current Word: fonts, colour themes,
chart styles, table styles and templates. It is configuration, Python and
generated templates on top of the unmodified engine. Nothing here is wired
into the Debian package yet.

```sh
python3 fonts/fetch_fonts.py /tmp/norvi-fonts          # pinned, checksum-verified OFL fonts
python3 build.py dist/NorviDesign.oxt --fonts /tmp/norvi-fonts --fontconfig dist/30-norvi-office-fonts.conf
python3 build.py dist/NorviDesign.oxt --no-templates   # skip the headless LibreOffice step
python3 gallery/render.py --help                       # before/after renders, see gallery/
```

`design_data.py` is the single source for palettes, themes, font tables and
defaults; `build.py` turns it into registry files, themes, palettes and the
fontconfig file, and runs `scripts/make_templates.py` (headless UNO, private
profile) for the templates. `extension/ribbon_commands.py` handles the commands of
Writer's style buttons on the Norvi ribbon (`dev.norvi.ribbon:`): it applies a
style through Writer's own `.uno:StyleApply` and reports which style the cursor
is in, which Writer's own style commands never tell a ribbon button. Tests: `tests/test_design_pack.py`, run by
`scripts/check.sh`; the real-office ones skip when LibreOffice or python3-uno is
missing, or with `NORVI_SKIP_LO=1`.

## What each part does, and how it was verified on LibreOffice 26.2.7

| Part | Mechanism | Verified |
| --- | --- | --- |
| Template folder `Norvi` (Report, Letter, Brief, Budget, Aurora, Paper, Studio) | `Paths.xcu` adds `%origin%/templates` to the Template path | listed by the template service in a fresh profile |
| Default template for File > New (Writer, Calc, Impress) | `Setup.xcu`, `ooSetupFactoryTemplateFile` = `%origin%/defaults/...` | new Writer has Inter 10.5 pt, new Calc has the Norvi cell styles, new Impress uses the Paper masters |
| Default fonts per module | `VCL.xcu` (`DefaultFonts/en` candidate lists), `Writer.xcu` (`DefaultFont`) | Writer, Calc defaults read back as Inter |
| Chart default series colours | `Chart.xcu`, 12 colours | read back from the configuration |
| Font replacement table | `Common.xcu` (`Font/Substitution`) | works only with single names and `Always=true`; see below |
| Fontconfig aliases | `build.py --fontconfig`, for `/etc/fonts/conf.d` | `fc-match` and a .docx render |
| Colour themes | LibreOffice reads `<profile>/user/themes` only; the startup job copies them | LibreOffice opens the files at start; a theme set on a master through the API reads back |
| Colour palettes | `Palette` path in `Paths.xcu` | files in the extension, same mechanism as the live-tools pack |
| Extra fonts | not read from an extension; the job copies them into `<profile>/user/fonts` | present in the font list in the first session |
| Table styles | Calc's `TableAutoFormats` API writes the profile's `autotbl.fmt`, which Writer shares | `table.autoFormat("Norvi Accent")` in Writer after one restart |
| Chart styles | `extension/chart_styles.py` | nine chart kinds, five presets, Calc, Writer and Impress charts |

### Things that did not work, or need care

* Extensions cannot register fonts or themes declaratively; the media types do
  not exist in 26.2. The startup job copies them into the profile.
* The replacement table ignores everything after the first name in
  `SubstituteFont`, and an entry without `Always` never fires because
  fontconfig always offers some substitute first. So the table has single
  names and `Always=true`, which also overrides an installed original. The
  fontconfig file keeps an installed original and carries the whole chain; it
  is the better path and needs a system file.
* Variable fonts work (Source Serif 4, Gelasio, Plus Jakarta Sans). Figtree did
  not: LibreOffice names its default instance "Figtree Light", so it was dropped.
* Writer lists new table styles only after a restart.

## Using the modules

`extension/chart_styles.py`: `apply_chart_style(chart_document, preset, *, dark=False, accent=None, background="auto", text_scale=1.0)`
with presets `clean`, `soft`, `bold`, `mono`. It is dependency free and
import-safe; the Norvi agent bridge can load it from this extension's
directory (the extension is located with `PackageInformationProvider` and the
directory added to `sys.path`, as `design_pack.py` does).

`extension/table_styles.py`: `install_calc_autoformats(ctx)`,
`install_cell_styles(calc_doc)`, `install_writer_table_styles(writer_doc)`,
`apply_writer_table_style(table, "Norvi Banded")`.
