# Changelog

## 1.8.1 — High contrast, updates and small repairs

- **High contrast works.** With the desktop's high contrast on, Office now
  keeps the desktop's own theme and colours. It used to force its dark theme,
  which hid the text of coloured cells. Windows that are already open keep
  their look until Office is closed.
- **The first start after an update is as fast as any other.** The desktop
  integration brings the profile up to date when it is installed; the first
  start used to do it and took about 2.5 seconds longer. If a document is open
  at that moment, the next start does it as before.
- **Keep Office ready** also works when only Base has been opened so far.
- Opening a second document no longer waits for the first one's window.
- Duplicates (Calc, Data tab) and Change Master Page (Draw, Layout tab) have
  icons, and the main menu's button keeps its rounded shape while open.

## 1.8.0 — Faster, cleaner starts

- **Office opens sooner.** Timed side by side with 1.7.3 on the same machine,
  the first window appears after about 60 % of the time and a second
  document's after about half; the whole start is 14 to 19 % shorter. The
  launcher starts Office before it loads its own loading prompt, remembers the
  engine's version until a package update and no longer unpacks the icon theme
  on every launch. The design pack's start job opened a hidden spreadsheet at
  each start to look for its table styles; it now does so once per version.
- **No half-drawn window.** LibreOffice shows its window first and then loads
  and paints in steps, with font boxes floating over the page before the
  ribbon arrives. The window now opens plain and the finished document fades
  in once. A slow load shows its progress after two seconds. With the
  desktop's animations off there is no fade.
- **Keep Office ready** (Office Settings > General) starts Office at login
  without a window, so the first document opens as fast as a second one. It
  is off by default and uses about 160 MB.
- **The loading prompt closes.** Behind a maximised window it never finished
  fading out, stayed open and kept its launcher running; with the start centre,
  or a question such as the text import dialog, it stayed for 20 seconds.
- **An update no longer switches Office motion off.** Your choice is kept, and
  Office Settings shows the state the desktop really uses. If an earlier
  update switched it off, turn on Smooth motion once in Office Settings >
  Appearance.
- **The header is steadier and works from the keyboard.** Its buttons no
  longer switch off and on in the background. From the main menu (F10, then
  Escape), Tab and Shift+Tab reach every button.
- **Fixed a rare crash** when another program closed a document while the
  header was updating itself.
- Helper processes end with Office, opening a file that asks a question no
  longer blocks the program that opened it, and Office Settings keeps a width
  at which every choice can be read.

## 1.7.3 — Readable links and Save As names

- **Links in cells and slides are readable on a dark desktop.** LibreOffice
  draws them in the desktop theme's link colour, which is near white on a dark
  desktop, so a link pasted into a sheet disappeared on the white page. They
  are now violet on every desktop. A colour chosen under Application Colours
  still wins.
- **Typing in Save As goes into the name.** After a click on a folder, a place
  or the file type, GTK sent the next letters to its file search. In a Save
  dialog they now continue the name. A suggested name is replaced, a half-typed
  one continues where it was. The search button, shortcuts and the Open dialog
  work as before.
- **Office Settings says when a new default format applies.** LibreOffice reads
  "New documents are saved as" when it starts, so the three rows now carry the
  note "Takes effect after Office restarts".

## 1.7.2 — Helios, Gemini and opencode on the Agents page

- **Helios has a row of its own.** Office Settings > Agents shows whether
  Norvi Office is among the tools Helios shares with the agents it runs that
  have no tool settings of their own (Kimi, Muse and OpenRouter), and Set up
  adds it. Helios takes each tool's definition from Claude Code's settings, so
  Set up registers Claude Code first when it needs to. It writes nothing if
  Helios could not load the entry, because one entry Helios refuses would cost
  those agents every shared tool.
- **Gemini includes Antigravity.** The Gemini row, which was Gemini CLI, now
  finds Antigravity's `agy`, the Gemini that Helios runs, which keeps its own
  list of tools. The row shows Set up when every Gemini installed has Norvi
  Office, and Set up adds it where it is missing.
- **opencode is found where its installer puts it** (`~/.opencode/bin`), which
  is not on the desktop's PATH.
- **Previews of `norvi-office-mcp install` no longer show other tools'
  settings.** The dry run printed the whole list it would write, including the
  environment of every other server in the file, which often holds API keys. It
  now prints only the entry it adds. A write replaces the file in one step,
  keeps its permissions and leaves an owner-only backup; a new file is
  readable by its owner only. `install` also takes `helios` and `antigravity`.

