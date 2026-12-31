# -*- coding: utf-8 -*-

import os
import csv
import io
from datetime import datetime

from aqt import mw
from aqt.qt import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QKeySequence,
    QShortcut,
    QPlainTextEdit,
    QTimer,
    Qt,
    QVBoxLayout,
    QTreeWidgetItem,
    QPushButton,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QComboBox,
    QLineEdit,
    QFormLayout,
    QGroupBox,
    QProgressBar,
    QCompleter,
    QWidget,
)

from . import anki_helpers
from . import bettersearch_bridge
from . import detector
from . import importer
from . import ui
from .tabs.import_tab import (
    BULK_COLUMN_INDEX,
    BULK_COLUMN_KEYS,
    BULK_DEFAULT_COLUMN_WIDTHS,
    BULK_SORTABLE_KEYS,
    COL_ACTIONS,
    COL_DATE_CREATED,
    COL_DELIMITER,
    COL_NAME,
    COL_NOTETYPE,
    COL_ROWS,
    COL_STATUS,
)

PROFILE_KEY_LAST_DIR = "csv_import_plus_last_dir"
CONFIG_KEY_CONFIRM_CLIPBOARD_QUICK_IMPORT = "confirm_clipboard_quick_import"
CONFIG_KEY_ALLOW_ANY_CLIPBOARD_QUICK_IMPORT = "allow_any_clipboard_quick_import"
# Bulk-table preferences, persisted in the addon config (survives restarts).
CONFIG_KEY_BULK_SORT_COLUMN = "bulk_table_sort_column"
CONFIG_KEY_BULK_SORT_ORDER = "bulk_table_sort_order"
CONFIG_KEY_BULK_COLUMN_ORDER = "bulk_table_column_order"
CONFIG_KEY_BULK_COLUMN_WIDTHS = "bulk_table_column_widths"


def file_created_timestamp(path):
    """Timestamp shown/sorted in the Date Created column for *path*.

    Uses the birth time where the platform exposes it, otherwise the file's
    modification time (the time a downloaded/generated CSV was written).
    Returns 0.0 for files that can no longer be stat'ed.
    """
    try:
        st = os.stat(path)
    except Exception:
        return 0.0
    birthtime = getattr(st, "st_birthtime", None)
    if birthtime:
        return float(birthtime)
    return float(st.st_mtime)


def format_created_timestamp(timestamp):
    if not timestamp:
        return ""
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


class CSVImportPlusDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.deck_infos = []
        self.model_infos = []
        # State
        self.file_path = ""
        self.file_paths = []
        self.locked_deck_name = None
        self.confirm_clipboard_quick_import = False
        self.allow_any_clipboard_quick_import = False
        # Bulk-table sort state: column key (see BULK_COLUMN_KEYS) + "asc"/"desc".
        self.bulk_sort_column = None
        self.bulk_sort_order = "asc"
        self.bulk_file_details = []
        self._restoring_bulk_table = False
        self._delimiter_set_by_directive = False
        self._bulk_header_save_timer = QTimer(self)
        self._bulk_header_save_timer.setSingleShot(True)
        self._bulk_header_save_timer.timeout.connect(self._save_bulk_table_prefs)
        self._analysis_timer = QTimer(self)
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.timeout.connect(self.on_content_changed)
        self.setup_ui()
        self.refresh_decks()
        self.model_infos = self.get_model_infos()
        self.notetype_combo.clear()
        self.notetype_combo.addItems([m.name for m in self.model_infos])
        self.notetype_combo.currentIndexChanged.connect(self.on_notetype_changed)
        self.update_field_mapping_ui()
        self._clipboard = QApplication.clipboard()
        if self._clipboard is not None:
            self._clipboard.dataChanged.connect(
                self.update_quick_clipboard_button_state
            )
        self.update_quick_clipboard_button_state()
        self._update_bettersearch_buttons()
        self.load_config()
        self.allow_html_check.stateChanged.connect(lambda _: self.save_config())
        self.existing_notes_combo.currentIndexChanged.connect(lambda _: self.save_config())
        self.match_scope_combo.currentIndexChanged.connect(lambda _: self.save_config())
        self.tag_all_edit.textChanged.connect(lambda _: self.save_config())
        self.tag_updated_edit.textChanged.connect(lambda _: self.save_config())
        self.history_tab_widget.refresh_history()

        self.undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self)
        self.undo_shortcut.activated.connect(self.on_anki_undo)
        
        self.redo_shortcut = QShortcut(QKeySequence("Ctrl+Y"), self)
        self.redo_shortcut.activated.connect(self.on_anki_redo)
        
        self.redo_shortcut_shift = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        self.redo_shortcut_shift.activated.connect(self.on_anki_redo)
        self.setAcceptDrops(True)

    def closeEvent(self, event):
        # Flush a pending debounced header resize/move save so the last
        # width/position change is not lost when the dialog is closed.
        try:
            if self._bulk_header_save_timer.isActive():
                self._bulk_header_save_timer.stop()
                self._save_bulk_table_prefs()
        except Exception:
            pass
        self.deleteLater()
        event.accept()

    @staticmethod
    def _valid_paths_from_mime(mime_data):
        paths = []
        if mime_data is not None and mime_data.hasUrls():
            for url in mime_data.urls():
                path = url.toLocalFile()
                if path and not os.path.isdir(path) and path.lower().endswith(('.csv', '.txt', '.tsv')):
                    paths.append(path)
        return paths

    def handle_dropped_file_paths(self, valid_paths):
        """Load dropped file(s) into the bulk table (even a single file).

        Used by the dialog's own drop handler as well as by child widgets
        (CSV editor, bulk table) that would otherwise swallow the drop.
        Returns True if the paths were handled.
        """
        if not valid_paths:
            return False
        if self.file_paths:
            self.add_file_paths(valid_paths)
        elif self.file_path:
            all_paths = [self.file_path]
            for p in valid_paths:
                if p not in all_paths:
                    all_paths.append(p)
            self.load_files(all_paths)
        else:
            self.load_files(valid_paths)
        return True

    def dragEnterEvent(self, event):
        if self._valid_paths_from_mime(event.mimeData()):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self._valid_paths_from_mime(event.mimeData()):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if self.handle_dropped_file_paths(
            self._valid_paths_from_mime(event.mimeData())
        ):
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    # -------------------- UI --------------------
    setup_ui = ui.setup_ui

    def on_anki_undo(self):
        focused = QApplication.focusWidget()
        if focused is getattr(self, "csv_text", None) or isinstance(focused, QLineEdit):
            if hasattr(focused, "undo"):
                focused.undo()
                return
        if hasattr(mw, "onUndo"):
            mw.onUndo()
            self.history_tab_widget.refresh_history()

    def on_anki_redo(self):
        focused = QApplication.focusWidget()
        if focused is getattr(self, "csv_text", None) or isinstance(focused, QLineEdit):
            if hasattr(focused, "redo"):
                focused.redo()
                return
        if hasattr(mw, "onRedo"):
            mw.onRedo()
            self.history_tab_widget.refresh_history()

    # -------------------- Config --------------------
    def _get_config_name(self):
        return mw.addonManager.addonFromModule(__name__)

    def load_config(self):
        config = mw.addonManager.getConfig(self._get_config_name()) or {}

        if not getattr(mw, 'csv_import_plus_history_loaded', False):
            if config.get("remember_history", False):
                mw.csv_import_plus_history = config.get("saved_history", [])
            else:
                mw.csv_import_plus_history = []
            mw.csv_import_plus_history_loaded = True

        self.confirm_clipboard_quick_import = config.get(
            CONFIG_KEY_CONFIRM_CLIPBOARD_QUICK_IMPORT, False
        )
        self.allow_any_clipboard_quick_import = config.get(
            CONFIG_KEY_ALLOW_ANY_CLIPBOARD_QUICK_IMPORT, False
        )
        
        self.advanced_tab_widget.load_config(config)
        self._load_bulk_table_prefs(config)
        self.locked_deck_name = config.get("locked_deck_name")

        # Load new importer settings
        self.allow_html_check.blockSignals(True)
        self.allow_html_check.setChecked(config.get("allow_html", True))
        self.allow_html_check.blockSignals(False)

        existing_idx = config.get("existing_notes_index", 2)
        if not isinstance(existing_idx, int) or not (0 <= existing_idx < self.existing_notes_combo.count()):
            existing_idx = 2
        self.existing_notes_combo.blockSignals(True)
        self.existing_notes_combo.setCurrentIndex(existing_idx)
        self.existing_notes_combo.blockSignals(False)

        match_idx = config.get("match_scope_index", 0)
        if not isinstance(match_idx, int) or not (0 <= match_idx < self.match_scope_combo.count()):
            match_idx = 0
        self.match_scope_combo.blockSignals(True)
        self.match_scope_combo.setCurrentIndex(match_idx)
        self.match_scope_combo.blockSignals(False)

        self.tag_all_edit.blockSignals(True)
        self.tag_all_edit.setText(config.get("tag_all", ""))
        self.tag_all_edit.blockSignals(False)

        self.tag_updated_edit.blockSignals(True)
        self.tag_updated_edit.setText(config.get("tag_updated", ""))
        self.tag_updated_edit.blockSignals(False)

        if self.deck_lock_check.isChecked() and self.locked_deck_name:
            idx = self.deck_combo.findText(self.locked_deck_name)
            if idx >= 0:
                self.deck_combo.setCurrentIndex(idx)

        self.update_quick_clipboard_button_state()

    def save_config(self):
        config = mw.addonManager.getConfig(self._get_config_name()) or {}
        self.advanced_tab_widget.save_config(config)
        
        config["locked_deck_name"] = self.locked_deck_name
        config[CONFIG_KEY_CONFIRM_CLIPBOARD_QUICK_IMPORT] = self.confirm_clipboard_quick_import
        config[CONFIG_KEY_ALLOW_ANY_CLIPBOARD_QUICK_IMPORT] = self.allow_any_clipboard_quick_import
        
        self._bulk_table_config_updates(config)

        # Save new importer settings
        config["allow_html"] = self.allow_html_check.isChecked()
        config["existing_notes_index"] = self.existing_notes_combo.currentIndex()
        config["match_scope_index"] = self.match_scope_combo.currentIndex()
        config["tag_all"] = self.tag_all_edit.text()
        config["tag_updated"] = self.tag_updated_edit.text()

        if self.remember_history_check.isChecked():
            config["saved_history"] = getattr(mw, "csv_import_plus_history", [])
        else:
            config.pop("saved_history", None)

        mw.addonManager.writeConfig(self._get_config_name(), config)

    # -------------------- Bulk table sort / column layout --------------------
    def _bulk_header(self):
        try:
            return self.import_tab_widget.bulk_table.horizontalHeader()
        except Exception:
            return None

    def _current_bulk_column_order(self):
        header = self._bulk_header()
        if header is None:
            return list(BULK_COLUMN_KEYS)
        order = []
        for visual in range(header.count()):
            logical = header.logicalIndex(visual)
            if 0 <= logical < len(BULK_COLUMN_KEYS):
                order.append(BULK_COLUMN_KEYS[logical])
        for key in BULK_COLUMN_KEYS:
            if key not in order:
                order.append(key)
        return order

    def _current_bulk_column_widths(self):
        header = self._bulk_header()
        if header is None:
            return dict(BULK_DEFAULT_COLUMN_WIDTHS)
        return {
            key: int(header.sectionSize(BULK_COLUMN_INDEX[key]))
            for key in BULK_COLUMN_KEYS
        }

    def _bulk_table_config_updates(self, config):
        """Write the current bulk-table sort/order/widths into *config*."""
        try:
            config[CONFIG_KEY_BULK_SORT_COLUMN] = self.bulk_sort_column
            config[CONFIG_KEY_BULK_SORT_ORDER] = self.bulk_sort_order
            config[CONFIG_KEY_BULK_COLUMN_ORDER] = self._current_bulk_column_order()
            config[CONFIG_KEY_BULK_COLUMN_WIDTHS] = self._current_bulk_column_widths()
        except Exception:
            pass
        return config

    def _save_bulk_table_prefs(self):
        if getattr(self, "_restoring_bulk_table", False):
            return
        try:
            config = mw.addonManager.getConfig(self._get_config_name()) or {}
        except Exception:
            return
        self._bulk_table_config_updates(config)
        try:
            mw.addonManager.writeConfig(self._get_config_name(), config)
        except Exception:
            pass

    def _schedule_bulk_table_save(self):
        if getattr(self, "_restoring_bulk_table", False):
            return
        try:
            self._bulk_header_save_timer.start(250)
        except Exception:
            self._save_bulk_table_prefs()

    @staticmethod
    def _normalise_bulk_column_key(value):
        if isinstance(value, str) and value in BULK_COLUMN_INDEX:
            return value
        if isinstance(value, int) and 0 <= value < len(BULK_COLUMN_KEYS):
            return BULK_COLUMN_KEYS[value]
        return None

    @staticmethod
    def _normalise_sort_order(value):
        if isinstance(value, int):
            return "desc" if value == 1 else "asc"
        text = str(value or "").strip().lower()
        if text in ("desc", "descending", "1", "reverse"):
            return "desc"
        return "asc"

    def _load_bulk_table_prefs(self, config):
        """Restore bulk-table sort, column order and widths from *config*."""
        header = self._bulk_header()
        if header is None or not isinstance(config, dict):
            return
        sort_column = self._normalise_bulk_column_key(
            config.get(CONFIG_KEY_BULK_SORT_COLUMN)
        )
        if sort_column == "actions":
            sort_column = None
        self.bulk_sort_column = sort_column
        self.bulk_sort_order = self._normalise_sort_order(
            config.get(CONFIG_KEY_BULK_SORT_ORDER, "asc")
        )

        saved_order = []
        raw_order = config.get(CONFIG_KEY_BULK_COLUMN_ORDER) or []
        if isinstance(raw_order, (list, tuple)):
            for value in raw_order:
                key = self._normalise_bulk_column_key(value)
                if key and key not in saved_order:
                    saved_order.append(key)
        for key in BULK_COLUMN_KEYS:
            if key not in saved_order:
                saved_order.append(key)

        saved_widths = {}
        raw_widths = config.get(CONFIG_KEY_BULK_COLUMN_WIDTHS)
        if isinstance(raw_widths, dict):
            for key, value in raw_widths.items():
                norm_key = self._normalise_bulk_column_key(key)
                try:
                    width = int(value)
                except Exception:
                    continue
                if norm_key and width >= 20:
                    saved_widths[norm_key] = min(width, 4000)
        elif isinstance(raw_widths, (list, tuple)):
            for idx, value in enumerate(raw_widths[: len(BULK_COLUMN_KEYS)]):
                try:
                    width = int(value)
                except Exception:
                    continue
                if width >= 20:
                    saved_widths[BULK_COLUMN_KEYS[idx]] = min(width, 4000)

        self._restoring_bulk_table = True
        header.blockSignals(True)
        try:
            # Column order: move each logical section to its saved visual slot.
            for visual, key in enumerate(saved_order):
                logical = BULK_COLUMN_INDEX[key]
                current_visual = header.visualIndex(logical)
                if current_visual != visual and current_visual >= 0:
                    header.moveSection(current_visual, visual)
            for key, width in saved_widths.items():
                header.resizeSection(BULK_COLUMN_INDEX[key], width)
            if self.bulk_sort_column:
                header.setSortIndicator(
                    BULK_COLUMN_INDEX[self.bulk_sort_column],
                    Qt.SortOrder.DescendingOrder
                    if self.bulk_sort_order == "desc"
                    else Qt.SortOrder.AscendingOrder,
                )
            else:
                header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        except Exception:
            pass
        finally:
            header.blockSignals(False)
            self._restoring_bulk_table = False

    def on_bulk_header_clicked(self, logical_index):
        if not isinstance(logical_index, int) or not (
            0 <= logical_index < len(BULK_COLUMN_KEYS)
        ):
            return
        key = BULK_COLUMN_KEYS[logical_index]
        if key == "actions":
            # Keep the previous sort indicator when the Actions header is clicked.
            self._restore_bulk_sort_indicator()
            return
        if self.bulk_sort_column == key:
            self.bulk_sort_order = "desc" if self.bulk_sort_order == "asc" else "asc"
        else:
            self.bulk_sort_column = key
            self.bulk_sort_order = "asc"
        self._restore_bulk_sort_indicator()
        self._apply_bulk_sort()
        self.refresh_bulk_table_from_details()
        self._save_bulk_table_prefs()

    def _restore_bulk_sort_indicator(self):
        header = self._bulk_header()
        if header is None:
            return
        try:
            if self.bulk_sort_column:
                header.blockSignals(True)
                header.setSortIndicator(
                    BULK_COLUMN_INDEX[self.bulk_sort_column],
                    Qt.SortOrder.DescendingOrder
                    if self.bulk_sort_order == "desc"
                    else Qt.SortOrder.AscendingOrder,
                )
                header.blockSignals(False)
            else:
                header.blockSignals(True)
                header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
                header.blockSignals(False)
        except Exception:
            pass

    def _clear_bulk_sort(self):
        """Clear sorting (e.g. after a manual row drag) and persist that."""
        self.bulk_sort_column = None
        self.bulk_sort_order = "asc"
        self._restore_bulk_sort_indicator()
        self._save_bulk_table_prefs()

    def on_bulk_section_resized(self, logical_index, old_size, new_size):
        if not getattr(self, "_restoring_bulk_table", False):
            self._schedule_bulk_table_save()

    def on_bulk_section_moved(self, logical_index, old_visual_index, new_visual_index):
        if not getattr(self, "_restoring_bulk_table", False):
            self._schedule_bulk_table_save()

    def _bulk_sort_value(self, details, key):
        path = details.get("path", "")
        if key == "name":
            return os.path.basename(path).lower()
        if key == "date_created":
            ts = details.get("created_ts")
            if ts is None:
                ts = details.get("created")
            if ts is None:
                ts = file_created_timestamp(path) if path else 0.0
            try:
                return float(ts)
            except Exception:
                return 0.0
        if key == "delimiter":
            delim = details.get("delimiter", ",")
            try:
                return detector.get_delimiter_name(delim).lower()
            except Exception:
                return str(delim).lower()
        if key == "notetype":
            model_idx = details.get("model_idx")
            if model_idx is not None and 0 <= model_idx < len(self.model_infos):
                return self.model_infos[model_idx].name.lower()
            return ""
        if key == "rows":
            try:
                return int(details.get("rows_count", 0))
            except Exception:
                return 0
        if key == "status":
            return str(details.get("status", "Ready")).lower()
        return os.path.basename(path).lower()

    def _apply_bulk_sort(self):
        """Sort bulk_file_details (and file_paths) by the persisted sort."""
        if not self.bulk_sort_column or not getattr(self, "bulk_file_details", None):
            return False
        key = self.bulk_sort_column
        if key not in BULK_SORTABLE_KEYS:
            return False
        self.bulk_file_details.sort(
            key=lambda d: self._bulk_sort_value(d, key),
            reverse=(self.bulk_sort_order == "desc"),
        )
        self.file_paths = [d["path"] for d in self.bulk_file_details]
        return True

    def save_history_if_needed(self):
        if hasattr(self, "remember_history_check") and self.remember_history_check.isChecked():
            self.save_config()

    def on_deck_lock_toggled(self, checked):
        if checked:
            self.locked_deck_name = self.deck_combo.currentText()
        else:
            self.locked_deck_name = None
        self.save_config()

    def on_clipboard_confirm_toggled(self, checked):
        self.confirm_clipboard_quick_import = checked
        self.save_config()

    def on_allow_any_clipboard_toggled(self, checked):
        self.allow_any_clipboard_quick_import = checked
        self.save_config()
        self.update_quick_clipboard_button_state()

    def on_header_check_toggled(self, checked):
        self.save_config()
        self.on_content_changed()

    def on_remember_history_toggled(self, checked):
        self.save_config()

    # -------------------- Deck/model helpers --------------------
    def refresh_decks(self, select_name: str | None = None):
        self.deck_infos = anki_helpers.refresh_decks(self.deck_combo, select_name)

    def create_subdeck(self):
        full_name = anki_helpers.create_subdeck(
            self.deck_combo, self.subdeck_edit, self.status_label
        )
        if full_name:
            self.refresh_decks(select_name=full_name)

    def get_model_infos(self):
        return anki_helpers.get_model_infos()

    # -------------------- BetterSearch (1052724801) filter dialogs --------------------
    def _update_bettersearch_buttons(self):
        available = bettersearch_bridge.is_available()
        for btn_name in (
            "deck_filter_btn",
            "notetype_filter_btn",
            "tag_all_filter_btn",
            "tag_updated_filter_btn",
        ):
            btn = getattr(self, btn_name, None)
            if btn is not None:
                btn.setVisible(available)

    def pick_deck_with_bettersearch(self):
        deck_names = [d.name for d in self.deck_infos]
        if not deck_names:
            self.status_label.setText("⚠ No decks available to filter.")
            return
        selected = bettersearch_bridge.open_filter_dialog(
            self,
            deck_names,
            "Select Target Deck",
            context="csv_import_plus_deck",
            multi_selection=False,
        )
        if not selected:
            return
        idx = self.deck_combo.findText(selected[0])
        if idx >= 0:
            self.deck_combo.setCurrentIndex(idx)

    def pick_notetype_with_bettersearch(self):
        model_names = [m.name for m in self.model_infos]
        if not model_names:
            self.status_label.setText("⚠ No note types available to filter.")
            return
        selected = bettersearch_bridge.open_filter_dialog(
            self,
            model_names,
            "Select Note Type",
            context="csv_import_plus_notetype",
            multi_selection=False,
        )
        if not selected:
            return
        idx = self.notetype_combo.findText(selected[0])
        if idx >= 0:
            self.notetype_combo.setCurrentIndex(idx)

    def _pick_tags_with_bettersearch(self, target_edit: QLineEdit, window_title: str):
        try:
            all_tags = sorted(mw.col.tags.all())
        except Exception:
            all_tags = []
        if not all_tags:
            self.status_label.setText("⚠ No tags found in collection.")
            return
        selected = bettersearch_bridge.open_filter_dialog(
            self,
            all_tags,
            window_title,
            context="csv_import_plus_tags",
            multi_selection=True,
        )
        if not selected:
            return
        merged = bettersearch_bridge.merge_tags_text(target_edit.text(), selected)
        target_edit.setText(merged)

    def pick_tags_all_with_bettersearch(self):
        self._pick_tags_with_bettersearch(self.tag_all_edit, "Select Tags for All Notes")

    def pick_tags_updated_with_bettersearch(self):
        self._pick_tags_with_bettersearch(self.tag_updated_edit, "Select Tags for Updated Notes")

    # -------------------- Source content --------------------
    def select_active_deck(self):
        # Determine current active deck (if any) and select it in the deck combo.
        # Check if we are in deck overview state and select that deck.
        if getattr(mw, "state", None) == "overview":
            try:
                current_deck = mw.col.decks.current()
                if current_deck:
                    deck_name = current_deck.get("name")
                    if deck_name:
                        idx = self.deck_combo.findText(deck_name)
                        if idx >= 0:
                            self.deck_combo.setCurrentIndex(idx)
            except Exception:
                pass

    def load_file_from_path(self, path: str):
        # Explicit open (Browse… button / explicit file open): the normal
        # single-file text-editor UI, where the user can also paste text.
        # Drag-and-drop goes through load_files() instead (bulk table).
        self.file_path = path
        self.file_paths = []
        self.bulk_file_details = []
        self.file_edit.setText(path)
        try:
            mw.pm.profile[PROFILE_KEY_LAST_DIR] = os.path.dirname(path)
        except Exception:
            pass

        # Ensure UI shows single-file/editor view
        self.import_tab_widget.content_stack.setCurrentIndex(0)
        self.import_tab_widget.paste_clipboard_btn.setEnabled(True)
        self.import_tab_widget.quick_clipboard_btn.setEnabled(self.clipboard_can_quick_import())
        self.import_tab_widget.content_header_label.setText("CSV content:")
        self.import_tab_widget.remove_btn.setVisible(False)
        self.import_tab_widget.paste_clipboard_btn.setVisible(True)
        self.import_tab_widget.quick_clipboard_btn.setVisible(True)
        self.import_tab_widget.quick_btn.setText("Quick Import")
        self.import_tab_widget.anki_btn.setVisible(True)

        # Clear any pasted CSV text to use the file instead
        self.csv_text.blockSignals(True)
        self.csv_text.clear()
        self.csv_text.blockSignals(False)

        # Prefill subdeck name from filename
        base = os.path.splitext(os.path.basename(path))[0]
        self.subdeck_edit.setText(base)

        self.select_active_deck()
        self.on_content_changed()

    def load_files(self, paths):
        # Bulk-table loading: used for every drag-and-drop (even one file)
        # and for explicitly opening multiple files.
        if not paths:
            return

        # De-duplicate while preserving order.
        unique_paths = []
        for p in paths:
            if p not in unique_paths:
                unique_paths.append(p)
        if not unique_paths:
            return

        # One or more files: always show the bulk table (index 1), so a
        # single drag-and-dropped CSV gets the same table UI as many.
        self.file_path = ""
        self.file_paths = list(unique_paths)
        if len(unique_paths) == 1:
            self.file_edit.setText(unique_paths[0])
        else:
            self.file_edit.setText(f"{len(unique_paths)} files selected")
        try:
            mw.pm.profile[PROFILE_KEY_LAST_DIR] = os.path.dirname(unique_paths[0])
        except Exception:
            pass

        self.import_tab_widget.content_stack.setCurrentIndex(1)
        self.import_tab_widget.paste_clipboard_btn.setEnabled(False)
        self.import_tab_widget.quick_clipboard_btn.setEnabled(False)
        self.import_tab_widget.content_header_label.setText("Files to import:")
        self.import_tab_widget.remove_btn.setVisible(True)
        self.import_tab_widget.paste_clipboard_btn.setVisible(False)
        self.import_tab_widget.quick_clipboard_btn.setVisible(False)
        self.import_tab_widget.quick_btn.setText(
            "Quick Import All" if len(unique_paths) > 1 else "Quick Import"
        )
        self.import_tab_widget.anki_btn.setVisible(False)

        # Clear pasted text in editor
        self.csv_text.blockSignals(True)
        self.csv_text.clear()
        self.csv_text.blockSignals(False)

        if len(unique_paths) == 1:
            # Prefill subdeck name from filename (as the old single-file UI did)
            base = os.path.splitext(os.path.basename(unique_paths[0]))[0]
            self.subdeck_edit.setText(base)

        self.select_active_deck()
        # Populate bulk table (applies any remembered sort order and syncs single-file UI)
        self.populate_bulk_table()
        self.update_quick_clipboard_button_state()

    @staticmethod
    def _read_file_content(path: str) -> str:
        if not path:
            return ""
        # Try utf-8-sig first so UTF-8 files with a BOM don't leave a literal
        # \ufeff prefix that breaks #separator:/#notetype:/#html: directives.
        for enc in ("utf-8-sig", "utf-8"):
            try:
                with open(path, "r", encoding=enc, newline="") as f:
                    return f.read()
            except Exception:
                continue
        try:
            with open(path, "r", errors="ignore") as f:
                return f.read().lstrip("\ufeff")
        except Exception:
            return ""

    def _build_bulk_file_detail(self, path: str) -> dict:
        content = self._read_file_content(path)
        # Same shared detector as paste mode: strips #directives,
        # honors #separator/#notetype/#html/#tags, counts data rows only.
        detected = detector.detect_content(
            content,
            model_infos=self.model_infos,
            header_check=self.header_check,
            auto_delimiter=not self.disable_delimiter_auto_detect_check.isChecked(),
            auto_notetype=not self.disable_notetype_auto_detect_check.isChecked(),
        )
        directive_delim_idx = detector.delimiter_combo_index(
            detected.get("directive_delimiter")
        )
        selected_delim_idx = (
            directive_delim_idx if directive_delim_idx is not None else 0
        )
        created_ts = file_created_timestamp(path)
        return {
            "path": path,
            "content": content,
            "delimiter": detected["delimiter"],
            "model_idx": detected["model_idx"],
            "rows_count": detected["rows_count"],
            "selected_delim_idx": selected_delim_idx,
            "created_ts": created_ts,
            "created": created_ts,
            "date_created": created_ts,
            "status": "Ready",
            "allow_html": detected.get("allow_html"),
            "tags": detected.get("tags", ""),
        }

    def _sync_single_bulk_file_to_main_ui(self):
        """Keep the main dropdowns/mapping in sync for a single dropped file."""
        if len(self.bulk_file_details) != 1:
            return
        only = self.bulk_file_details[0]
        if only.get("model_idx") is not None:
            self.notetype_combo.blockSignals(True)
            self.notetype_combo.setCurrentIndex(only["model_idx"])
            self.notetype_combo.blockSignals(False)
        if only.get("allow_html") is not None:
            self.allow_html_check.blockSignals(True)
            self.allow_html_check.setChecked(bool(only["allow_html"]))
            self.allow_html_check.blockSignals(False)
        selected_idx = only.get("selected_delim_idx", 0)
        self.delimiter_combo.blockSignals(True)
        try:
            delim = only.get("delimiter")
            if delim and not self.disable_delimiter_auto_detect_check.isChecked():
                self.delimiter_combo.setItemText(
                    0, f"Auto-detect ({detector.get_delimiter_name(delim)})"
                )
            else:
                self.delimiter_combo.setItemText(0, "Auto-detect")
        except Exception:
            pass
        self.delimiter_combo.setCurrentIndex(selected_idx)
        self.delimiter_combo.blockSignals(False)
        self._delimiter_set_by_directive = bool(selected_idx)
        self.update_field_mapping_ui()

    def _update_bulk_file_header_ui(self):
        count = len(self.file_paths)
        if count == 1:
            self.file_edit.setText(self.file_paths[0])
            self.import_tab_widget.quick_btn.setText("Quick Import")
            base = os.path.splitext(os.path.basename(self.file_paths[0]))[0]
            self.subdeck_edit.setText(base)
        elif count > 1:
            self.file_edit.setText(f"{count} files selected")
            self.import_tab_widget.quick_btn.setText("Quick Import All")

    def populate_bulk_table(self):
        self.bulk_file_details = [
            self._build_bulk_file_detail(path) for path in self.file_paths
        ]

        # Apply the remembered/current sort before building rows so the
        # table (and a subsequent bulk import) follows it for the next load.
        self._apply_bulk_sort()
        self._sync_single_bulk_file_to_main_ui()
        self.refresh_bulk_table_from_details()

    def refresh_bulk_table_from_details(self):
        self.import_tab_widget.bulk_table.setRowCount(0)
        self.import_tab_widget.bulk_table.setRowCount(len(self.bulk_file_details))
        
        for row_idx, details in enumerate(self.bulk_file_details):
            path = details["path"]
            filename = os.path.basename(path)
            content = details["content"]
            delimiter = details["delimiter"]
            model_idx = details["model_idx"]
            rows_count = details["rows_count"]
            
            self.setup_bulk_table_row(row_idx, filename, path, content, delimiter, model_idx, rows_count)

    def setup_bulk_table_row(self, row_idx, filename, path, content, delimiter, model_idx, rows_count):
        table = self.import_tab_widget.bulk_table
        details = {}
        if 0 <= row_idx < len(getattr(self, "bulk_file_details", [])):
            details = self.bulk_file_details[row_idx]

        # 1. File Name
        item_name = QTableWidgetItem(filename)
        item_name.setToolTip(path)
        item_name.setFlags(item_name.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(row_idx, COL_NAME, item_name)

        # 1b. Date Created (file timestamp; also kept as sortable UserRole data)
        created_ts = details.get("created_ts", details.get("date_created"))
        if created_ts is None:
            created_ts = file_created_timestamp(path)
        try:
            created_ts = float(created_ts)
        except Exception:
            created_ts = 0.0
        item_date = QTableWidgetItem(format_created_timestamp(created_ts))
        item_date.setToolTip(format_created_timestamp(created_ts) or path)
        item_date.setData(Qt.ItemDataRole.UserRole, created_ts)
        item_date.setFlags(item_date.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(row_idx, COL_DATE_CREATED, item_date)

        # 2. Delimiter Combo
        delim_combo = QComboBox()
        delim_combo.addItems([
            "Auto-detect",
            "Comma (,)",
            "Tab",
            "Semicolon (;)",
            "Pipe (|)"
        ])
        selected_delim_idx = self.bulk_file_details[row_idx].get("selected_delim_idx", 0)
        delim_combo.setCurrentIndex(selected_delim_idx)
        delim_combo.currentIndexChanged.connect(lambda idx, r=row_idx: self.on_row_delimiter_changed(r, idx))
        table.setCellWidget(row_idx, COL_DELIMITER, delim_combo)
        
        # 3. Note Type Combo
        model_combo = QComboBox()
        model_combo.addItem("None", None)
        for m in self.model_infos:
            model_combo.addItem(m.name, m.id)
            
        if model_idx is not None:
            # Add 1 because index 0 is "None"
            model_combo.setCurrentIndex(model_idx + 1)
        else:
            model_combo.setCurrentIndex(0)
            
        model_combo.currentIndexChanged.connect(lambda idx, r=row_idx: self.on_row_model_changed(r, idx))
        table.setCellWidget(row_idx, COL_NOTETYPE, model_combo)

        # 4. Rows Count
        item_rows = QTableWidgetItem(str(rows_count))
        item_rows.setData(Qt.ItemDataRole.UserRole, rows_count)
        item_rows.setFlags(item_rows.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(row_idx, COL_ROWS, item_rows)

        # 5. Status
        item_status = QTableWidgetItem(str(details.get("status") or "Ready"))
        item_status.setFlags(item_status.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(row_idx, COL_STATUS, item_status)
        
        # 6. Actions Widget (Remove button)
        actions_widget = QWidget()
        actions_layout = QHBoxLayout(actions_widget)
        actions_layout.setContentsMargins(2, 2, 2, 2)
        actions_layout.setSpacing(4)
        
        # Plain text label (not a symbol glyph like "✖", which renders as a
        # blank box on fonts that lack that glyph).
        remove_btn = QPushButton("Remove")
        remove_btn.setToolTip("Remove file")
        remove_btn.setMinimumWidth(64)
        remove_btn.setStyleSheet("color: red; font-weight: bold;")
        remove_btn.clicked.connect(lambda _, r=row_idx: self.remove_bulk_file(r))
        
        actions_layout.addWidget(remove_btn)
        actions_layout.addStretch()

        table.setCellWidget(row_idx, COL_ACTIONS, actions_widget)

    def on_row_delimiter_changed(self, row_idx, combo_idx):
        if 0 <= row_idx < len(self.bulk_file_details):
            details = self.bulk_file_details[row_idx]
            details["selected_delim_idx"] = combo_idx

            # Recalculate delimiter and rows_count (directives stripped,
            # via the same shared detector as paste mode).
            detected = detector.detect_content(details["content"])
            if combo_idx == 0:  # Auto-detect
                delimiter = (
                    detected.get("directive_delimiter")
                    or detected.get("detected_delimiter")
                    or ","
                )
            else:
                delim_map = {1: ",", 2: "\t", 3: ";", 4: "|"}
                delimiter = delim_map.get(combo_idx, ",")
            details["delimiter"] = delimiter
            rows_count = detector.count_non_empty_rows(
                detected.get("content", ""), delimiter
            )
            details["rows_count"] = rows_count

            # Update rows count item in table
            item_rows = self.import_tab_widget.bulk_table.item(row_idx, COL_ROWS)
            if item_rows:
                item_rows.setText(str(rows_count))
                item_rows.setData(Qt.ItemDataRole.UserRole, rows_count)

            if len(self.bulk_file_details) == 1 and row_idx == 0:
                self.delimiter_combo.blockSignals(True)
                self.delimiter_combo.setCurrentIndex(combo_idx)
                self.delimiter_combo.blockSignals(False)
                self._delimiter_set_by_directive = False
                self.update_field_mapping_ui()

    def on_row_model_changed(self, row_idx, combo_idx):
        if 0 <= row_idx < len(self.bulk_file_details):
            details = self.bulk_file_details[row_idx]
            if combo_idx == 0:
                details["model_idx"] = None
            else:
                details["model_idx"] = combo_idx - 1
            if len(self.bulk_file_details) == 1 and row_idx == 0 and details["model_idx"] is not None:
                self.notetype_combo.blockSignals(True)
                self.notetype_combo.setCurrentIndex(details["model_idx"])
                self.notetype_combo.blockSignals(False)
                self.update_field_mapping_ui()

    def on_notetype_changed(self, index):
        if len(self.bulk_file_details) == 1 and 0 <= index < len(self.model_infos):
            self.bulk_file_details[0]["model_idx"] = index
            row_combo = self.import_tab_widget.bulk_table.cellWidget(0, COL_NOTETYPE)
            if row_combo is not None:
                row_combo.blockSignals(True)
                row_combo.setCurrentIndex(index + 1)
                row_combo.blockSignals(False)
        self.update_field_mapping_ui()

    def on_delimiter_changed(self, index):
        self._delimiter_set_by_directive = False
        if self.file_paths:
            if len(self.bulk_file_details) == 1:
                row_combo = self.import_tab_widget.bulk_table.cellWidget(0, COL_DELIMITER)
                if row_combo is not None:
                    row_combo.blockSignals(True)
                    row_combo.setCurrentIndex(index)
                    row_combo.blockSignals(False)
                self.on_row_delimiter_changed(0, index)
            else:
                self.update_field_mapping_ui()
            return
        self.on_content_changed()

    def move_bulk_file_to(self, src_row, dest_row):
        if src_row == dest_row:
            return
        if 0 <= src_row < len(self.file_paths) and 0 <= dest_row < len(self.file_paths):
            path = self.file_paths.pop(src_row)
            self.file_paths.insert(dest_row, path)
            
            details = self.bulk_file_details.pop(src_row)
            self.bulk_file_details.insert(dest_row, details)

            # A manual row drag defines its own order, so any column sort
            # no longer applies (refreshing must not re-sort it away).
            self._clear_bulk_sort()
            self.refresh_bulk_table_from_details()

    def remove_bulk_file(self, row_idx):
        if 0 <= row_idx < len(self.file_paths):
            self.file_paths.pop(row_idx)
            self.bulk_file_details.pop(row_idx)
            if not self.file_paths:
                self.load_text_content("")
            else:
                self._update_bulk_file_header_ui()
                self._sync_single_bulk_file_to_main_ui()
                self.refresh_bulk_table_from_details()

    def load_text_content(self, text: str):
        # Clear selected file
        self.file_path = ""
        self.file_paths = []
        self.file_edit.clear()
        self.import_tab_widget.content_stack.setCurrentIndex(0)
        self.import_tab_widget.paste_clipboard_btn.setEnabled(True)
        self.import_tab_widget.quick_clipboard_btn.setEnabled(self.clipboard_can_quick_import())
        self.import_tab_widget.content_header_label.setText("CSV content:")
        self.import_tab_widget.remove_btn.setVisible(False)
        self.import_tab_widget.paste_clipboard_btn.setVisible(True)
        self.import_tab_widget.quick_clipboard_btn.setVisible(True)
        self.import_tab_widget.quick_btn.setText("Quick Import")
        self.import_tab_widget.anki_btn.setVisible(True)

        self.csv_text.blockSignals(True)
        self.csv_text.setPlainText(text)
        self.csv_text.blockSignals(False)
        self.select_active_deck()
        self.on_content_changed()

    def pick_file(self):
        start_dir = mw.pm.profile.get(PROFILE_KEY_LAST_DIR, "")
        paths, _ = QFileDialog.getOpenFileNames(
            mw, "Select CSV Files to Import", start_dir, "Text/CSV Files (*.csv *.txt *.tsv);;All Files (*)"
        )
        if not paths:
            return
            
        try:
            mw.pm.profile[PROFILE_KEY_LAST_DIR] = os.path.dirname(paths[0])
        except Exception:
            pass

        # Explicit open: one file -> normal text-editor UI (paste/import as
        # before); multiple files -> bulk table. Drag-and-drop always uses
        # the bulk table, even for a single file (see load_files).
        if len(paths) == 1:
            self.load_file_from_path(paths[0])
        else:
            self.load_files(paths)

    def read_file_text(self) -> str:
        return self._read_file_content(self.file_path)

    def get_active_raw(self) -> str:
        # Prefer Paste if it has content; otherwise use selected file (if any)
        paste = self.csv_text.toPlainText().strip()
        if paste:
            return paste
        if self.file_path:
            return self.read_file_text().strip()
        if getattr(self, "file_paths", None):
            # Files (including a single dragged-dropped file) live in the bulk
            # table now; preview/mapping helpers use the first listed file.
            details = getattr(self, "bulk_file_details", [])
            if details:
                return str(details[0].get("content", "")).strip()
        return ""

    def schedule_content_changed(self):
        # Debounce text edits to avoid expensive re-parsing on every keystroke.
        self._analysis_timer.start(180)

    def paste_clipboard(self):
        clipboard = QApplication.clipboard()
        if clipboard is None:
            self.status_label.setText("⚠ Clipboard is unavailable.")
            return

        text = clipboard.text()
        if not text.strip():
            self.status_label.setText("⚠ Clipboard is empty.")
            return

        self.csv_text.setPlainText(text)
        self.csv_text.setFocus()
        self.on_content_changed()

    def raw_content_is_valid_csv(self, raw: str) -> bool:
        csv_content = detector.strip_directive_lines(raw).strip()
        if not csv_content:
            return False

        # Single-field cloze text ({{c1::...}}) or explicit #notetype:/#separator:
        # directives with non-empty data are valid even without column separators.
        if detector.detect_cloze_in_text(csv_content):
            return True
        directives = detector.extract_directives(raw)
        if directives.get("notetype") or directives.get("separator"):
            return True

        try:
            delimiter = importer.get_delimiter(
                self.delimiter_combo, csv_content, raw_content=raw
            )
            reader = csv.reader(io.StringIO(csv_content), delimiter=delimiter)
            rows = [row for row in reader if any(cell.strip() for cell in row)]
        except Exception:
            return False

        if not rows:
            return False

        # Treat clipboard quick import as CSV-only unless the Advanced override is enabled.
        return any(len(row) > 1 for row in rows)

    def raw_content_allows_quick_clipboard_import(self, raw: str) -> bool:
        if not raw.strip():
            return False
        if self.allow_any_clipboard_quick_import:
            return True
        return self.raw_content_is_valid_csv(raw)

    def clipboard_can_quick_import(self) -> bool:
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return False
        return self.raw_content_allows_quick_clipboard_import(clipboard.text())

    def update_quick_clipboard_button_state(self):
        can_import = self.clipboard_can_quick_import()
        self.quick_clipboard_btn.setEnabled(can_import)
        if can_import:
            if self.allow_any_clipboard_quick_import:
                self.quick_clipboard_btn.setToolTip(
                    "Import any non-empty clipboard text directly using current settings."
                )
            else:
                self.quick_clipboard_btn.setToolTip(
                    "Import clipboard content directly using current settings."
                )
        else:
            if self.allow_any_clipboard_quick_import:
                self.quick_clipboard_btn.setToolTip("Clipboard is empty.")
            else:
                self.quick_clipboard_btn.setToolTip(
                    "Clipboard does not contain valid CSV content. Enable the Advanced option to allow any text."
                )

    def quick_import_clipboard(self):
        clipboard = QApplication.clipboard()
        if clipboard is None:
            self.status_label.setText("⚠ Clipboard is unavailable.")
            return

        raw = clipboard.text()
        if not raw.strip():
            self.status_label.setText("⚠ Clipboard is empty.")
            return
        if not self.raw_content_allows_quick_clipboard_import(raw):
            self.status_label.setText(
                "⚠ Clipboard does not contain valid CSV content."
            )
            self.update_quick_clipboard_button_state()
            return

        # Auto-detect delimiter and note type for clipboard content (respecting
        # override settings), via the same shared detector as paste/drops.
        disable_delim_detect = self.disable_delimiter_auto_detect_check.isChecked()
        disable_nt_detect = self.disable_notetype_auto_detect_check.isChecked()
        raw_stripped = detector.strip_directive_lines(raw)
        detected = detector.detect_content(
            raw,
            model_infos=self.model_infos,
            header_check=self.header_check,
            auto_delimiter=not disable_delim_detect,
            auto_notetype=not disable_nt_detect,
        )
        detected_delim = detected["delimiter"]

        if not disable_delim_detect:
            if detected.get("allow_html") is not None:
                self.allow_html_check.blockSignals(True)
                self.allow_html_check.setChecked(bool(detected["allow_html"]))
                self.allow_html_check.blockSignals(False)
            directive_delim = detected.get("directive_delimiter")
            delim_idx = detector.delimiter_combo_index(directive_delim)
            if delim_idx is not None:
                self.delimiter_combo.blockSignals(True)
                self.delimiter_combo.setCurrentIndex(delim_idx)
                self.delimiter_combo.blockSignals(False)
                self._delimiter_set_by_directive = True
            elif self._delimiter_set_by_directive:
                self.delimiter_combo.blockSignals(True)
                self.delimiter_combo.setCurrentIndex(0)
                self.delimiter_combo.blockSignals(False)
                self._delimiter_set_by_directive = False

        if detected.get("model_idx") is not None:
            self.notetype_combo.blockSignals(True)
            self.notetype_combo.setCurrentIndex(detected["model_idx"])
            self.notetype_combo.blockSignals(False)

        if self.confirm_clipboard_quick_import:
            summary = self._build_clipboard_import_summary(raw)
            if not self._confirm_clipboard_quick_import(summary, raw):
                return

        self._run_import(raw, clear_pasted_input=False, use_mapping=False)
        self.update_quick_clipboard_button_state()

    def _build_clipboard_import_summary(self, raw: str) -> str:
        csv_content = detector.strip_directive_lines(raw)
        delimiter = importer.get_delimiter(
            self.delimiter_combo, csv_content, raw_content=raw
        )
        delimiter_name = detector.get_delimiter_name(delimiter)
        row_count = detector.count_non_empty_rows(csv_content, delimiter)

        rows_to_import = row_count
        if self.header_check.isChecked() and row_count > 0:
            rows_to_import -= 1

        note_type_name = self.notetype_combo.currentText()
        directives = detector.extract_directives(raw)
        directive_notetype = directives.get("notetype")
        if directive_notetype:
            idx = detector.find_model_index_by_name(self.model_infos, directive_notetype)
            if idx is not None:
                note_type_name = f"{self.model_infos[idx].name} (via #notetype)"
            else:
                note_type_name = (
                    f"{note_type_name} (#notetype '{directive_notetype}' not found)"
                )

        return "\n".join(
            [
                f"Deck: {self.deck_combo.currentText()}",
                f"Note type: {note_type_name}",
                f"Delimiter: {delimiter_name}",
                f"Rows detected: {row_count}",
                f"Rows to import: {max(0, rows_to_import)}",
            ]
        )

    def _confirm_clipboard_quick_import(self, summary: str, raw: str) -> bool:
        dialog = QDialog(self)
        dialog.setWindowTitle("Quick Import Clipboard")
        dialog.setModal(True)
        dialog.resize(620, 420)

        layout = QVBoxLayout(dialog)

        title_label = QLabel("Import clipboard content directly?", dialog)
        title_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(title_label)

        summary_label = QLabel(summary, dialog)
        summary_label.setTextFormat(Qt.TextFormat.PlainText)
        summary_label.setWordWrap(True)
        layout.addWidget(summary_label)

        preview_label = QLabel("Preview:", dialog)
        preview_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(preview_label)

        full_content = detector.strip_directive_lines(raw).strip()
        preview_edit = QPlainTextEdit(dialog)
        preview_edit.setReadOnly(True)
        preview_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        preview_edit.setPlainText(
            full_content or "(No importable content after directives)"
        )
        preview_edit.setFixedHeight(180)
        layout.addWidget(preview_edit)

        dont_ask = QCheckBox("Don't ask again for clipboard quick import", dialog)
        layout.addWidget(dont_ask)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.Cancel,
            dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        yes_button = buttons.button(QDialogButtonBox.StandardButton.Yes)
        if yes_button is not None:
            yes_button.setDefault(True)
        layout.addWidget(buttons)

        confirmed = dialog.exec() == QDialog.DialogCode.Accepted
        if confirmed and dont_ask.isChecked():
            self.confirm_clipboard_quick_import = False
            self.clipboard_confirm_toggle.blockSignals(True)
            self.clipboard_confirm_toggle.setChecked(False)
            self.clipboard_confirm_toggle.blockSignals(False)
            self.save_config()

        return confirmed

    def _run_import(self, raw: str, clear_pasted_input: bool, use_mapping: bool = True):
        self.save_config()
        field_mapping = {}
        if use_mapping and hasattr(self, "mapping_dropdowns"):
            for name, combo in self.mapping_dropdowns.items():
                val = combo.itemData(combo.currentIndex())
                field_mapping[name] = val
        result = importer.do_import(
            raw,
            self.deck_combo,
            self.deck_infos,
            self.notetype_combo,
            self.model_infos,
            self.header_check,
            self.delimiter_combo,
            allow_html=self.allow_html_check.isChecked(),
            existing_notes_index=self.existing_notes_combo.currentIndex(),
            match_scope_index=self.match_scope_combo.currentIndex(),
            tag_all=self.tag_all_edit.text(),
            tag_updated=self.tag_updated_edit.text(),
            field_mapping=field_mapping,
        )
        if result:
            self.history_tab_widget.refresh_history()
            if clear_pasted_input:
                # Clear only pasted input after successful import from editor/file.
                self.csv_text.blockSignals(True)
                self.csv_text.clear()
                self.csv_text.blockSignals(False)

            if result["updated"] > 0:
                summary_line = (
                    f"✓ Import complete: Added {result['added']}, updated {result['updated']} "
                    f"note(s) in deck '{result['deck_name']}'"
                )
            else:
                summary_line = (
                    f"✓ Import complete: Added {result['added']} note(s) to deck '{result['deck_name']}'"
                )
            parts = [summary_line]
            if result["skipped_empty"]:
                parts.append(f"Skipped empty rows: {result['skipped_empty']}")
            if result["used_auto_delimiter"]:
                parts.append(f"Used delimiter: {result['delimiter_name']}")
            self.status_label.setText("\n".join(parts))

        if self.deck_lock_check.isChecked() and self.locked_deck_name:
            self.deck_combo.setCurrentText(self.locked_deck_name)

    # -------------------- Status updates --------------------
    def on_content_changed(self):
        if self._analysis_timer.isActive():
            self._analysis_timer.stop()
        self.update_quick_clipboard_button_state()
        if self.file_paths:
            self.update_field_mapping_ui()
            return
        raw = self.get_active_raw()
        if not raw:
            try:
                self.delimiter_combo.setItemText(0, "Auto-detect")
                if self._delimiter_set_by_directive and not self.disable_delimiter_auto_detect_check.isChecked():
                    self.delimiter_combo.blockSignals(True)
                    self.delimiter_combo.setCurrentIndex(0)
                    self.delimiter_combo.blockSignals(False)
                    self._delimiter_set_by_directive = False
            except Exception:
                pass
            self.status_label.setText("")
            return

        # Determine if auto-detect options are disabled
        disable_delim_detect = self.disable_delimiter_auto_detect_check.isChecked()
        disable_nt_detect = self.disable_notetype_auto_detect_check.isChecked()

        if disable_delim_detect:
            if self.delimiter_combo.currentIndex() == 0:
                self.delimiter_combo.blockSignals(True)
                self.delimiter_combo.setCurrentIndex(1)  # Comma (,)
                self.delimiter_combo.blockSignals(False)

        # Same shared detector as drag-and-drop/bulk mode.
        try:
            detected = detector.detect_content(
                raw,
                model_infos=self.model_infos,
                header_check=self.header_check,
                auto_delimiter=not disable_delim_detect,
                auto_notetype=not disable_nt_detect,
            )
        except Exception as e:
            self.status_label.setText(f"⚠ Detection failed: {str(e)}")
            return
        content = detected["content"]
        directives = detected["directives"]

        # #html: header drives Allow HTML (unless auto-detection disabled).
        if detected.get("allow_html") is not None and not disable_delim_detect:
            self.allow_html_check.blockSignals(True)
            self.allow_html_check.setChecked(bool(detected["allow_html"]))
            self.allow_html_check.blockSignals(False)

        # #separator: header forces the delimiter (unless auto-detection
        # is disabled); the Auto-detect label still previews both.
        if not disable_delim_detect:
            try:
                preview_delim = (
                    detected.get("directive_delimiter")
                    or detected.get("detected_delimiter")
                )
                if preview_delim:
                    preview_name = detector.get_delimiter_name(preview_delim)
                    self.delimiter_combo.setItemText(0, f"Auto-detect ({preview_name})")
                else:
                    self.delimiter_combo.setItemText(0, "Auto-detect")
            except Exception:
                pass
            directive_idx = detector.delimiter_combo_index(
                detected.get("directive_delimiter")
            )
            if directive_idx is not None:
                self.delimiter_combo.blockSignals(True)
                self.delimiter_combo.setCurrentIndex(directive_idx)
                self.delimiter_combo.blockSignals(False)
                self._delimiter_set_by_directive = True
            elif self._delimiter_set_by_directive:
                self.delimiter_combo.blockSignals(True)
                self.delimiter_combo.setCurrentIndex(0)
                self.delimiter_combo.blockSignals(False)
                self._delimiter_set_by_directive = False
        else:
            try:
                self.delimiter_combo.setItemText(0, "Auto-detect")
            except Exception:
                pass

        # Determine delimiter & rows used for preview/status and import settings.
        if disable_delim_detect:
            delimiter = importer.get_delimiter(
                self.delimiter_combo, content, raw_content=raw
            )
            rows = detector.count_non_empty_rows(content, delimiter)
        elif self.delimiter_combo.currentIndex() == 0:
            delimiter = (
                detected.get("directive_delimiter")
                or detected.get("detected_delimiter")
                or ","
            )
            rows = detected["rows_count"]
        else:
            delimiter = importer.get_delimiter(
                self.delimiter_combo, content, raw_content=raw
            )
            rows = detector.count_non_empty_rows(content, delimiter)

        delim_name = detector.get_delimiter_name(delimiter)

        # Apply the detected/forced note type (directive wins over auto-pick).
        forced_model_info = None
        detected_model = None
        if detected.get("model_idx") is not None:
            self.notetype_combo.blockSignals(True)
            self.notetype_combo.setCurrentIndex(detected["model_idx"])
            self.notetype_combo.blockSignals(False)
            if detected.get("model_source") == "directive":
                forced_model_info = (
                    detected.get("model_name") or self.notetype_combo.currentText(),
                    detected.get("field_count"),
                )
            else:
                detected_model = (
                    detected.get("model_name"),
                    detected.get("field_count"),
                )

        parts = []
        parts.append(f"✓ Detected: {delim_name} delimiter")
        parts.append(f"{rows} row(s)")
        if forced_model_info:
            model_name, field_count = forced_model_info
            parts.append(
                f"Note type: {model_name} ({field_count} field(s), via directive)"
            )
        elif detected_model:
            model_name, field_count = detected_model
            parts.append(f"Note type: {model_name} ({field_count} field(s))")

        self.status_label.setText(" • ".join(parts))
        self.update_field_mapping_ui()

    def open_with_default_importer(self):
        raw = self.get_active_raw()
        importer.open_with_default_importer(raw, self.deck_combo, self.deck_infos)

    def do_import(self):
        if self.file_paths:
            self.run_bulk_import()
        else:
            raw = self.get_active_raw()
            if not raw:
                return
            self._run_import(raw, clear_pasted_input=True)

    def remove_selected_files(self):
        selected_ranges = self.import_tab_widget.bulk_table.selectedRanges()
        if not selected_ranges:
            return
        
        indices_to_remove = set()
        for r in selected_ranges:
            for i in range(r.topRow(), r.bottomRow() + 1):
                indices_to_remove.add(i)
                
        for i in sorted(indices_to_remove, reverse=True):
            if 0 <= i < len(self.file_paths):
                self.file_paths.pop(i)
                if i < len(self.bulk_file_details):
                    self.bulk_file_details.pop(i)
                
        if not self.file_paths:
            # Revert to single file/editor mode
            self.load_text_content("")
        else:
            self._update_bulk_file_header_ui()
            self._sync_single_bulk_file_to_main_ui()
            self.refresh_bulk_table_from_details()

    def add_file_paths(self, paths):
        new_paths = [p for p in paths if p not in self.file_paths]
        if not new_paths:
            return
        if not self.bulk_file_details:
            self.load_files(list(self.file_paths) + new_paths)
            return
        for p in new_paths:
            self.file_paths.append(p)
            self.bulk_file_details.append(self._build_bulk_file_detail(p))
        self._apply_bulk_sort()
        self._update_bulk_file_header_ui()
        self._sync_single_bulk_file_to_main_ui()
        self.refresh_bulk_table_from_details()

    def run_bulk_import(self):
        if not self.file_paths:
            return

        deck_idx = self.deck_combo.currentIndex()
        if deck_idx < 0:
            deck_idx = self.deck_combo.findText(self.deck_combo.currentText())
        
        existing_notes_index = self.existing_notes_combo.currentIndex()
        match_scope_index = self.match_scope_combo.currentIndex()
        allow_html = self.allow_html_check.isChecked()
        global_allow_html = allow_html
        header_checked = self.header_check.isChecked()
        tag_all = self.tag_all_edit.text()
        tag_updated = self.tag_updated_edit.text()
        
        self.save_config()

        # Collect mapping
        field_mapping = {}
        if hasattr(self, "mapping_dropdowns"):
            for name, combo in self.mapping_dropdowns.items():
                val = combo.itemData(combo.currentIndex())
                field_mapping[name] = val

        # Disable main UI buttons during import
        self.import_tab_widget.quick_btn.setEnabled(False)
        self.import_tab_widget.remove_btn.setEnabled(False)
        self.import_tab_widget.cancel_btn.setEnabled(False)
        self.import_tab_widget.browse_btn.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, len(self.file_paths))
        self.progress_bar.setValue(0)

        total_added = 0
        total_updated = 0
        total_skipped = 0
        success_count = 0

        try:
            for idx, details in enumerate(self.bulk_file_details):
                content = details["content"]
                model_idx = details["model_idx"]

                if model_idx is None or not (0 <= model_idx < len(self.model_infos)):
                    details["status"] = "Failed: No note type selected/picked"
                    self.import_tab_widget.bulk_table.setItem(idx, COL_STATUS, QTableWidgetItem(details["status"]))
                    self.progress_bar.setValue(idx + 1)
                    continue

                details["status"] = "Importing..."
                self.import_tab_widget.bulk_table.setItem(idx, COL_STATUS, QTableWidgetItem(details["status"]))
                QApplication.processEvents()

                # Per-file #html:/#tags: headers override the global settings.
                allow_html = (
                    bool(details["allow_html"])
                    if details.get("allow_html") is not None
                    else global_allow_html
                )
                file_tag_all = tag_all
                if details.get("tags"):
                    file_tag_all = (tag_all + " " + details["tags"]).strip()
                selected_delim_idx = details.get("selected_delim_idx", 0)
                dummy_deck_combo = DummyWidget(_index=deck_idx, _text=self.deck_combo.currentText())
                dummy_notetype_combo = DummyWidget(_index=model_idx)
                dummy_delimiter_combo = DummyWidget(
                    _index=selected_delim_idx,
                    _text=detector.delimiter_combo_text(selected_delim_idx),
                )
                dummy_header_check = DummyWidget(_checked=header_checked)

                # Determine mapping for this specific file
                file_field_mapping = {}
                if model_idx == self.notetype_combo.currentIndex():
                    # Use current UI mapping
                    for name, val in field_mapping.items():
                        if val == "Nothing" or val is None:
                            file_field_mapping[name] = None
                        else:
                            file_field_mapping[name] = val
                else:
                    # Load saved mapping for this note type
                    model_info = self.model_infos[model_idx]
                    config = mw.addonManager.getConfig(self._get_config_name()) or {}
                    saved_mappings = config.get("field_mappings", {}).get(model_info.name, {})
                    for name, val in saved_mappings.items():
                        if val == "Nothing" or val is None:
                            file_field_mapping[name] = None
                        else:
                            file_field_mapping[name] = val

                try:
                    res = importer.do_import(
                        content,
                        dummy_deck_combo,
                        self.deck_infos,
                        dummy_notetype_combo,
                        self.model_infos,
                        dummy_header_check,
                        dummy_delimiter_combo,
                        allow_html=allow_html,
                        existing_notes_index=existing_notes_index,
                        match_scope_index=match_scope_index,
                        tag_all=file_tag_all,
                        tag_updated=tag_updated,
                        field_mapping=file_field_mapping,
                    )
                    if res:
                        total_added += res["added"]
                        total_updated += res["updated"]
                        total_skipped += res["skipped_empty"]
                        success_count += 1
                        status_text = f"✓ Added: {res['added']}, Updated: {res['updated']}"
                        details["status"] = status_text
                        self.import_tab_widget.bulk_table.setItem(idx, COL_STATUS, QTableWidgetItem(status_text))
                    else:
                        details["status"] = "⚠ Failed"
                        self.import_tab_widget.bulk_table.setItem(idx, COL_STATUS, QTableWidgetItem(details["status"]))
                except Exception as e:
                    details["status"] = f"⚠ Error: {str(e)}"
                    self.import_tab_widget.bulk_table.setItem(idx, COL_STATUS, QTableWidgetItem(details["status"]))

                self.progress_bar.setValue(idx + 1)
                QApplication.processEvents()
        finally:
            # Always re-enable main UI buttons even if an unexpected error occurs
            self.import_tab_widget.quick_btn.setEnabled(True)
            self.import_tab_widget.remove_btn.setEnabled(True)
            self.import_tab_widget.cancel_btn.setEnabled(True)
            self.import_tab_widget.browse_btn.setEnabled(True)
            self.progress_bar.setVisible(False)

        summary = f"Imported {success_count}/{len(self.file_paths)} files. Added {total_added} notes, updated {total_updated}."
        self.status_label.setText(summary)

        if self.deck_lock_check.isChecked() and self.locked_deck_name:
            self.deck_combo.setCurrentText(self.locked_deck_name)
        
        # Refresh history tab if it exists
        try:
            self.history_tab_widget.refresh_history()
        except Exception:
            pass

    def update_field_mapping_ui(self):
        # 1. Clear current field mapping layout
        while self.field_mapping_layout.count() > 0:
            item = self.field_mapping_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.mapping_dropdowns = {}

        # 2. Get current note type
        model_idx = self.notetype_combo.currentIndex()
        if model_idx < 0 or model_idx >= len(self.model_infos):
            return

        model_info = self.model_infos[model_idx]
        try:
            notetype = mw.col.models.get(model_info.id)
            if not notetype:
                return
        except Exception:
            return

        field_names = [f["name"] for f in notetype["flds"]]
        
        # 3. Get previews for columns in current raw content/file
        col_previews = self.get_column_previews()
        
        # Re-get saved mapping for this note type
        config = mw.addonManager.getConfig(self._get_config_name()) or {}
        saved_mappings = config.get("field_mappings", {}).get(model_info.name, {})

        self.mapping_dropdowns = {}

        # Add mapping row for each field
        # plus a special row for "Tags"
        all_mappable = field_names + ["Tags"]

        for idx, name in enumerate(all_mappable):
            combo = QComboBox()
            combo.addItem("(Nothing)", None)
            
            # Add columns
            for c_idx, preview in enumerate(col_previews):
                combo.addItem(preview, c_idx)
                
            # Determine default selection
            saved_col = saved_mappings.get(name)
            combo.blockSignals(True)
            if saved_col is not None:
                if saved_col == "Nothing" or saved_col is None:
                    combo.setCurrentIndex(0)
                else:
                    found = False
                    for i in range(combo.count()):
                        if combo.itemData(i) == saved_col:
                            combo.setCurrentIndex(i)
                            found = True
                            break
                    if not found:
                        combo.setCurrentIndex(0)
            else:
                # Sane defaults
                if name == "Tags":
                    combo.setCurrentIndex(0)
                else:
                    if idx < len(col_previews):
                        combo.setCurrentIndex(idx + 1)
                    else:
                        combo.setCurrentIndex(0)
            combo.blockSignals(False)
            
            combo.currentIndexChanged.connect(lambda _, n=name, c=combo: self.save_field_mapping(n, c))
            self.mapping_dropdowns[name] = combo
            
            label_text = name + ":"
            self.field_mapping_layout.addRow(label_text, combo)

    def get_column_previews(self) -> list[str]:
        raw = self.get_active_raw()
        if not raw:
            if self.file_paths:
                raw = self.bulk_file_details[0]["content"] if self.bulk_file_details else ""
        if not raw:
            return []
        
        content = detector.strip_directive_lines(raw)
        delimiter = ","
        try:
            if self.delimiter_combo.currentIndex() == 0:
                detected = detector.detect_content(raw)
                delimiter = (
                    detected.get("directive_delimiter")
                    or detected.get("detected_delimiter")
                    or ","
                )
            else:
                delimiter = importer.get_delimiter(
                    self.delimiter_combo, content, raw_content=raw
                )
        except Exception:
            delimiter = ","
            
        try:
            reader = csv.reader(io.StringIO(content), delimiter=delimiter)
            rows = [r for r in reader if any(c.strip() for c in r)]
            if not rows:
                return []
            first_row = rows[0]
            previews = []
            for idx, val in enumerate(first_row):
                val_trimmed = val.strip()
                if len(val_trimmed) > 15:
                    val_trimmed = val_trimmed[:12] + "..."
                previews.append(f"{idx + 1}: {val_trimmed}")
            return previews
        except Exception:
            return []

    def save_field_mapping(self, name, combo):
        model_idx = self.notetype_combo.currentIndex()
        if model_idx < 0 or model_idx >= len(self.model_infos):
            return
        model_name = self.model_infos[model_idx].name
        
        config = mw.addonManager.getConfig(self._get_config_name()) or {}
        if "field_mappings" not in config:
            config["field_mappings"] = {}
        if model_name not in config["field_mappings"]:
            config["field_mappings"][model_name] = {}
            
        val = combo.itemData(combo.currentIndex())
        config["field_mappings"][model_name][name] = val
        mw.addonManager.writeConfig(self._get_config_name(), config)


class DummyWidget:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
    
    def currentIndex(self):
        return getattr(self, "_index", 0)
    
    def currentText(self):
        return getattr(self, "_text", "")
    
    def findText(self, text):
        return getattr(self, "_index", 0)
        
    def setCurrentIndex(self, index):
        self._index = index
        
    def isChecked(self):
        return getattr(self, "_checked", False)
