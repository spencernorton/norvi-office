"""What Office Settings shows: categories, groups and settings, each bound to Office's own configuration.

Every setting names the configuration node and property LibreOffice itself reads, so a change here is the
same change its Options dialog makes. tests/test_settings.py checks every binding against the installed
schema. Kinds: switch, choice, number, text, folder, and action (a command sent to Office).
"""
from dataclasses import dataclass

COMMON = "/org.openoffice.Office.Common"
WRITER = "/org.openoffice.Office.Writer"
CALC = "/org.openoffice.Office.Calc"
IMPRESS = "/org.openoffice.Office.Impress"
DRAW = "/org.openoffice.Office.Draw"
LINGU = "/org.openoffice.Office.Linguistic"
SECURITY = COMMON + "/Security/Scripting"
PDF = COMMON + "/Filter/PDF/Export"
MSO = COMMON + "/Filter/Microsoft"
FACTORIES = "/org.openoffice.Setup/Office/Factories"


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    kind: str
    node: str = ""
    prop: str = ""
    subtitle: str = ""
    options: tuple = ()          # (value, label) or (value, label, note) for a choice; a note becomes the subtitle
    lo: float = 0
    hi: float = 100
    step: float = 1
    digits: int = 0
    scale: float = 1             # stored value = shown value * scale
    unit: str = ""
    invert: bool = False         # a switch whose property means the opposite
    restart: bool = False        # takes effect after Office restarts
    command: str = ""            # for actions: a .uno: or dev.norvi URL sent to the active window
    unset: str = ""              # what an unset (void) value means, shown as the choice's first label
    unset_value: object = None   # or the option an unset value behaves as
    requires: str = ""           # key of a switch that must be on ("!key": off) for this setting to apply


@dataclass(frozen=True)
class Group:
    title: str
    settings: tuple
    description: str = ""


@dataclass(frozen=True)
class Category:
    key: str
    title: str
    icon: str
    groups: tuple
    description: str = ""
    restart: bool = False        # the module reads these when Office starts (said once, on the page)


def switch(key, label, node, prop, subtitle="", **extra):
    return Setting(key, label, "switch", node, prop, subtitle, **extra)


def choice(key, label, node, prop, options, subtitle="", **extra):
    return Setting(key, label, "choice", node, prop, subtitle, options=tuple(options), **extra)


def number(key, label, node, prop, lo, hi, subtitle="", **extra):
    return Setting(key, label, "number", node, prop, subtitle, lo=lo, hi=hi, **extra)


def text(key, label, node, prop, subtitle="", **extra):
    return Setting(key, label, "text", node, prop, subtitle, **extra)


def folder(key, label, node, prop, subtitle=""):
    return Setting(key, label, "folder", node, prop, subtitle)


def action(key, label, command, subtitle=""):
    return Setting(key, label, "action", subtitle=subtitle, command=command)


UNITS = ((1, "Millimetres"), (2, "Centimetres"), (8, "Inches"), (6, "Points"), (7, "Picas"))
# Writer reads one numbering for all three (sw/source/uibase/config/modcfg.cxx), except that 3 strikes
# deletions through where it underlines insertions and formatting changes.
CHANGE_LOOK = ((0, "No marking"), (1, "Bold"), (2, "Italic"), (3, "Underlined"), (4, "Double underlined"),
               (5, "Capitals"), (6, "Lower case"), (7, "Small capitals"), (8, "Title case"), (9, "Background colour"))
DELETE_LOOK = tuple((3, "Struck through") if value == 3 else (value, label) for value, label in CHANGE_LOOK)
ANIMATION = ((0, "Follow the desktop"), (2, "Play"), (1, "Don't play"))
LANGUAGES = (("", "Same as the desktop"), ("en-US", "English (USA)"), ("en-GB", "English (UK)"),
             ("en-CA", "English (Canada)"), ("en-AU", "English (Australia)"), ("fr-FR", "French (France)"),
             ("de-DE", "German (Germany)"), ("es-ES", "Spanish (Spain)"), ("es-MX", "Spanish (Mexico)"),
             ("it-IT", "Italian"), ("pt-BR", "Portuguese (Brazil)"), ("nl-NL", "Dutch"), ("ja-JP", "Japanese"))

