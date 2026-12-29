# Norvi Office

A maintained presentation and integration layer for LibreOffice on Ubuntu 26.04.
The official LibreOffice engine stays unmodified. Ubuntu supplies engine and
security updates; the signed Norvi APT channel supplies our UI updates.

The package provides the approved Office icon, an icon for each of Writer, Calc,
Impress, Draw, Base and Math, a line-only loading prompt, a configuration extension and
dormant experimental native glass components.
The source release includes the complete qualification harness. The glass adapter is qualified against
LibreOffice 26.2.6.3 and 26.2.7.3 and GNOME 50 only and is not enabled by normal launches.

## Build and check

```sh
scripts/check.sh
python3 scripts/build.py --output out/candidate
```

Build dependencies: Python 3, dpkg-dev, a C compiler, pkg-config and GTK 3 headers.
Native qualification also needs LibreOffice GTK3, Python UNO, AT-SPI, Pillow,
GNOME Shell and an isolated display. See docs/release.md for the complete CI path.

## Install and remove

Candidate enrollment is explicit. Once the approved package is available:

```sh
sudo apt install norvi-office
norvi-office-integrate --install
```

The package adds an Office suite launcher. The second command opts the current
user's seven module shortcuts into our presentation. Existing shortcuts are
backed up. Package updates change the shared runtime without freezing a copy
inside the user profile. No document profile is copied or overwritten.

```sh
norvi-office-integrate --uninstall
sudo apt remove norvi-office
```

Remove the shortcut integration before removing the package. A previous preview
installation must be restored with its existing uninstall command first; the
new integration refuses to overwrite it. Saved documents are unaffected.

## Components and compatibility

### Agents in your documents

`norvi-office-mcp` is an MCP server (standard input and output) that lets AI
agents work on documents open in Office through the agent bridge inside the
Norvi profile. Register it with the agents you use:

```sh
norvi-office-mcp install claude --apply       # Claude Code, and Helios's Claude sessions
norvi-office-mcp install codex --apply
norvi-office-mcp install helios --apply       # Helios's Kimi, Muse and OpenRouter sessions
norvi-office-mcp install antigravity --apply  # Antigravity's agy, the Gemini that Helios runs
norvi-office-mcp install gemini --apply       # the Gemini CLI
norvi-office-mcp install opencode --apply
norvi-office-mcp config json                  # prints the entry for other clients
```

Without `--apply`, `install` shows only the entry it would add. It keeps
everything else in the agent's settings file and leaves an owner-only backup
beside it. Office Settings > Agents shows which agents have Norvi Office and
sets up the others.

The first request for a document shows a bar at the top of its window naming
the agent, with Allow, Read only, Allow all documents and Deny. The ribbon's
Extensions tab (or Agent Access in Tools > Add-ons) switches between asking,
allowing every document and off, and allows agent scripts; the tab shows the
current choice. Each agent step is one undo step. See `norvi-office/experiments/agent-bridge/README.md` for the
tools, the safety model and the qualification.

### Documents, fonts and motion

The Norvi profile also carries the design pack: default fonts, chart palette
and styles, table and cell styles, colour themes and the Norvi templates
(File > New starts from them). The package installs four open fonts and a
fontconfig file that substitutes open equivalents for Office and Apple font
names when the original is not installed. The direct desktop integration
enables a small Shell extension that fades Office's menus and popups; it loads
at the next login.

### Direct desktop opt-in

The explicit desktop integration launches the actual applications on the
current GNOME session. It starts no nested Shell or Devkit viewer and accepts
real document paths/URLs from the normal suite shortcuts and file associations.
A separate persistent Norvi profile retains its settings across launches;
the original LibreOffice profile is preserved. The shared native command broker
routes each header to its own frame when several documents or modules are open.
Office Settings > General can keep Office ready: it then starts at login without
a window, and the first document opens as fast as a second one.
When that profile is closed, a presentation update replaces its owned
extension package, retaining a backup, and the ribbon layouts this runtime
wrote itself. A layout the user changed, settings and documents are kept.
Open applications defer that update until they close normally.
The integration creates normal desktop and application-menu entries for Writer,
Calc, Impress, Draw, Base, Math and the Office start center. When replacing a
managed design preview, it retires only unchanged preview shortcuts. Open
preview applications, their runtimes and documents are preserved. Uninstalling
the native integration restores those preceding shortcuts.

The suite follows the desktop's accent colour (Settings → Appearance). Selection,
the active tab, default buttons, Base's section bars and the glow behind the
header change as soon as the accent does. The matching dark GTK theme and the few ribbon icons drawn in
the accent follow at the next start of the suite. Purple is the original
Norvi lavender, also used when the desktop has no accent setting.

Writer's Home tab has a button for each main style of the default template:
Body Text, Heading 1 to 3, Title, Subtitle, Quote, Code, Emphasis, Strong,
Caption and Default. Each shows a sample in that style's font, and the one for
the cursor's style shows pressed. The buttons use the width the window has and
give way in pairs from the end as it narrows; the Styles menu beside them always
lists every style. The Extensions tab groups agent access, access to this
document, the access switch and agent scripts, and extensions. Other
extensions' buttons follow them.

