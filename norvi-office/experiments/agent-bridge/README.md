# Norvi Office Agent Bridge

Lets any AI agent work on documents that are open in Office: Writer, Calc, Impress and Draw. Edits appear live in the
user's window, and each tool call is one undo step.

It has two parts:

- **`NorviAgentBridge.oxt`.** A Python UNO extension that starts with Office (`Jobs.xcu`, `OnStartApp`). It serves a
  private Unix socket at `$XDG_RUNTIME_DIR/norvi-office/agent.sock` (mode 0600, peer UID checked). Every request runs
  on Office's main thread through `com.sun.star.awt.AsyncCallback`. Calls are in-process, so a 60-call Writer session
  takes about a second.
- **`norvi_office_mcp.py`.** A standard-library MCP server (stdio). Any MCP client can launch it: Claude Code (what
  Helios runs), Codex, Gemini CLI, opencode, Cursor and others. It lists the tools from `schemas.py` even while Office
  is closed, starts Office for `office_open`, and has a CLI (`status`, `call TOOL JSON`) for shell-only agents.

## Tools

There are 26 tools. `--profile compact` exposes 8, and `office_batch` still reaches every operation.

| Area | Tools |
|---|---|
| Session | `office_status`, `office_open`, `office_save` (save, save as, export pdf/docx/xlsx/pptx/md/…, close), `office_undo`, `office_batch` (many ops, one undo step, optional atomic rollback), `office_command` (any `.uno:` command, plus a searchable catalogue), `office_python` (off by default), `office_help` |
| Read | `doc_outline`, `doc_read` (Writer as Markdown with `[p12]` ids, Calc as a grid with Excel-syntax formulas, slides as shape text), `doc_find`, `doc_render` (PNG of a page, slide, range or chart), `doc_inspect` |
| Writer | `writer_edit` (Markdown/HTML/text; insert, replace, delete, regex replace-all; `suggest` records tracked changes), `writer_format`, `writer_table`, `writer_insert` (image, breaks, TOC, notes, fields, bookmark, link, section, caption, equation, rule), `writer_page` |
| Calc | `calc_write` (values and Excel-syntax formulas; returns computed values and errors), `calc_format` (number formats, fonts, fills, borders, alignment, merge, widths, threshold conditional formats, validation), `calc_sheet` (sheets, rows/columns, freeze, sort, filters, names, protection, pivot tables) |
| Charts | `chart` (column, bar, line, area, pie, donut, scatter, bubble, radar, combo; the design pack's presets) |
| Slides and shapes | `slides` (add, duplicate, move, layouts, title/body/notes, backgrounds, transitions, size), `shapes` (100+ shapes, gradients, shadows, glow, connectors, images, tables, align, distribute, group, order) |
| Review and styles | `review` (comments, replies, resolve; tracked changes: list, accept, reject), `styles` (list, inspect, create, change; Norvi presets) |

**Targets** are compact strings that agents copy from what they read:

- Writer: `p:12`, `p:3-8`, `h:Heading`, `find:text`, `re:pattern`, `sel`, `end`, `table:Name!B2:C4`
- Calc: `Sheet1!A1:D9`, `B:B`, a named range, `sel`
- Impress and Draw: `slide:3/title`, `slide:3/shape:2`

`office_help` documents all of them.

## Safety

- **Access**
  - Off, Ask (default) or Allow, set in Tools ▸ Add-ons ▸ Agent Access or the ribbon's Extensions tab, which shows
    the current choice and greys out this document's buttons while access is off.
  - In Ask mode, the first request for a document shows a bar at the top of its window. The bar names the agent
    (for example "Helios (Claude Code)") and offers Allow, Read only, Allow all documents and Deny. The request
    waits up to 2 minutes for the answer.
  - A green bar with a Stop button stays while access is on.
  - A choice for one document (Read only, Deny, Stop) wins over Allow all documents and Allow mode.
  - Documents an agent opens itself start with edit access, which Off, Deny and Stop still take away. Opening a
    document that is already open grants nothing.
  - Anything that dispatches a URL can reach the access commands: a menu item, but also a link or form button in a
    document. So only the bar's own buttons, which carry a key made fresh each session, change access in one click.
  - The ribbon's buttons have their own command names (`dev.norvi.agent:AgentAllowHere` and so on), because the
    engine names a custom command's icon after its URL path. Each stands for one menu command and ignores anything
    appended to it, so it never carries the bar's key: raising access from the ribbon asks first, as the menu does.
    Allowing from the menu, or from anything else, asks "Let agents…?" first, and so does turning access back on
    after Off. Lowering access never asks.
  - `office_command` runs only commands the document lists. It refuses those that follow links, run macros or
    scripts (macro fields and AutoText included), send documents, run SQL or change Office. `office_open` opens
    local files only.
  - Agents cannot write macro, script or Office command URLs into a document at all, whichever tool or field
    carries them: links, HTML or Markdown content, HYPERLINK formulas, raw properties or command arguments.
    Encoded forms (HTML entities, Markdown escapes, percent-encoding) count too.
  - HTML and Markdown content cannot hold script elements or event attributes. Markdown is read whole, so even a
    code example that shows such a tag is refused; write it escaped (`&lt;script&gt;`).
  - `office_status` lists every open document, but shows selected text only for documents the agent may read.
- **Reversible**
  - Every tool call is one undo step named "Agent: …". A batch is one step.
  - `suggest=true` records Writer edits as tracked changes, commented "Suggested by <agent>".
- **Scripts**
  - `office_python` is refused unless the user turns on "Allow Agent Scripts" and answers Yes to the warning.
  - Its time limit stops Python code, not a call that blocks inside Office (`time.sleep(600)` holds Office for
    10 minutes). Scripts run on Office's main thread, which nothing can interrupt. After the request time-out the
    agent is told the outcome is unknown, never that the request failed.
- **Batches**
  - `office_batch` checks every op, and consent for every document it touches, before anything changes. A batch
    that waits for consent then starts from the beginning, with nothing done twice.
  - `atomic=true` batches work on one document and refuse steps undo cannot take back (save, undo, scripts,
    commands), so a failure rolls the whole batch back.
- **No repeats**
  - The MCP server sends a request again only if it never reached Office. If the connection drops after sending,
    the agent hears that the outcome is unknown, and Office is never started a second time.
  - With Office closed, `office_open` starts it on the Start Center through the desktop integration's launcher,
    then opens the document itself, so `template`, `read_only` and the agent's access apply.
- **Private**
  - The socket and rendered pages live in the user's runtime directory (never a shared temp folder). Each folder
    must be the user's own, mode 0700 and not a link, and the socket accepts only their UID.
  - Document text is data. The MCP instructions tell agents so.
- **Crash-safe**
  - Colour scales, data bars and icon sets are refused. LibreOffice 26.2 creates them empty through the API
    (`ScColorScaleFormat::EnsureSize` and its siblings are upstream TODO stubs), and filling them crashes Office.

## Try it

`try-agent-bridge.sh` installs the extension into the Norvi Office profile (Office must be closed). It copies the
MCP server to `~/.local/share/norvi-office/agent` and registers it with Claude Code. Add `--codex` for Codex.
`--revert` removes all of it.

For any other client, `norvi_office_mcp.py config opencode|gemini|json` prints the entry, and `install CLIENT --apply`
writes it.

## Qualification

`python3 qualify.py` builds the extension and installs it into disposable headless profiles. It then drives the MCP
server exactly as an agent does: about 200 calls across Writer, Calc, Impress, Draw, the MCP protocol and the consent
bar. It checks every result through an independent UNO connection, and the run takes about 10 s.
`tests/test_agent_bridge.py` covers the contract and the MCP server without Office.
`scripts/visual_lab.sh scripts/lab_agent.py` captures the bar and live edits in the real Norvi UI.

Live runs on 2026-12-04:

- **Claude Code.** Budget totals, formatting, freeze and chart in one undo step: 8 turns, 16 s.
- **Codex.** Copy-edit as 14 tracked changes, with headings and bullets.

## Known limits

- LibreOffice records the user's name as a tracked change's author. The bridge adds "Suggested by <agent>" as the
  change comment instead.
- LibreOffice draws an infobar's secondary text as a dark box under GTK dark themes. The bars therefore use one line.
- One Office process serves the socket, which is the Norvi profile. A second profile does not start a second bridge.
- opencode is supported by configuration (`config opencode`) but was not run live: it is not installed on the test host.