CATEGORIES = (
    Category("general", "General", "emblem-system-symbolic", (
        Group("You", (
            text("given_name", "First name", "/org.openoffice.UserProfile/Data", "givenname"),
            text("surname", "Last name", "/org.openoffice.UserProfile/Data", "sn"),
            text("initials", "Initials", "/org.openoffice.UserProfile/Data", "initials"),
            text("email", "Email", "/org.openoffice.UserProfile/Data", "mail"),
            switch("use_user_data", "Use my name in document properties", COMMON + "/Save/Document", "UseUserData",
                   "The author of new documents and the last person to save them"),
        ), "Comments, tracked changes and document properties show this name."),
        Group("Starting Office", (
            switch("tips", "Show a tip when Office starts", COMMON + "/Misc", "ShowTipOfTheDay"),
            number("recent", "Recent documents", COMMON + "/History", "PickListSize", 0, 100,
                   "How many File ▸ Recent lists"),
            switch("load_user_settings", "Load settings saved with a document", COMMON + "/Load", "UserDefinedSettings",
                   "View settings and zoom kept in the file by whoever saved it"),
            switch("load_printer", "Load printer settings saved with a document", COMMON + "/Save/Document",
                   "LoadPrinter"),
        )),
        Group("Desktop", (
            switch("file_dialogs", "Use the desktop's file dialogs", COMMON + "/Misc", "UseSystemFileDialog"),
            switch("print_dialog", "Use the desktop's print dialog", COMMON + "/Misc", "UseSystemPrintDialog"),
            choice("middle_button", "Middle mouse button", COMMON + "/View/Dialog", "MiddleMouseButton",
                   ((0, "Does nothing"), (1, "Scrolls automatically"), (2, "Pastes the selection"))),
        )),
        Group("Accessibility", (
            switch("a11y_check", "Check accessibility while editing", COMMON + "/Accessibility",
                   "OnlineAccessibilityCheck", "Writer lists issues such as missing alternative text as you work"),
            switch("readonly_cursor", "Show a text cursor in read-only documents", COMMON + "/Accessibility",
                   "IsSelectionInReadonly"),
            choice("animated_images", "Animated images", COMMON + "/Accessibility", "AllowAnimatedGraphic", ANIMATION,
                   "GIFs, and objects in a running presentation"),
            choice("animated_text", "Animated text", COMMON + "/Accessibility", "AllowAnimatedText", ANIMATION,
                   "Blinking and scrolling text"),
            choice("animated_other", "Other animations", COMMON + "/Accessibility", "AllowAnimatedOthers", ANIMATION,
                   "Such as the moving outline around copied cells"),
        )),
    )),
    Category("appearance", "Appearance", "preferences-desktop-appearance-symbolic", (
        Group("Style", (
            choice("style", "Style", COMMON + "/Appearance", "ApplicationAppearance",
                   ((0, "Follow the desktop"), (1, "Light"), (2, "Dark")),
                   "The accent colour always follows the desktop", restart=True),
            Setting("motion", "Smooth motion", "motion",
                    subtitle="Menus and popups fade in; scrolling glides"),
        )),
        Group("Icons", (
            choice("ribbon_icons", "Ribbon icons", COMMON + "/Misc", "NotebookbarIconSize",
                   ((0, "Automatic"), (1, "Small"), (2, "Large"))),
            choice("sidebar_icons", "Side panel icons", COMMON + "/Misc", "SidebarIconSize",
                   ((0, "Automatic"), (1, "Small"), (2, "Large"))),
            choice("toolbar_icons", "Toolbar icons", COMMON + "/Misc", "SymbolSet",
                   ((2, "Automatic"), (0, "Small"), (1, "Large"), (3, "Extra large")),
                   "Base, Math and the classic toolbars"),
        )),
        Group("Fonts on screen", (
            switch("font_preview", "Show fonts in their own typeface", COMMON + "/Font/View", "ShowFontBoxWYSIWYG",
                   "In the font name list"),
        )),
    )),
    Category("files", "Saving & Files", "document-save-symbolic", (
        Group("Saving", (
            switch("recovery", "Save recovery information", "/org.openoffice.Office.Recovery/AutoSave", "Enabled",
                   "Lets Office restore your work after a crash"),
            number("recovery_minutes", "Recovery information every", "/org.openoffice.Office.Recovery/AutoSave",
                   "TimeIntervall", 1, 60, unit="minutes", requires="recovery"),
            switch("backup", "Keep a backup copy", COMMON + "/Save/Document", "CreateBackup",
                   "The previous version is kept when you save"),
            switch("backup_beside", "Keep backups beside the document", COMMON + "/Save/Document",
                   "BackupIntoDocumentFolder", "Otherwise in the backups folder below", requires="backup"),
            switch("edit_properties", "Edit document properties before saving", COMMON + "/Save/Document",
                   "EditProperty"),
            switch("warn_alien", "Warn when not saving as OpenDocument", COMMON + "/Save/Document",
                   "WarnAlienFormat"),
        )),
        Group("New documents are saved as", (
            choice("writer_format", "Writer", FACTORIES + "/com.sun.star.text.TextDocument",
                   "ooSetupFactoryDefaultFilter",
                   (("writer8", "OpenDocument (.odt)"), ("MS Word 2007 XML", "Word (.docx)"))),
            choice("calc_format", "Calc", FACTORIES + "/com.sun.star.sheet.SpreadsheetDocument",
                   "ooSetupFactoryDefaultFilter",
                   (("calc8", "OpenDocument (.ods)"), ("Calc MS Excel 2007 XML", "Excel (.xlsx)"))),
            choice("impress_format", "Impress", FACTORIES + "/com.sun.star.presentation.PresentationDocument",
                   "ooSetupFactoryDefaultFilter",
                   (("impress8", "OpenDocument (.odp)"), ("Impress MS PowerPoint 2007 XML", "PowerPoint (.pptx)"))),
        )),
        Group("Microsoft Office files", (
            switch("mso_lock", "Create Microsoft Office lock files", MSO + "/Import", "CreateMSOLockFiles",
                   "So people opening the file in Microsoft Office see that it is in use"),
            choice("highlight_export", "Text highlighting is saved as", MSO + "/Export", "CharBackgroundToHighlighting",
                   ((True, "Highlighting"), (False, "Shading"))),
            switch("word_vba", "Keep Word macros when saving", WRITER + "/Filter/Import/VBA", "Save",
                   "Saving back to Word keeps the original macro code"),
            switch("excel_vba", "Keep Excel macros when saving", CALC + "/Filter/Import/VBA", "Save"),
            switch("ppt_vba", "Keep PowerPoint macros when saving", IMPRESS + "/Filter/Import/VBA", "Save"),
        )),
        Group("Folders", (
            folder("work_folder", "Documents", "/org.openoffice.Office.Paths/Paths/Work", "WritePath",
                   "Where Open and Save start"),
            folder("backup_folder", "Backups", "/org.openoffice.Office.Paths/Paths/Backup", "WritePath"),
            folder("template_folder", "My templates", "/org.openoffice.Office.Paths/Paths/Template", "WritePath"),
        )),
        Group("Templates", (
            action("templates", "Manage templates", ".uno:NewDoc", "The Norvi templates and your own"),
        )),
    )),
    Category("writer", "Writer", "x-office-document-symbolic", (
        Group("Units and layout", (
            choice("writer_unit", "Units", WRITER + "/Layout/Other", "MeasureUnit", UNITS, unset="Automatic"),
            number("writer_tab", "Default tab stops", WRITER + "/Layout/Other", "TabStop", 0.05, 5, step=0.05,
                   digits=2, scale=2540, unit="inches"),
        )),
        Group("Formatting marks", (
            switch("mark_paragraph", "Paragraph ends", WRITER + "/Content/NonprintingCharacter", "ParagraphEnd"),
            switch("mark_space", "Spaces", WRITER + "/Content/NonprintingCharacter", "Space"),
            switch("mark_nbsp", "Non-breaking spaces", WRITER + "/Content/NonprintingCharacter", "ProtectedSpace"),
            switch("mark_tab", "Tabs", WRITER + "/Content/NonprintingCharacter", "Tab"),
            switch("mark_break", "Breaks", WRITER + "/Content/NonprintingCharacter", "Break"),
            switch("mark_soft_hyphen", "Soft hyphens", WRITER + "/Content/NonprintingCharacter", "OptionalHyphen"),
            switch("mark_hidden", "Hidden characters", WRITER + "/Content/NonprintingCharacter", "HiddenCharacter"),
            switch("mark_bookmarks", "Bookmarks", WRITER + "/Content/NonprintingCharacter", "Bookmarks"),
        ), "Shown when formatting marks are on (Ctrl+F10)."),
        Group("Show", (
            switch("show_images", "Images and objects", WRITER + "/Content/Display", "GraphicObject"),
            switch("show_comments", "Comments", WRITER + "/Content/Display", "Note"),
            switch("show_field_codes", "Field codes instead of results", WRITER + "/Content/Display", "FieldCode"),
            switch("show_tooltips", "Tooltips on tracked changes", WRITER + "/Content/Display", "ShowInlineTooltips"),
            switch("show_outline_buttons", "Outline folding buttons", WRITER + "/Content/Display",
                   "ShowOutlineContentVisibilityButton", "Fold and unfold text under a heading"),
        )),
        Group("Typing", (
            switch("direct_cursor", "Click anywhere to type", WRITER + "/Cursor/DirectCursor", "UseDirectCursor",
                   "Places the cursor in empty space on the page"),
            switch("completion", "Complete words while typing", WRITER + "/AutoFunction/Completion", "Enable"),
            number("completion_min", "Shortest word to complete", WRITER + "/AutoFunction/Completion",
                   "MinWordLen", 5, 50, unit="letters", requires="completion"),
            switch("completion_space", "Add a space after a completed word", WRITER + "/AutoFunction/Completion",
                   "AppendBlank", requires="completion"),
            switch("completion_tip", "Show completions as a tip", WRITER + "/AutoFunction/Completion", "ShowAsTip",
                   requires="completion"),
        )),
        Group("Tracked changes", (
            choice("change_insert", "Insertions", WRITER + "/Revision/TextDisplay/Insert", "Attribute", CHANGE_LOOK),
            choice("change_delete", "Deletions", WRITER + "/Revision/TextDisplay/Delete", "Attribute", DELETE_LOOK),
            choice("change_format", "Formatting changes", WRITER + "/Revision/TextDisplay/ChangedAttribute",
                   "Attribute", CHANGE_LOOK),
            choice("change_lines", "Mark changed lines", WRITER + "/Revision/LinesChanged", "Mark",
                   ((0, "No"), (1, "Left margin"), (2, "Right margin"), (3, "Outer margin"), (4, "Inner margin"))),
            choice("compare_mode", "Compare documents", WRITER + "/Comparison", "Mode",
                   ((0, "Automatically"), (1, "Word by word"), (2, "Character by character")), unset_value=0),
        )),
        Group("Tables", (
            switch("table_heading", "New tables have a heading row", WRITER + "/Insert/Table", "Header"),
            switch("table_repeat", "Repeat the heading row on each page", WRITER + "/Insert/Table", "RepeatHeader",
                   requires="table_heading"),
            switch("table_split", "Let tables break across pages", WRITER + "/Insert/Table", "Split"),
            switch("table_numbers", "Recognise numbers in table cells", WRITER + "/Table/Input", "NumberRecognition"),
        )),
        Group("Word count", (
            text("word_separators", "Extra word separators", WRITER + "/WordCount", "AdditionalSeparators",
                 "Characters that end a word besides spaces"),
        )),
    )),
    Category("calc", "Calc", "x-office-spreadsheet-symbolic", (
        Group("Entering data", (
            switch("enter_moves", "Enter moves the selection", CALC + "/Input", "MoveSelection"),
            choice("enter_direction", "Enter moves", CALC + "/Input", "MoveSelectionDirection",
                   ((0, "Down"), (1, "Right"), (2, "Up"), (3, "Left")), requires="enter_moves"),
            switch("enter_edits", "Enter starts editing a cell", CALC + "/Input", "SwitchToEditMode"),
            switch("auto_input", "Complete entries from the column", CALC + "/Input", "AutoInput"),
            switch("expand_formatting", "Extend formatting to new entries", CALC + "/Input", "ExpandFormatting"),
            switch("expand_references", "Extend references when inserting rows and columns", CALC + "/Input",
                   "ExpandReference"),
            switch("paste_warning", "Warn before pasting over cells", CALC + "/Input", "ReplaceCellsWarning"),
        )),
        Group("New spreadsheets", (
            number("sheet_count", "Sheets in a new spreadsheet", CALC + "/Defaults/Sheet", "SheetCount", 1, 64),
            text("sheet_prefix", "Name for new sheets", CALC + "/Defaults/Sheet", "SheetPrefix"),
        )),
        Group("Show", (
            switch("highlight_headings", "Highlight the selection in the headings", CALC + "/Input",
                   "HighlightSelection"),
            switch("highlight_row_column", "Highlight the current row and column", CALC + "/Content/Display",
                   "ColumnRowHighlighting"),
            switch("show_formulas", "Formulas instead of results", CALC + "/Content/Display", "Formula"),
            switch("show_zero", "Zero values", CALC + "/Content/Display", "ZeroValue"),
            switch("show_comment_marks", "Comment markers", CALC + "/Content/Display", "NoteTag"),
            switch("value_highlighting", "Colour values by type", CALC + "/Content/Display", "ValueHighlighting",
                   "Numbers blue, formulas green, text black"),
            switch("show_headers", "Row and column headers", CALC + "/Layout/Window", "ColumnRowHeader"),
            switch("show_sheet_tabs", "Sheet tabs", CALC + "/Layout/Window", "SheetTab"),
            switch("show_outline", "Outline symbols", CALC + "/Layout/Window", "OutlineSymbol"),
        )),
        Group("Formulas", (
            choice("formula_syntax", "Formula syntax", CALC + "/Formula/Syntax", "Grammar",
                   ((0, "Calc A1"), (1, "Excel A1"), (2, "Excel R1C1")), unset_value=0),
            switch("english_functions", "Use English function names", CALC + "/Formula/Syntax", "EnglishFunctionName"),
            choice("recalc_excel", "Recalculate Excel files when opening", CALC + "/Formula/Load", "OOXMLRecalcMode",
                   ((0, "Always"), (1, "Never"), (2, "Ask"))),
            choice("recalc_odf", "Recalculate OpenDocument files when opening", CALC + "/Formula/Load",
                   "ODFRecalcMode", ((0, "Always"), (1, "Never"), (2, "Ask"))),
            switch("threads", "Use every processor core", CALC + "/Formula/Calculation",
                   "UseThreadedCalculationForFormulaGroups"),
        )),
        Group("Calculation", (
            switch("case_sensitive", "Case-sensitive comparisons", CALC + "/Calculate/Other", "CaseSensitive"),
            switch("precision_shown", "Calculate with values as shown", CALC + "/Calculate/Other", "Precision"),
            switch("whole_cells", "Criteria must match whole cells", CALC + "/Calculate/Other", "SearchCriteria"),
            switch("find_labels", "Find row and column labels automatically", CALC + "/Calculate/Other", "FindLabel"),
            switch("iterations", "Allow circular references (iterations)", CALC + "/Calculate/IterativeReference",
                   "Iteration"),
            number("iteration_steps", "Iteration steps", CALC + "/Calculate/IterativeReference", "Steps", 1, 1000,
                   requires="iterations"),
        )),
        Group("Printing", (
            switch("skip_empty_pages", "Skip empty pages", CALC + "/Print/Page", "EmptyPages", invert=True),
            switch("print_all_sheets", "Print every sheet, not just the selected ones", CALC + "/Print/Other",
                   "AllSheets"),
        )),
        Group("Keyboard", (
            choice("calc_keys", "Keyboard shortcuts", CALC + "/Compatibility/KeyBindings", "BaseGroup",
                   ((0, "Default"), (1, "OpenOffice.org legacy")), unset_value=0),
        )),
    )),
    Category("impress", "Impress & Draw", "x-office-presentation-symbolic", (
        Group("Presentations", (
            switch("start_template", "Start new presentations from a template", IMPRESS + "/Misc/NewDoc", "AutoPilot"),
            switch("presenter_console", "Presenter console on a second display", IMPRESS + "/Misc/Start",
                   "EnablePresenterScreen", "Notes, timer and the next slide for you; the slide for the audience"),
            switch("remote", "Allow the Impress Remote app", IMPRESS + "/Misc/Start", "EnableSdremote"),
            choice("impress_unit", "Units", IMPRESS + "/Layout/Other/MeasureUnit", "Metric", UNITS),
        )),
        Group("Editing slides and drawings", (
            switch("quick_edit", "Edit text with one click", IMPRESS + "/Misc/TextObject", "QuickEditing"),
            switch("text_area_only", "Only the text area is selectable", IMPRESS + "/Misc/TextObject",
                   "Selectable"),
            switch("copy_on_move", "Ctrl while moving makes a copy", IMPRESS + "/Misc", "CopyWhileMoving"),
            switch("background_cache", "Cache background objects", IMPRESS + "/Misc", "BackgroundCache"),
        )),
        Group("Show", (
            switch("impress_rulers", "Rulers", IMPRESS + "/Layout/Display", "Ruler"),
            switch("impress_guides", "Guides while moving", IMPRESS + "/Layout/Display", "Helpline"),
            switch("impress_bezier", "All control points in the Bézier editor", IMPRESS + "/Layout/Display",
                   "Bezier"),
            switch("impress_contour", "The outline of each object", IMPRESS + "/Layout/Display", "Contour"),
        )),
        Group("Draw", (
            switch("draw_quick_edit", "Edit text with one click", DRAW + "/Misc/TextObject", "QuickEditing"),
            switch("draw_rulers", "Rulers", DRAW + "/Layout/Display", "Ruler"),
            choice("draw_unit", "Units", DRAW + "/Layout/Other/MeasureUnit", "Metric", UNITS),
        )),
        Group("Printing presentations", (
            switch("print_slide_name", "Slide name", IMPRESS + "/Print/Other", "PageName"),
            switch("print_date", "Date", IMPRESS + "/Print/Other", "Date"),
            switch("print_time", "Time", IMPRESS + "/Print/Other", "Time"),
            switch("print_hidden", "Hidden slides", IMPRESS + "/Print/Other", "HiddenPage"),
        )),
    ), "Impress and Draw read these settings when Office starts, so changes apply after a restart.", restart=True),
    Category("language", "Language & Proofing", "preferences-desktop-locale-symbolic", (
        Group("Languages", (
            choice("document_language", "Document language", LINGU + "/General", "DefaultLocale", LANGUAGES),
            choice("formats", "Number and date formats", "/org.openoffice.Setup/L10N", "ooSetupSystemLocale",
                   LANGUAGES, restart=True),
            switch("decimal_key", "Decimal key types the format's separator", "/org.openoffice.Setup/L10N",
                   "DecimalSeparatorAsLocale"),
            text("date_patterns", "Date patterns Calc accepts", "/org.openoffice.Setup/L10N", "DateAcceptancePatterns",
                 "Separated by semicolons, for example M/D/Y;M/D"),
            switch("asian", "Asian languages", COMMON + "/I18N/CJK", "CJKFont",
                   "Adds settings and fonts for Chinese, Japanese and Korean"),
            switch("complex", "Complex text (Arabic, Hebrew, Thai and others)", COMMON + "/I18N/CTL", "CTLFont"),
        )),
        Group("Spelling", (
            switch("spell_as_you_type", "Check spelling as you type", LINGU + "/SpellChecking", "IsSpellAuto"),
            switch("spell_caps", "Check words in capitals", LINGU + "/SpellChecking", "IsSpellUpperCase"),
            switch("spell_digits", "Check words with numbers", LINGU + "/SpellChecking", "IsSpellWithDigits"),
            switch("spell_special", "Check headers, footers and frames", LINGU + "/SpellChecking", "IsSpellSpecial"),
        )),
        Group("Hyphenation", (
            switch("hyphenate_auto", "Hyphenate without asking", LINGU + "/Hyphenation", "IsHyphAuto"),
            switch("hyphenate_special", "Hyphenate headers, footers and frames", LINGU + "/Hyphenation",
                   "IsHyphSpecial"),
            number("hyphen_word", "Shortest word to hyphenate", LINGU + "/Hyphenation", "MinWordLength", 2, 20,
                   unit="letters"),
            number("hyphen_before", "Letters before a break", LINGU + "/Hyphenation", "MinLeading", 1, 10),
            number("hyphen_after", "Letters after a break", LINGU + "/Hyphenation", "MinTrailing", 1, 10),
        )),
        Group("AutoCorrect while typing", (
            switch("ac_two_caps", "Correct TWo INitial CApitals", COMMON + "/AutoCorrect", "TwoCapitalsAtStart"),
            switch("ac_sentence_caps", "Capitalise the first letter of sentences", COMMON + "/AutoCorrect",
                   "CapitalAtStartSentence"),
            switch("ac_emphasis", "Automatic *bold*, /italic/ and _underline_", COMMON + "/AutoCorrect",
                   "ChangeUnderlineWeight"),
            switch("ac_urls", "Recognise web addresses", COMMON + "/AutoCorrect", "SetInetAttribute"),
            switch("ac_dashes", "Replace dashes", COMMON + "/AutoCorrect", "ChangeDash"),
            switch("ac_ordinals", "Format ordinal suffixes (1st)", COMMON + "/AutoCorrect", "ChangeOrdinalNumber"),
            switch("ac_double_space", "Ignore a second space", COMMON + "/AutoCorrect", "RemoveDoubleSpaces"),
            switch("ac_caps_lock", "Correct accidental caps lock", COMMON + "/AutoCorrect", "CorrectAccidentalCapsLock"),
            switch("ac_single_quotes", "Typographic single quotes", COMMON + "/AutoCorrect", "ReplaceSingleQuote"),
            switch("ac_double_quotes", "Typographic double quotes", COMMON + "/AutoCorrect", "ReplaceDoubleQuote"),
            action("autocorrect", "Replacements and exceptions", ".uno:AutoCorrectDlg",
                   "The replacement table, abbreviations and words that start with two capitals"),
        )),
    )),
    Category("privacy", "Privacy & Security", "security-high-symbolic", (
        Group("Macros", (
            choice("macro_security", "Macro security", SECURITY, "MacroSecurityLevel",
                   ((3, "Very high", "Only macros from trusted locations run"),
                    (2, "High", "Only macros signed by a trusted source run"),
                    (1, "Medium", "Office asks before running a macro"),
                    (0, "Low", "Every macro runs without asking. Not recommended."))),
            switch("disable_active", "Block embedded objects and DDE links", SECURITY, "DisableActiveContent",
                   "Active content (OLE and DDE) in documents does not run. Agent tools are unaffected.",
                   restart=True),
            action("macro_trust", "Trusted locations and certificates", ".uno:MacroSecurity"),
        )),
        Group("When saving or sharing", (
            switch("remove_personal", "Remove personal information on saving", SECURITY, "RemovePersonalInfoOnSaving",
                   "Author names, dates and template paths"),
            switch("suggest_password", "Suggest a password when saving", SECURITY, "RecommendPasswordProtection"),
            switch("warn_save", "Warn when saving or sending a file with tracked changes or comments", SECURITY,
                   "WarnSaveOrSendDoc"),
            switch("warn_sign", "Warn when signing such a file", SECURITY, "WarnSignDoc"),
            switch("warn_print", "Warn when printing such a file", SECURITY, "WarnPrintDoc"),
            switch("warn_pdf", "Warn when exporting such a file to PDF", SECURITY, "WarnCreatePDF"),
        )),
        Group("Links", (
            switch("ctrl_click", "Require Ctrl+click to open links", SECURITY, "HyperlinksWithCtrlClick"),
            switch("block_links", "Block links from files outside trusted locations", SECURITY,
                   "BlockUntrustedRefererLinks"),
        )),
        Group("Passwords and certificates", (
            switch("remember_passwords", "Remember passwords for web connections", COMMON + "/Passwords", "UseStorage"),
            text("cert_dir", "Certificate store", SECURITY, "CertDir",
                 "Leave empty to use the desktop's (Firefox or GNOME) certificates", restart=True),
        )),
    )),
    Category("printing", "Printing & PDF", "printer-symbolic", (
        Group("Printing", (
            switch("print_grey", "Print in greyscale", COMMON + "/Print/Option/Printer", "ConvertToGreyscales"),
            switch("reduce_transparency", "Reduce transparency", COMMON + "/Print/Option/Printer", "ReduceTransparency"),
            switch("reduce_gradients", "Reduce gradients", COMMON + "/Print/Option/Printer", "ReduceGradients"),
            switch("reduce_bitmaps", "Reduce image resolution", COMMON + "/Print/Option/Printer", "ReduceBitmaps"),
            switch("warn_paper_size", "Warn when the paper size differs", COMMON + "/Print/Warning", "PaperSize"),
            switch("warn_orientation", "Warn when the orientation differs", COMMON + "/Print/Warning",
                   "PaperOrientation"),
        )),
        Group("PDF export", (
            choice("pdf_version", "PDF version", PDF, "SelectPdfVersion",
                   ((0, "Default (PDF 1.7)"), (15, "PDF 1.5"), (16, "PDF 1.6"), (17, "PDF 1.7"), (20, "PDF 2.0"),
                    (1, "PDF/A-1 (archive)"), (2, "PDF/A-2 (archive)"), (3, "PDF/A-3 (archive)"),
                    (4, "PDF/A-4 (archive)"))),
            switch("pdf_tagged", "Tagged PDF (structure for screen readers)", PDF, "UseTaggedPDF"),
            switch("pdf_ua", "PDF/UA (universal accessibility)", PDF, "PDFUACompliance"),
            switch("pdf_bookmarks", "Bookmarks from headings", PDF, "ExportBookmarks"),
            switch("pdf_comments", "Comments as PDF annotations", PDF, "ExportNotes"),
            switch("pdf_forms", "Create a fillable PDF form", PDF, "ExportFormFields"),
            switch("pdf_lossless", "Lossless images", PDF, "UseLosslessCompression"),
            number("pdf_quality", "JPEG quality", PDF, "Quality", 1, 100, unit="%", requires="!pdf_lossless"),
            switch("pdf_reduce", "Reduce image resolution", PDF, "ReduceImageResolution"),
            choice("pdf_dpi", "Image resolution", PDF, "MaxImageResolution",
                   ((75, "75 DPI"), (150, "150 DPI"), (300, "300 DPI"), (600, "600 DPI"), (1200, "1200 DPI")),
                   requires="pdf_reduce"),
        ), "Defaults for File ▸ Export as PDF."),
    )),
    Category("agents", "Agents", "norvi-agent-symbolic", (
        Group("Access", (
            Setting("agent_access", "Agent access", "agent_mode"),
            Setting("agent_scripts", "Agent scripts", "agent_scripts",
                    subtitle="Let agents run Python inside Office. A script can do anything you can."),
        ), "Agents work in open documents through the Norvi Office bridge. Each agent step is one undo."),
        Group("Documents open now", (Setting("agent_documents", "", "agent_documents"),)),
        Group("Agents set up on this computer", (Setting("agent_clients", "", "agent_clients"),)),
        Group("Activity", (
            action("agent_status", "Recent agent edits and connections", "dev.norvi.agent:AgentAccess"),
        )),
    )),
    Category("advanced", "Advanced", "applications-engineering-symbolic", (
        Group("LibreOffice options", (
            action("all_options", "All LibreOffice options", ".uno:OptionsTreeDialog",
                   "Every page of LibreOffice's own settings"),
            Setting("tidy_options", "Simplify the LibreOffice options", "tidy",
                    subtitle="Hides 19 pages that do not apply here: Basic IDE, VBA, Writer/Web, Base, Internet "
                             "and the Asian layout pages"),
        )),
        Group("Features", (
            switch("macro_recording", "Macro recording", COMMON + "/Misc", "MacroRecorderMode", restart=True),
            switch("experimental", "Experimental features", COMMON + "/Misc", "ExperimentalMode",
                   "Unfinished features; they may be unstable", restart=True),
            switch("opencl", "Use OpenCL", COMMON + "/Misc", "UseOpenCL", "GPU acceleration for some Calc formulas",
                   restart=True),
        )),
        Group("Troubleshooting", (
            action("safe_mode", "Restart in safe mode", ".uno:RestartInSafeMode",
                   "Starts Office without your settings or extensions, to find a problem"),
        )),
    )),
)