The current direct-host source keeps application pixels opaque. Native
compositor masking and experimental client alpha are disabled while matching
layout boundaries to the actual painted pixels remains unproven. A synchronous
geometry report or a full GTK redraw does not prove that match. This source is
not a completed suite redesign. Shared artwork now covers the audited Home and
Insert command sets in Calc, Writer and Impress; see
[the source coverage receipt](docs/command-artwork.md).
See [desktop qualification](docs/desktop-qualification.md) for the module and
acceptance gaps before installing a new candidate.

After locally qualifying a candidate, install the user integration with
`python3 scripts/install_native_desktop.py /path/to/candidate.deb`.
The native header and ribbon require no desktop restart. Enrollment keeps the
experimental compositor disabled, including any older cached Office extension.
Replacing files does not reload that extension on GNOME 50, so enabling its
preceding shader could affect new clients. Existing open work is preserved.
Restore the preceding launchers with `norvi-office-native-uninstall`; profiles
and documents remain, and open applications can be closed normally.
Restore the native integration before using an older preview removal command.
Removal preserves deleted managed entries as well as saved work; edited or
replaced entries stop removal so their contents can be reviewed. To enroll only
the application-menu entries, pass `--no-desktop-shortcuts` to the installer.
This is an opt-in desktop qualification path, not automatic stable promotion.

### Native Mac design trial

The source can prepare an isolated trial for an official macOS LibreOffice
bundle whose Calc notebookbar matches the pinned source. It reuses the grouped
Calc layout and shared command artwork with native Aqua controls and shortcuts.
The GNOME glass adapter is unavailable on macOS; this does not qualify a glass
release or a completed redesign across all modules.

```sh
python3 norvi-office/experiments/macos/prepare.py --app-bundle /path/to/LibreOffice.app --output /path/to/new-trial --appearance dark
```

Preparation launches nothing and changes neither the application nor the normal
profile. Its receipt includes the explicit `unopkg` installation arguments for
the fresh trial profile. Install that preset before opening its module entries
under `Applications`. All runtime commands preserve document recovery and set
`PYTHONDONTWRITEBYTECODE=1` to keep signed application resources unchanged.
Dark and light variants use the corresponding official Sifr resources and
the approved command paths. Save work before closing; trial documents and
profiles are never removed automatically.

### Visible Linux design preview

The normal Office launcher currently enables the loading prompt and icon only.
It does not display the experimental header, ribbon or glass. The separate
visual-preview launcher opens the real LibreOffice controls in a private visible
GNOME workspace, with a fresh document profile and fictional example document:

```sh
python3 norvi-office/experiments/preview/launch.py --app calc
python3 norvi-office/experiments/preview/launch.py --app writer
```

Install clearly named **Office Preview — Calc** and **Office Preview — Writer**
desktop icons and application entries with `python3 scripts/install_visual_preview.py`. Remove
those entries with `norvi-office-preview-remove`; saved preview documents remain.

It requires the installed Norvi Office package, the matching official Sifr
package, GNOME Shell's Devkit, PipeWire, WirePlumber and the user's existing Blur My Shell extension.
The preview uses its own video policy manager, without opening hardware audio,
Bluetooth or camera monitors. Launch readiness requires the outer desktop viewer
to be mapped with an active video stream; an inner screenshot alone does not pass.
The Calc preview includes the study's grouped ribbon, command artwork and labels,
and hides the sidebar. Icons are derived locally from the installed official
theme; both Calc and Writer use the shared Home command artwork. Theme files are
not vendored in the release. Tab changes trigger layout observations immediately;
the native titlebar stays glass while the ribbon boundary is revalidated. A
stopped geometry bridge still expires to an opaque fallback. The workspace follows the desktop's
animation preference. Save and close documents using their own window controls
before closing the outer preview workspace. Workspaces are retained under the
user's state directory; they never replace the normal LibreOffice profile.

The startup UI is the supported runtime in this initial release. The native
header, glass boundary, ribbon adapter, optional document tools and warehouse
model remain experimental. They are included for reproducible qualification,
not activated by package installation. The document-tools extension requires
an explicit, expiring per-document grant before an AI client can edit.

Unknown LibreOffice versions use the normal engine without the experimental
native adapter. The package does not pin or replace official engine packages.
Our scheduled upstream check records their installed versions and runs the
compatibility gates. No background job changes the user's document profile.

LibreOffice is a project of The Document Foundation. This is an independent UI
layer. Original licenses and upstream branding are retained. The Sifr icon theme remains owned and licensed by its upstream APT package. The generated Office
icon's prompt, model, seed and checksum are included beside its source PNG, and
each application icon's generator, prompt and checksums are in `assets/apps/provenance.json`.