## 1.7.1 — Smoother window resizing

- **Resizing no longer waits on the disk.** While a Writer or Calc window
  resized, the header rewrote a diagnostics file on every frame, and each safe
  write flushed the disk: about 10 ms on an encrypted drive, more than a whole
  frame at 120 Hz. On the desktop it now writes none, and it reports the
  window's size from its timer, without waiting for an answer, instead of on
  every frame.
- **Nothing listens for layout changes unless something reads them.** The
  geometry relay for the experimental compositor glass stays idle until that
  experiment is switched on. Before, it asked every application to report each
  widget that moved, which during a resize is every widget.
- In the lab, at 4K and 120 Hz, Office now follows a resize as closely as stock
  LibreOffice does. What remains is LibreOffice drawing a 4K window in software.

## 1.7.0 — Office Settings

- **The settings gear opens Office Settings.** A settings window in the style of
  the desktop's own: eleven sections in a sidebar (General, Appearance, Saving &
  Files, Writer, Calc, Impress & Draw, Language & Proofing, Privacy & Security,
  Printing & PDF, Agents, Advanced) and 172 settings in plain language, with
  search across all of them. Each one changes the setting LibreOffice itself
  uses, so nothing is lost by using it instead of the Options dialog, which
  stays one click away in Advanced.
- **Changes show at once.** Formatting marks and what Writer and Calc show also
  change in documents already open. Impress and Draw read their settings when
  Office starts, and their section says so. Settings that need a restart say
  that too. Settings that each document keeps for itself, such as Calc's
  calculation options, stay with the document.
- **Agents in one place.** The Agents section shows the access switch, agent
  scripts, every open document's access, and which agents are set up on this
  computer, with a button to set up another. Turning access down applies at
  once; turning it up still asks in Office first.
- **A shorter Options dialog.** LibreOffice's options hide 19 pages that do not
  apply here: Basic IDE, VBA, Writer/Web, Base, Internet and the Asian layout
  pages. A switch in Office Settings brings them back.
- **Updates no longer wait for a restart.** Office can keep running with no
  window open, and an update then waited until it was restarted. Opening Office
  now closes such an idle copy first when an update is waiting. An Office with
  anything open is never closed.

## 1.6.1 — Standard window buttons and the desktop's settings gear

- **Window buttons look like every other app's.** Minimise, maximise and close
  are now drawn by the desktop theme (Yaru on Ubuntu). They are round and grey
  in the active window and plain glyphs in an inactive one, exactly as in other
  GTK and libadwaita apps. The custom thin glyphs, the red close hover and the
  divider before them are gone.
- **Settings uses the desktop's gear.** The header's Settings button shows the
  icon theme's gear, the same one Helios shows, instead of a hand-drawn one.

## 1.6.0 — Native style buttons and a finished Extensions tab

- **Writer's styles are ribbon buttons.** The fixed preview box that scrolled at
  any window size is gone. Body Text, Heading 1 to 3, Title, Subtitle, Quote,
  Code, Emphasis, Strong, Caption and Default each have a button with a sample
  in that style's font from the default template. The button for the cursor's
  paragraph style, and its character style, shows pressed. A second click on
  Emphasis or Strong takes it off again. The buttons use the width the window
  has: twelve at 1920 px, six at 1440 px. They give way in pairs from the end,
  and the Styles menu beside them always lists every style, with a check by
  the current one, then Manage Styles, New Style from Selection and Update
  Selected Style.
- **The Extensions tab has icons and groups.** Agent access, access for this
  document (Allow here, Read only, Stop here), the Ask / All documents / Off
  switch and Agent scripts, then Extensions, Add-on menus and Get more. The
  switch and Agent scripts show the current setting, whichever menu or bar
  changed it, and this document's buttons grey out while access is off.
  Other extensions' buttons follow. Calc, Writer, Impress and Draw share the
  layout.
- **Access rules are unchanged.** The ribbon's buttons stand for the menu
  commands and never carry the access bar's key, so raising access from the
  ribbon asks first, as the menu does; lowering it never asks. The ribbon skips
  the notes that follow a change from the menu, because it shows the new state.

## 1.5.0 — Agents in your documents, smoother motion, finished-looking documents

