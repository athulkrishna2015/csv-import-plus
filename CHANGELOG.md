# Changelog

All notable changes to this project will be documented in this file.

### [4.1.0] - 2026-12-31

- **Added**: Optional [BetterSearch](https://ankiweb.net/shared/info/1052724801) (1052724801) integration — when BetterSearch is installed, compact **Filter…** buttons appear next to **Target Deck**, **Note Type**, **Tag all notes**, and **Tag updated notes**, opening BetterSearch's fuzzy filter dialog (single-select for deck/note type, multi-select for tags, merged without duplicates). Buttons stay hidden when BetterSearch is not installed, and dedicated filter contexts keep BetterSearch's Card Browser settings untouched.

### [4.0.0] - 2026-12-31

- **Fixed**: Bulk import now honors manual per-row delimiter overrides in the bulk table (they were previously ignored and always auto-detected).
- **Fixed**: UTF-8 BOM files no longer break `#separator`/`#html`/`#notetype` directive headers; directives are detected and stripped instead of leaking in as data rows.
- **Fixed**: Single-file bulk mode and the main Import Settings stay in sync both ways — Note Type, Field separator, and Field Mapping update together, per-row overrides survive settings changes and adding/removing files, and a dropped file without `#separator:` no longer inherits the previous file's delimiter.
- **Fixed**: Quick Import Clipboard now accepts single-field Cloze CSV and files with `#notetype:`/`#separator:` directives.
- **Fixed**: `#tags:` directives apply in paste, Browse, and Quick Clipboard modes (not just bulk), and the CSV `Tags` column is applied in Update mode.
- **Fixed**: Non-dropdown `#separator:` values (e.g. `colon`, `space`, tab) display correctly instead of as `Comma (,)`, and removing a `#separator:` directive resets the delimiter to Auto-detect.
- **Fixed**: `Ctrl+Z`/`Ctrl+Y` while typing in the CSV editor no longer undo/redo Anki's collection.
- **Fixed**: Supporter opt-out checkbox now works in AnkiWeb installs.
- **Improved**: Case-insensitive and localized Cloze detection, blank lines excluded from row counts, progress dialog and bulk-import buttons always reset on errors, duplicate handling when field 0 is unmapped or repeated in a batch, Anki headers preserved for the modern importer, locked deck applied on startup and after bulk import, and drag-and-drop rejects directories.

### [3.5.2] - 2026-12-31

- **Fixed**: Paste mode and drag-and-drop (bulk table) detection now share one detector, so `#notetype`, `#separator`, `#html`, and `#tags` file headers behave identically in both. A single dropped file also syncs the main Note Type, field separator, Allow HTML, and field mapping. Bulk row counts no longer include directive lines.

### [3.5.1] - 2026-12-13

- **Fixed**: Persisted bulk-table sort, column order, and widths now restore after restarting Anki. Added the empty `config.json` defaults file required by Anki's add-on config API to merge saved user settings from `meta.json`.

### [3.5.0] - 2026-12-12

- **Added**: Clicking a bulk-import table header (File Name, Date Created, Delimiter, Note Type, Rows, Status) sorts by that column; clicking again reverses the order. The sort column and direction are remembered across imports and Anki restarts.
- **Added**: **Date Created** column (file timestamp) to the bulk-import table.
- **Added**: Bulk-import columns can be resized and dragged to a new position; widths and order are remembered across Anki restarts.
- **Changed**: Dragging and dropping a single CSV file (onto the deck overview, the dialog, the CSV editor, or the table) now shows the bulk-import table; explicitly opening one file with Browse… still uses the normal text-editor UI where text can be pasted.
- **Fixed**: Bulk-table row **Remove** button now shows a text label (the previous symbol-only button rendered blank on some fonts).

### [3.4.0] - 2026-07-17

- **Added**: Drag-and-drop row reordering in the bulk files import list.
- **Added**: Inline comboboxes to change delimiter and Note Type per file directly inside the bulk import table.
- **Added**: Inline row removal button for each file in the bulk import queue.
- **Fixed**: Resolved empty notes during bulk import by dynamically matching field mappings for each file's specific note type and validating mapped note type fields.

### [3.3.1] - 2026-07-13

- **Fixed**: Clipboard quick import now uses sequential column mapping, preventing empty card imports when the GUI editor is empty.
- **Fixed**: Clipboard quick import now dynamically auto-detects Note Type (e.g. Cloze) and field delimiters directly from the clipboard content.

### [3.3.0] - 2026-07-12

- **Added**: Full parity with default Anki importer's Column and Field mapping, allowing customized column assignment for target note fields and Tags.
- **Added**: Options in the Advanced settings tab to disable Note Type and Delimiter auto-detections, remembering settings across Anki restarts.
- **Improved**: GUI selections for Note Type and Delimiter are now explicitly respected on import even if the CSV contains directive header lines.

### [3.2.0] - 2026-06-18

- **Added**: Full integration of bulk file importing directly into the main GUI. Multiple files can be chosen via file browser or dragged and dropped to enter an inline bulk table showing status and parsing metadata.
- **Added**: Ability to append files dynamically and remove selected files from the bulk import queue directly in the GUI.

### [3.1.0] - 2026-06-05

- **Added**: Drag and drop support on Anki's Deck Overview screen. Dragging a `.csv`, `.txt`, or `.tsv` file onto the deck overview page automatically opens the importer with that file loaded and the active deck selected.
- **Improved**: Updated `make_ankiaddon.py` to respect `.gitignore` rules dynamically when packaging the addon.

### [3.0.0] - 2026-05-28

- **Added**: Full parity with official Anki importer settings (`Allow HTML in fields`, Duplicate Resolution mode (`Update`, `Preserve`, or `Duplicate`), Match Scope, and custom tagging options (`Tag all notes`, `Tag updated notes`)).
- **Added**: Complete and rich hover tooltips detailing all import configuration options in the GUI.
- **Added**: New functional test suite with real Anki collection database coverage.

### [2.9.0] - 2026-05-13

- **Fixed**: Configuration settings in the "Advanced" tab now persist correctly across Anki restarts.
- **Fixed**: The addon window now closes automatically when Anki is closed.
- **Added**: History groups are now collapsed by default for a cleaner interface.
- **Added**: A "Changelog" link has been added to the Support tab.
- **Improved**: The Support tab now opens automatically exactly once per addon update (tracked via `meta.json`).

### [2026-05-06]

- **Added**: Support for importing `.txt` and `.tsv` files in the file picker.
- **Added**: Searchable Target Deck selection dropdown using an integrated auto-completer.

### [2026-03-24]

- **Added**: History tab to browse imported cards by batch per session.
- **Added**: Inline "Delete", "Delete Batch", and "Delete Selected" buttons directly inside the History tab context.
- **Added**: Multi-select (ExtendedSelection) configuration for tracking history items.
- **Added**: "Browse Selected" button to quickly show batch cards or specific imported cards in the Anki Browser.
- **Added**: Advanced toggle to remember History payload persistently across window checks, while all Advanced parameters properly persist across Anki restarts.
- **Changed**: Note insertions are now wrapped natively to support grouped Ctrl+Z undo operations effortlessly.
- **Changed**: Documentation split effectively between setup docs (`README.md`) and dev docs (`DEVELOPMENT.md`).

### [2026-03-18]

- **Changed**: Moved the Anki import dialog button to the main Import tab footer.
- **Changed**: The Anki dialog now uses the current Anki importer flow and keeps temp CSV files until the dialog closes.
- **Added**: Basic unit tests for delimiter detection and CSV helpers.
- **Changed**: Updated build/version scripts to support `major.minor[.patch]` versions.

### [2026-03-09]

- **Added**: Direct links to **Gemini CSV Creator** and **Anki Flash Card Gen (GPT)** in the UI and README to help users generate CSV data from documents.
- **Changed**: Improved UI layout with a tabbed interface for better organization of Import and Advanced settings.

### [2026-03-07]

- **Added**: Dedicated **Paste Clipboard** and **Quick Import Clipboard** actions beside the editor header for faster clipboard workflows.
- **Changed**: **Quick Import Clipboard** is now disabled by default unless the clipboard contains valid CSV content.
- **Changed**: **Add Subdeck** and **Delimiter** remain in the main window, while header, deck lock, clipboard behavior, and the built-in importer stay under **Advanced**.
- **Added**: New **Advanced** option to allow **Quick Import Clipboard** for any non-empty clipboard text.
- **Changed**: Clipboard quick-import confirmation is now off by default; when enabled, it shows import details plus an embedded scrollable preview.

### [2026-02-23]

- **Changed**: Removed the Quick Import completion pop-up dialog.
- **Changed**: Quick Import completion details are now shown in the main window status line.
- **Changed**: Pasted CSV text is cleared automatically after a successful Quick Import.
- **Changed**: Delimiter auto-detection preview in the dropdown now updates live as content changes.
- **Fixed**: Resolved an intermittent issue where the addon window could close unexpectedly.
- **Fixed**: Header-only CSV input now correctly stops import when "First row is header" is enabled.
- **Improved**: Live delimiter/note-type preview is now debounced to reduce UI lag on large pasted CSV content.

### [2025-11-01]

- **Added**: "Lock Target Deck" option to persist the selected deck across imports and sessions.
- **Added**: The success message now shows the name of the deck cards were imported into.
- **Improved**: The addon window is now non-modal, allowing interaction with the main Anki window.
- **Fixed**: The addon window no longer always stays on top of the main Anki window.
- **Fixed**: Resolved a crash on startup with newer Anki versions related to window handling.