# Display settings that also change in windows already open: each window keeps its own copy of them, so
# the configuration alone reaches only windows opened later. Setting key: the window's view property.
OPEN_WINDOWS = {
    "mark_paragraph": "ShowParaBreaks", "mark_space": "ShowSpaces", "mark_nbsp": "ShowProtectedSpaces",
    "mark_tab": "ShowTabstops", "mark_break": "ShowBreaks", "mark_soft_hyphen": "ShowSoftHyphens",
    "mark_hidden": "ShowHiddenCharacters", "mark_bookmarks": "ShowBookmarks", "show_images": "ShowGraphics",
    "show_comments": "ShowAnnotations", "show_field_codes": "ShowFieldCommands",
    "show_tooltips": "ShowInlineTooltips", "show_outline_buttons": "ShowOutlineContentVisibilityButton",
    "show_formulas": "ShowFormulas", "show_zero": "ShowZeroValues", "show_comment_marks": "ShowNotes",
    "value_highlighting": "IsValueHighlightingEnabled", "show_headers": "HasColumnRowHeaders",
    "show_sheet_tabs": "HasSheetTabs", "show_outline": "IsOutlineSymbolsSet",
}


def settings():
    """Every bound setting with its category and group, in display order."""
    for category in CATEGORIES:
        for group in category.groups:
            for setting in group.settings:
                yield category, group, setting


def search(query, entries=None):
    """The (category, group, setting) entries matching every word of a query, best first: by label, then
    description, choices and group. A section's name alone matches all its settings, so such matches show
    only when nothing else matches."""
    words = query.lower().split()
    found = []
    for index, (category, group, setting) in enumerate(settings() if entries is None else entries):
        fields = ((setting.label, 8), (setting.subtitle, 3), (group.title, 2),
                  (" ".join(str(option[1]) for option in setting.options), 2), (category.title, 1))
        score = 0
        for word in words:
            weight = max((weight for text, weight in fields if word in text.lower()), default=0)
            if not weight:
                break
            score += weight
        else:
            if words:
                found.append((-score, index, (category, group, setting)))
    found.sort(key=lambda item: item[:2])
    better = [item for item in found if -item[0] > len(words)]
    return [entry for _score, _index, entry in better or found]