- **Agents can work in open documents.** The new agent bridge gives any MCP
  agent (Claude Code, which Helios runs; Codex; Gemini CLI; opencode) 26 tools
  that act live on Writer, Calc, Impress and Draw: Markdown-aware editing,
  formatting, tables, Excel-style formulas with results, charts, pivot tables,
  slides and shapes, comments and tracked changes, exports and page renders.
  The first time an agent touches a document, a bar at the top of its window
  asks Allow, Read only, Allow all documents or Deny. Each agent step is one
  Ctrl+Z, and Writer edits can arrive as tracked suggestions. The MCP server is
  `norvi-office-mcp`; `norvi-office-mcp install claude --apply` registers it.
- **Access stays the user's decision.** Only the bar's own buttons change access
  in one click. Allowing from the menu, or from anything else that dispatches
  the bridge's commands (such as a link in a document), first asks "Let
  agents…?", as does turning access back on after Off, and lowering access
  never asks. A choice for one document wins over Allow all documents. Opening
  an already-open document grants nothing. Agents run only commands Office
  lists, and cannot follow links, run macros or set links that run code.
  Python scripts stay off until the user allows them and confirms the warning.
- **Motion.** Menus, dropdowns and tooltips fade in over 120 ms instead of
  appearing at full opacity, mouse-wheel scrolling glides (pixel-smooth in
  Writer and Impress), control states transition, and the loading card fades
  out as the window appears. The popup motion is a Shell extension that the
  desktop integration enables; it loads at the next login.
- **Documents that look finished.** Modern default fonts, a validated
  12-colour chart palette and chart styles, table and cell styles, six colour
  themes and seven templates (Report, Letter, Brief, Budget and the Aurora,
  Paper and Studio decks), with File > New starting from them. Four open
  fonts are installed (Source Serif 4, Gelasio, Plus Jakarta Sans, Selawik),
  and a fontconfig file substitutes open equivalents for Office and Apple font
  names while keeping any installed original.
- **No lingering busy cursor.** Opening a module while Office was already
  running left GNOME's busy cursor up for its 15 s timeout. The launchers now
  rely on Office's own loading card instead.

## 1.4.4 — Sharp application icons at every size

- The application icons looked soft in the dock and menus. Each launcher named
  one 512 px file, which the shell shrank on every draw with a fast filter.
  Every icon now ships pre-rendered at each theme size from 16 to 512 px, and
  the launchers name the themed icon, so the dock draws the 64 px image as it
  is: measured about 1.3 to 2.5 times sharper.
- The direct desktop integration installs the sizes in the user's icon theme,
  refreshes an existing icon cache, and removes them on uninstall. The package
  installs them system-wide. A module without every size keeps its file.

## 1.4.3 — Base's section bars follow the accent

- Base's Database, Tasks and Forms bars were the design study's violet-grey in
  every accent. They now take a muted tint of the desktop accent, kept as light
  as the original bar so LibreOffice's black titles stay at the same contrast,
  about 6.3:1. Purple keeps the original bar exactly.

## 1.4.2 — Qualified on LibreOffice 26.2.7

- Ubuntu's LibreOffice security update to 26.2.7 turned the suite back into
  plain LibreOffice, as designed for an engine it had not been checked on: the
  launcher and the header each accepted 26.2.6 only. Both now also accept
  26.2.7, from one list that a test keeps identical in the contract and the
  header.
- Checked on 26.2.7: the four official ribbon layouts the suite builds from
  are byte-identical to 26.2.6's, and Calc, Writer, Impress, Draw, Base and
  Math each open with the header, the grouped ribbon and the desktop accent,
  with no GTK warnings.

## 1.4.1 — LibreOffice's own colours follow a live accent change

- With the suite open, a new accent reached only what GTK draws: the header and
  its glow. The selection, the active tab's underline and the ribbon's
  background kept the old accent, because LibreOffice copies those colours and
  copies them again only when the widget inside its window reports a style
  change. After loading a new accent the header now reports one on every
  widget, and LibreOffice repaints in the new colour.

## 1.4.0 — The desktop accent colour, and a Base icon

- The suite follows the accent colour chosen in Settings. It was always purple:
  the launcher fixed the GTK theme to Yaru purple and the stylesheet fixed the
  lavender accent. Selection, the active tab's underline, default buttons,
  check boxes, the caret and the glow behind the header and ribbon now take the
  desktop accent, and change while the suite is open. The matching dark Yaru
  theme and the ribbon icons drawn in the accent follow at the next start.
- Purple keeps the approved lavender exactly; every other GNOME accent has a
  palette derived from GNOME's own colour. A desktop without the setting, or
  with an accent the suite does not know, keeps the lavender.
