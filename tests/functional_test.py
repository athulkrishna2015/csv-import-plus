import os
import sys
import unittest
import tempfile
import shutil
import types
import json
from pathlib import Path

# Add parent directory and addon directory to path
sys.path.append(str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parents[1] / "addon"))

from anki.collection import Collection
import addon.importer as importer
import addon.detector as detector
import addon.anki_helpers as anki_helpers

class _DummyCombo:
    def __init__(self, text: str, index: int = 0):
        self._text = text
        self._index = index

    def currentText(self):
        return self._text

    def currentIndex(self):
        return self._index

    def findText(self, text):
        return self._index

    def setCurrentIndex(self, index):
        self._index = index

class TestImporterFunctional(unittest.TestCase):
    def setUp(self):
        # Create a temp directory for the collection
        self.temp_dir = tempfile.mkdtemp()
        self.col_path = os.path.join(self.temp_dir, "collection.anki2")
        self.col = Collection(self.col_path)

        # Mock mw
        import aqt
        from aqt.qt import QApplication
        app = QApplication.instance()
        if not app:
            app = QApplication(sys.argv)
        aqt.mw = types.SimpleNamespace()
        aqt.mw.col = self.col
        aqt.mw.progress = types.SimpleNamespace(start=lambda: None, finish=lambda: None)
        aqt.mw.reset = lambda: None
        aqt.mw.checkpoint = lambda *args, **kwargs: None
        aqt.mw.app = app
        aqt.mw.mediaServer = types.SimpleNamespace(set_page_html=lambda *args, **kwargs: None)
        aqt.mw.serverURL = lambda: "http://localhost/"

        # Import modules and bind their mw references to our mock mw
        import addon.dialog as dialog_mod
        import addon.detector as detector_mod
        import addon.anki_helpers as anki_helpers_mod
        import addon.importer as importer_mod
        import addon.tabs.import_tab as import_tab_mod
        import addon.tabs.history_tab as history_tab_mod
        import addon.tabs.advanced_tab as advanced_tab_mod
        import addon.tabs.support_tab as support_tab_mod
        import addon.main as main_mod

        dialog_mod.mw = aqt.mw
        detector_mod.mw = aqt.mw
        anki_helpers_mod.mw = aqt.mw
        importer_mod.mw = aqt.mw
        import_tab_mod.mw = aqt.mw
        history_tab_mod.mw = aqt.mw
        advanced_tab_mod.mw = aqt.mw
        support_tab_mod.mw = aqt.mw
        main_mod.mw = aqt.mw

        import aqt.utils
        self._old_askUser = aqt.utils.askUser
        aqt.utils.askUser = lambda *args, **kwargs: True

        # Get default deck and model
        self.deck_id = self.col.decks.id("Default")
        self.model = self.col.models.by_name("Basic")
        self.model_id = self.model["id"]

    def tearDown(self):
        import aqt.utils
        aqt.utils.askUser = self._old_askUser
        self.col.close()
        shutil.rmtree(self.temp_dir)

    def test_functional_import_duplicate_mode(self):
        # Initial import (Duplicate Mode)
        deck_combo = _DummyCombo("Default", 0)
        notetype_combo = _DummyCombo("Basic", 0)
        delimiter_combo = _DummyCombo("Comma (,)", 1)
        header_check = types.SimpleNamespace(isChecked=lambda: False)

        deck_infos = [types.SimpleNamespace(name="Default", id=self.deck_id)]
        model_infos = [types.SimpleNamespace(name="Basic", id=self.model_id)]

        raw_csv = "Front1,Back1\nFront2,Back2"

        res = importer.do_import(
            raw_csv,
            deck_combo,
            deck_infos,
            notetype_combo,
            model_infos,
            header_check,
            delimiter_combo,
            allow_html=True,
            existing_notes_index=2, # Duplicate
            tag_all="tagA",
        )
        self.assertEqual(res["added"], 2)
        self.assertEqual(res["updated"], 0)

        # Verify notes in database
        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0].fields[0], "Front1")
        self.assertEqual(notes[0].tags, ["tagA"])

    def test_functional_import_field_mapping(self):
        deck_combo = _DummyCombo("Default", 0)
        notetype_combo = _DummyCombo("Basic", 0)
        delimiter_combo = _DummyCombo("Comma (,)", 1)
        header_check = types.SimpleNamespace(isChecked=lambda: False)

        deck_infos = [types.SimpleNamespace(name="Default", id=self.deck_id)]
        model_infos = [types.SimpleNamespace(name="Basic", id=self.model_id)]

        raw_csv = "ValA,ValB,tagX\nValC,ValD,tagY"
        
        # Mapping: Front maps to col 1 (ValB), Back maps to col 0 (ValA), Tags maps to col 2 (tagX)
        field_mapping = {
            "Front": 1,
            "Back": 0,
            "Tags": 2
        }

        res = importer.do_import(
            raw_csv,
            deck_combo,
            deck_infos,
            notetype_combo,
            model_infos,
            header_check,
            delimiter_combo,
            allow_html=True,
            existing_notes_index=2, # Duplicate
            field_mapping=field_mapping
        )
        self.assertEqual(res["added"], 2)

        # Verify notes in database have correct mapping and tags
        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertEqual(len(notes), 2)
        # Note 0
        self.assertEqual(notes[0].fields[0], "ValB") # Front
        self.assertEqual(notes[0].fields[1], "ValA") # Back
        self.assertEqual(notes[0].tags, ["tagX"])
        # Note 1
        self.assertEqual(notes[1].fields[0], "ValD") # Front
        self.assertEqual(notes[1].fields[1], "ValC") # Back
        self.assertEqual(notes[1].tags, ["tagY"])

    def test_functional_import_html_escaping(self):
        deck_combo = _DummyCombo("Default", 0)
        notetype_combo = _DummyCombo("Basic", 0)
        delimiter_combo = _DummyCombo("Comma (,)", 1)
        header_check = types.SimpleNamespace(isChecked=lambda: False)
        deck_infos = [types.SimpleNamespace(name="Default", id=self.deck_id)]
        model_infos = [types.SimpleNamespace(name="Basic", id=self.model_id)]

        # Allow HTML = False
        raw_csv = "<b>Bold</b>,<i>Italic</i>\n\"Line1\nLine2\",Back"
        res = importer.do_import(
            raw_csv,
            deck_combo,
            deck_infos,
            notetype_combo,
            model_infos,
            header_check,
            delimiter_combo,
            allow_html=False,
            existing_notes_index=2,
        )
        # Get first note
        nids = self.col.find_notes("")
        notes = [self.col.get_note(nid) for nid in nids]
        self.assertEqual(notes[0].fields[0], "&lt;b&gt;Bold&lt;/b&gt;")
        self.assertEqual(notes[0].fields[1], "&lt;i&gt;Italic&lt;/i&gt;")
        self.assertEqual(notes[1].fields[0], "Line1<br>Line2")

    def test_functional_import_update_and_preserve_modes(self):
        deck_combo = _DummyCombo("Default", 0)
        notetype_combo = _DummyCombo("Basic", 0)
        delimiter_combo = _DummyCombo("Comma (,)", 1)
        header_check = types.SimpleNamespace(isChecked=lambda: False)
        deck_infos = [types.SimpleNamespace(name="Default", id=self.deck_id)]
        model_infos = [types.SimpleNamespace(name="Basic", id=self.model_id)]

        # 1. Add initial note
        importer.do_import(
            "MatchFront,OldBack",
            deck_combo,
            deck_infos,
            notetype_combo,
            model_infos,
            header_check,
            delimiter_combo,
            existing_notes_index=2, # Duplicate
        )

        # 2. Import with PRESERVE (Existing notes mode = 1)
        res = importer.do_import(
            "MatchFront,NewBack",
            deck_combo,
            deck_infos,
            notetype_combo,
            model_infos,
            header_check,
            delimiter_combo,
            existing_notes_index=1, # Preserve
        )
        self.assertEqual(res["added"], 0)
        self.assertEqual(res["updated"], 0)
        
        # Verify it wasn't modified
        nids = self.col.find_notes("")
        notes = [self.col.get_note(nid) for nid in nids]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].fields[1], "OldBack")

        # 3. Import with UPDATE (Existing notes mode = 0)
        res = importer.do_import(
            "MatchFront,NewBack",
            deck_combo,
            deck_infos,
            notetype_combo,
            model_infos,
            header_check,
            delimiter_combo,
            existing_notes_index=0, # Update
            tag_all="tagAll",
            tag_updated="tagUpdate",
        )
        self.assertEqual(res["added"], 0)
        self.assertEqual(res["updated"], 1)

        # Verify it was updated and tagged
        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].fields[1], "NewBack")
        self.assertTrue("tagAll" in notes[0].tags)
        self.assertTrue("tagUpdate" in notes[0].tags)

    def test_single_file_browse_import_not_empty(self):
        # Create a temp CSV file
        file_path = os.path.join(self.temp_dir, "single.csv")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write("Front,Back\nMyFrontVal,MyBackVal")
            
        import aqt
        aqt.mw.addonManager = types.SimpleNamespace(
            getConfig=lambda *args: {},
            writeConfig=lambda *args: None,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )
        import addon.dialog as dialog_mod
        dialog_mod.mw = aqt.mw
        
        from addon.dialog import CSVImportPlusDialog
        dialog = CSVImportPlusDialog(None)
        dialog.header_check.setChecked(True)
        
        # Load the file via load_files (the drag-and-drop path)
        dialog.load_files([file_path])

        # Drag-and-drop of a single file uses the bulk-table UI
        self.assertEqual(dialog.file_paths, [file_path])
        self.assertEqual(dialog.file_path, "")
        self.assertEqual(dialog.import_tab_widget.content_stack.currentIndex(), 1)
        self.assertEqual(dialog.import_tab_widget.bulk_table.rowCount(), 1)
        self.assertEqual(dialog.import_tab_widget.bulk_table.columnCount(), 7)
        self.assertEqual(
            dialog.import_tab_widget.bulk_table.horizontalHeaderItem(1).text(),
            "Date Created",
        )
        self.assertTrue(
            dialog.import_tab_widget.bulk_table.item(0, 1).text()
        )
        
        # Run import
        dialog.do_import()
        
        # Verify notes in database
        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertEqual(len(notes), 1)
        print("SINGLE FILE BROWSE FIELDS:", notes[0].fields)
        self.assertEqual(notes[0].fields[0], "MyFrontVal")
        self.assertEqual(notes[0].fields[1], "MyBackVal")
        
        dialog.accept()

    def test_explicit_open_single_file_uses_text_editor(self):
        # Browse…/explicit open of one file: normal text-editor (paste) UI,
        # and importing from it works as before.
        file_path = os.path.join(self.temp_dir, "explicit.csv")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write("Front,Back\nExpFront,ExpBack")

        import aqt
        aqt.mw.addonManager = types.SimpleNamespace(
            getConfig=lambda *args: {},
            writeConfig=lambda *args: None,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )
        import addon.dialog as dialog_mod
        dialog_mod.mw = aqt.mw

        from addon.dialog import CSVImportPlusDialog
        dialog = CSVImportPlusDialog(None)
        dialog.header_check.setChecked(True)
        dialog.load_file_from_path(file_path)

        self.assertEqual(dialog.file_path, file_path)
        self.assertEqual(dialog.file_paths, [])
        self.assertEqual(dialog.import_tab_widget.content_stack.currentIndex(), 0)
        # Dialog itself is not shown in tests, so check hidden state directly.
        self.assertFalse(dialog.import_tab_widget.paste_clipboard_btn.isHidden())
        self.assertFalse(dialog.import_tab_widget.anki_btn.isHidden())

        dialog.do_import()
        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].fields, ["ExpFront", "ExpBack"])
        dialog.accept()

    def test_drop_single_file_on_editor_uses_table(self):
        # Drag-and-drop (here: dropped onto the CSV editor widget) of one
        # file triggers the bulk-table UI.
        file_path = os.path.join(self.temp_dir, "dropped.csv")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write("Front,Back\nDropFront,DropBack")

        import aqt
        aqt.mw.addonManager = types.SimpleNamespace(
            getConfig=lambda *args: {},
            writeConfig=lambda *args: None,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )
        import addon.dialog as dialog_mod
        dialog_mod.mw = aqt.mw

        from aqt.qt import QApplication, QMimeData, QUrl, Qt
        try:
            from PyQt6.QtGui import QDragEnterEvent, QDropEvent
            from PyQt6.QtCore import QPointF
        except Exception:
            from aqt.qt import QDragEnterEvent, QDropEvent, QPointF

        from addon.dialog import CSVImportPlusDialog
        dialog = CSVImportPlusDialog(None)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(file_path)])
        enter = QDragEnterEvent(
            QPointF(10, 10), Qt.DropAction.CopyAction, mime,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(dialog.csv_text, enter)
        drop = QDropEvent(
            QPointF(10, 10), Qt.DropAction.CopyAction, mime,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(dialog.csv_text, drop)

        self.assertEqual(dialog.import_tab_widget.content_stack.currentIndex(), 1)
        self.assertEqual(dialog.file_paths, [file_path])
        self.assertEqual(dialog.import_tab_widget.bulk_table.rowCount(), 1)

        # The per-row Remove button carries a visible text label.
        from addon.tabs.import_tab import BULK_COLUMN_INDEX as CI
        actions_widget = dialog.import_tab_widget.bulk_table.cellWidget(0, CI["actions"])
        remove_btn = actions_widget.layout().itemAt(0).widget()
        self.assertEqual(remove_btn.text(), "Remove")
        dialog.accept()

    def test_disable_auto_detection(self):
        import aqt
        aqt.mw.addonManager = types.SimpleNamespace(
            getConfig=lambda *args: {"disable_notetype_auto_detect": True, "disable_delimiter_auto_detect": True},
            writeConfig=lambda *args: None,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )
        import addon.dialog as dialog_mod
        dialog_mod.mw = aqt.mw
        
        from addon.dialog import CSVImportPlusDialog
        dialog = CSVImportPlusDialog(None)
        
        # Manually set combos to distinct values
        dialog.notetype_combo.setCurrentIndex(0)
        dialog.delimiter_combo.setCurrentIndex(1) # Comma (,)
        
        # Load CSV text with directives that would normally auto-detect/force something else
        csv_text = "#notetype:Cloze\nFront\tBack"
        dialog.csv_text.setPlainText(csv_text)
        
        # The auto-detections should be skipped
        self.assertEqual(dialog.notetype_combo.currentIndex(), 0)
        self.assertEqual(dialog.delimiter_combo.currentIndex(), 1)
        
        dialog.accept()

    def test_drag_drop_filter_and_dialog_load(self):
        from addon.main import is_valid_csv_text

        # Test is_valid_csv_text helper
        self.assertTrue(is_valid_csv_text("a,b\nc,d"))
        self.assertTrue(is_valid_csv_text("#notetype:Basic\na,b"))
        self.assertFalse(is_valid_csv_text(""))
        self.assertFalse(is_valid_csv_text("single_column_no_delimiters"))

    def test_bulk_import_dialog(self):
        # Create some temp CSV files
        file1 = os.path.join(self.temp_dir, "test1.csv")
        with open(file1, "w", encoding="utf-8") as f:
            f.write("Front,Back\nFront1,Back1\nFront2,Back2")

        file2 = os.path.join(self.temp_dir, "test2.csv")
        with open(file2, "w", encoding="utf-8") as f:
            f.write("#notetype:Basic\nFront,Back\nFront3,Back3\nFront4,Back4")

        # Mock mw configuration and properties
        import aqt
        aqt.mw.addonManager = types.SimpleNamespace(
            getConfig=lambda *args: {},
            writeConfig=lambda *args: None,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )
        import addon.dialog as dialog_mod
        import addon.detector as detector_mod
        import addon.anki_helpers as anki_helpers_mod
        import addon.importer as importer_mod
        dialog_mod.mw = aqt.mw
        detector_mod.mw = aqt.mw
        anki_helpers_mod.mw = aqt.mw
        importer_mod.mw = aqt.mw

        from addon.dialog import CSVImportPlusDialog
        
        # Instantiate Main Dialog
        dialog = CSVImportPlusDialog(None)
        dialog.header_check.setChecked(True)
        
        # Load multiple files to enter bulk mode
        dialog.load_files([file1, file2])
        self.assertEqual(len(dialog.file_paths), 2)
        
        # Verify bulk table row count and items
        self.assertEqual(dialog.import_tab_widget.bulk_table.rowCount(), 2)
        self.assertEqual(dialog.import_tab_widget.bulk_table.item(0, 0).text(), "test1.csv")
        self.assertEqual(dialog.import_tab_widget.bulk_table.item(1, 0).text(), "test2.csv")

        # Run bulk import
        dialog.do_import()

        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertEqual(len(notes), 4)
        self.assertEqual(notes[0].fields[0], "Front1")
        self.assertEqual(notes[0].fields[1], "Back1")
        
        # Test add/remove paths
        dialog.add_file_paths([file1])  # Duplicate, should not add
        self.assertEqual(len(dialog.file_paths), 2)
        
        file3 = os.path.join(self.temp_dir, "test3.csv")
        dialog.add_file_paths([file3])
        self.assertEqual(len(dialog.file_paths), 3)

        # Cleanup dialog
        dialog.accept()

    def test_bulk_table_sort_date_and_layout_persist(self):
        import aqt
        import copy

        from addon.tabs.import_tab import BULK_COLUMN_INDEX as CI

        # Dict-backed config store: simulates addon config surviving a restart.
        store = {}

        def _get_config(_name=None):
            return copy.deepcopy(store)

        def _write_config(_name, cfg):
            store.clear()
            store.update(copy.deepcopy(cfg))

        aqtmw = aqt.mw
        aqtmw.addonManager = types.SimpleNamespace(
            getConfig=_get_config,
            writeConfig=_write_config,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )

        def mkfile(name, nrows, ts):
            path = os.path.join(self.temp_dir, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(
                    "Front,Back\n"
                    + "".join(f"F{name}{i},B{i}\n" for i in range(nrows))
                )
            os.utime(path, (ts, ts))
            return path

        base_ts = 1700000000
        fb = mkfile("b.csv", 3, base_ts + 200)
        fa = mkfile("a.csv", 1, base_ts + 300)
        fc = mkfile("c.csv", 2, base_ts + 100)

        from addon.dialog import CSVImportPlusDialog

        dialog = CSVImportPlusDialog(None)
        dialog.header_check.setChecked(True)
        dialog.load_files([fb, fa, fc])

        table = dialog.import_tab_widget.bulk_table
        header = table.horizontalHeader()
        names = lambda t: [
            t.item(r, CI["name"]).text() for r in range(t.rowCount())
        ]

        self.assertEqual(names(table), ["b.csv", "a.csv", "c.csv"])
        self.assertTrue(table.item(0, CI["date_created"]).text())

        # Clicking "File Name" sorts ascending, clicking again descending.
        header.sectionClicked.emit(CI["name"])
        self.assertEqual(names(table), ["a.csv", "b.csv", "c.csv"])
        header.sectionClicked.emit(CI["name"])
        self.assertEqual(names(table), ["c.csv", "b.csv", "a.csv"])
        self.assertEqual(store["bulk_table_sort_column"], "name")
        self.assertEqual(store["bulk_table_sort_order"], "desc")

        # Rows sorts numerically; Date Created sorts by file timestamp.
        header.sectionClicked.emit(CI["rows"])
        self.assertEqual(names(table), ["a.csv", "c.csv", "b.csv"])
        header.sectionClicked.emit(CI["date_created"])
        self.assertEqual(names(table), ["c.csv", "b.csv", "a.csv"])

        # Resizing / moving a column and saving persists width and position.
        header.resizeSection(CI["name"], 333)
        header.moveSection(header.visualIndex(CI["name"]), 1)
        dialog._save_bulk_table_prefs()
        self.assertEqual(store["bulk_table_column_widths"]["name"], 333)
        self.assertEqual(store["bulk_table_column_order"][1], "name")
        dialog.accept()

        # A new dialog (restart) restores sort, width and column position,
        # and applies the remembered sort to the next load.
        dialog2 = CSVImportPlusDialog(None)
        header2 = dialog2.import_tab_widget.bulk_table.horizontalHeader()
        self.assertEqual(header2.sortIndicatorSection(), CI["date_created"])
        self.assertEqual(header2.sectionSize(CI["name"]), 333)
        self.assertEqual(header2.logicalIndex(1), CI["name"])

        dialog2.header_check.setChecked(True)
        dialog2.load_files([fb, fa, fc])
        self.assertEqual(
            names(dialog2.import_tab_widget.bulk_table),
            ["c.csv", "b.csv", "a.csv"],
        )
        dialog2.accept()

    def test_addon_config_defaults_file_exists_for_restart_persistence(self):
        # Anki's Addons.getConfig() returns None without config.json and does
        # not merge saved user values from meta.json. Supplying even an empty
        # defaults file lets Anki merge the saved sort/layout preferences.
        config_path = Path(__file__).resolve().parents[1] / "addon" / "config.json"
        self.assertTrue(config_path.is_file())
        with config_path.open(encoding="utf-8") as f:
            self.assertIsInstance(json.load(f), dict)

    def test_separator_html_directives_and_drop_parity(self):
        # Regression: #separator/#html/#notetype must behave identically in
        # paste mode and drag-and-drop (bulk) mode. The data lines have no
        # semicolons (commas only inside cloze text), so a comma sniff would
        # shred rows; the directive must force ';' and Cloze everywhere.
        import aqt
        aqt.mw.addonManager = types.SimpleNamespace(
            getConfig=lambda *args: {},
            writeConfig=lambda *args: None,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )
        import addon.dialog as dialog_mod
        dialog_mod.mw = aqt.mw

        from addon.dialog import CSVImportPlusDialog
        from addon.tabs.import_tab import BULK_COLUMN_INDEX as CI

        sample = (
            "#separator:Semicolon\n#html:true\n#notetype:cloze\n"
            "Line {{c1::one, two}} cloze\nLine {{c1::three}} cloze"
        )
        file_path = os.path.join(self.temp_dir, "directives.csv")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(sample)

        dialog = CSVImportPlusDialog(None)
        dialog.header_check.setChecked(False)

        # --- Paste mode ---
        dialog.csv_text.setPlainText(sample)
        dialog.on_content_changed()
        cloze_idx = dialog.notetype_combo.findText("Cloze")
        self.assertGreaterEqual(cloze_idx, 0)
        self.assertEqual(dialog.notetype_combo.currentIndex(), cloze_idx)
        self.assertEqual(dialog.delimiter_combo.currentIndex(), 3)  # Semicolon (;)
        self.assertTrue(dialog.allow_html_check.isChecked())
        self.assertIn("Semicolon", dialog.status_label.text())
        self.assertIn("2 row(s)", dialog.status_label.text())

        # --- Drag-and-drop (bulk table) mode ---
        dialog.load_files([file_path])
        table = dialog.import_tab_widget.bulk_table
        self.assertEqual(table.item(0, CI["rows"]).text(), "2")
        row_model = table.cellWidget(0, CI["notetype"])
        self.assertEqual(row_model.currentText(), "Cloze")
        row_delim = table.cellWidget(0, CI["delimiter"])
        self.assertEqual(row_delim.currentIndex(), 3)
        # Main UI must stay in sync for a single dropped file.
        self.assertEqual(dialog.notetype_combo.currentText(), "Cloze")
        mapping_fields = list(getattr(dialog, "mapping_dropdowns", {}).keys())
        self.assertNotIn("Front", mapping_fields)

        # Import must produce Cloze notes with intact single fields.
        dialog.do_import()
        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertEqual(len(notes), 2)
        for note in notes:
            self.assertEqual(note.note_type()["name"], "Cloze")
            self.assertEqual(note.fields[0].count("{{c1::"), 1)
        dialog.accept()

    def test_quick_import_clipboard_sequential_mapping(self):
        import aqt
        from aqt.qt import QApplication
        # Mock clipboard text
        mock_clipboard = types.SimpleNamespace(
            text=lambda: "ClipFront,ClipBack,ClipField3,ClipTag",
            dataChanged=types.SimpleNamespace(connect=lambda *args: None)
        )
        old_clipboard = QApplication.clipboard
        QApplication.clipboard = lambda *args: mock_clipboard
        
        try:
            aqt.mw.addonManager = types.SimpleNamespace(
                getConfig=lambda *args: {},
                writeConfig=lambda *args: None,
                addonFromModule=lambda *args: "csv_import_plus_dev",
                addonMeta=lambda *args: {},
            )
            import addon.dialog as dialog_mod
            dialog_mod.mw = aqt.mw
            
            from addon.dialog import CSVImportPlusDialog
            dialog = CSVImportPlusDialog(None)
            
            # Assume mapping is empty or set to (Nothing) in the GUI
            # (Since no file/text is loaded, mapping defaults to None/Nothing)
            # Verify quick import clipboard uses sequential fallback instead of empty mapping
            dialog.quick_import_clipboard()
            
            # Verify notes in database
            notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0].fields[0], "ClipFront")
            self.assertEqual(notes[0].fields[1], "ClipBack")
            self.assertEqual(notes[0].fields[2], "ClipField3")
            self.assertEqual(notes[0].tags, ["ClipTag"])
            
            dialog.accept()
        finally:
            QApplication.clipboard = old_clipboard

    def test_bulk_import_mismatched_notetype_mapping_fallback(self):
        # Create temp files
        file1 = os.path.join(self.temp_dir, "mismatched1.csv")
        with open(file1, "w", encoding="utf-8") as f:
            f.write("Front,Back\nValF1,ValB1")

        # Mock mw configuration
        import aqt
        aqt.mw.addonManager = types.SimpleNamespace(
            getConfig=lambda *args: {},
            writeConfig=lambda *args: None,
            addonFromModule=lambda *args: "csv_import_plus_dev",
            addonMeta=lambda *args: {},
        )
        import addon.dialog as dialog_mod
        dialog_mod.mw = aqt.mw

        from addon.dialog import CSVImportPlusDialog
        dialog = CSVImportPlusDialog(None)
        
        # Explicitly configure a mapping in mapping_dropdowns for a different note type/fields
        from aqt.qt import QComboBox
        combo1 = QComboBox()
        combo1.addItem("Col 1", 0)
        dialog.mapping_dropdowns = {
            "MismatchedField": combo1
        }
        
        # Load files and run import
        dialog.load_files([file1])
        dialog.do_import()

        # Since "MismatchedField" does not match "Front" or "Back", the mapping is invalid for Basic note type.
        # It should fall back to sequential mapping and import Front and Back correctly.
        notes = [self.col.get_note(nid) for nid in self.col.find_notes("")]
        self.assertTrue(len(notes) >= 1)
        target_note = None
        for n in notes:
            if n.fields[0] == "ValF1":
                target_note = n
                break
        self.assertIsNotNone(target_note)
        self.assertEqual(target_note.fields[1], "ValB1")
        
        dialog.accept()

if __name__ == "__main__":
    unittest.main()