- Base has its own icon, a rose database in the same family. Only the start
  center keeps the Office icon.

## 1.3.0 — An icon for each application

- Writer, Calc, Impress, Draw and Math each have their own launcher icon, in one
  flat family of overlapping translucent shapes: a blue page, a green grid, an
  orange slide with a pie chart, golden shapes and a violet radical. Base and the
  start center keep the Office icon.
- Both the direct desktop integration and the packaged startup integration use
  them, in the application menu, on the desktop and in the dock. A module
  without its own icon falls back to the Office icon.
- Every icon's generator, prompt and checksums are recorded beside it, and the
  startup integration refuses an icon that no longer matches its record.

## 1.2.0 — Grouped Home tabs in Writer, Impress and Draw

- Writer, Impress and Draw open with the Home tab grouped like Calc's: a large
  Paste with icon-only Cut, Copy and Clone, rules between groups, and Find &
  Select at the right. Each fits a 1440 px window without the overflow chevron.
  Impress gains a New Slide button. Commands that left Home stay on their own
  tabs and in the menus: Writer's Insert group, text shadow and character
  spacing, text direction, vertical text, and the slide show buttons (the small
  button above Find & Select still starts the show).
- Each layout is built from the pinned official one. A profile that has its own
  ribbon for a module keeps it, and a module whose official layout is not the
  pinned one keeps LibreOffice's own ribbon.
- Writer's style gallery shows a style name on two lines in full.
- A command that only reports a state no longer shows an empty check box in
  menus, and side panel title bars keep their height.
- The header's line icons and window buttons are drawn at the monitor's scale,
  so they stay sharp at scale 2.
- Calc's Home tab keeps only its own rules after a narrow window is widened
  again, and no longer carries an empty indent group.
- The rules between groups are one height in every Home tab, Calc's first group
  is as wide as the other applications', and Calc's Formulas tab is centred in
  the card. The small buttons above Find & Select start at the group's left
  edge in Writer, Impress and Draw, as they do in Calc.
- Draw's fill colour sits in a field like the fill type beside it.
- A Base window no longer freezes the suite. The header asked Base which of its
  buttons apply three times a second from a second thread, which Base's
  controller cannot take: memory was corrupted and every open window stopped.
  The header now asks on LibreOffice's own main thread, in every application.
- Command artwork that changed since a profile's first start now shows.
  LibreOffice keeps each icon it has drawn in the profile and went on showing
  the old drawing; the launcher now clears those drawings whenever it replaces
  the icon package. Each profile is refreshed once on its next start.
- The header's helper process leaves when LibreOffice closes, instead of
  staying until the next start.
  When LibreOffice restarts itself in place ("Restart Now" after an option
  change), the helper waits for it, so the header's buttons work again as soon
  as it is back.
- The Zoom & Pan command in Draw and Impress uses the suite's line artwork,
  as on the small button above Draw's Find & Select.
- Opening Base first on a new profile no longer ends in a false "Office could
  not start" message.

## 1.1.0 — One look across the suite

- A suite stylesheet carries the approved Calc design study to every module on
  the dark desktop: header, tab row, ribbon card, fields, menus, dialogs, lists,
  side panels, scrollbars and the Start Center. It is loaded for the suite's own
  launch only; no theme, system file or LibreOffice file changes.
- Thin line icons for the header's menu, settings and window buttons, and a
  hairline under the title row.
- Calc's Home ribbon gains the study's group rules and padding. Impress and
  Draw open without the duplicate Drawing bar and quick-access bar, and Draw
  without the classic menu bar; every command stays in the header menu.
- Page, slide and Start Center wells share one colour. Classic toolbars in
  Base and Math use the ribbon's small icons. All of these are defaults that a
  user's own choice overrides.
- Existing profiles receive the current Calc ribbon on the next closed start,
  only while the installed ribbon is one this runtime wrote, with a backup.
- The package now depends on `fonts-inter`.
- A private visual lab (`scripts/visual_lab.sh`) captures every module, every
  ribbon tab, menus, a dialog, a save prompt and a narrow window in a headless
  session.

## 1.0.0 — Initial release candidate

- Approved Office icon and line-only startup presentation.
- User shortcut integration with shared APT runtime, restore and removal fallback.
- Configuration preset, optional document-tools extension and experimental
  native glass qualification sources.
- Reproducible Debian candidate, installed Writer/Calc acceptance and immutable
  release artifacts for signed candidate import.
