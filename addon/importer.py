# -*- coding: utf-8 -*-

import csv
import datetime
import html
import io
import os
import tempfile

try:
    from aqt import mw
    from aqt.utils import showWarning
except Exception:  # pragma: no cover - fallback for tests
    mw = None

    def showWarning(_msg):
        pass

from . import detector
from . import anki_helpers

_PENDING_IMPORT_CLEANUP = set()
_IMPORT_DIALOG_HOOKED = False


def _safe_unlink(path: str) -> None:
    try:
        os.unlink(path)
    except Exception:
        pass


def _ensure_import_dialog_cleanup_hook() -> None:
    global _IMPORT_DIALOG_HOOKED
    if _IMPORT_DIALOG_HOOKED:
        return
    try:
        from anki.hooks import wrap
        from aqt.import_export import import_dialog
    except Exception:
        return

    def _after_init(self, *args, **kwargs) -> None:
        path = getattr(getattr(self, "args", None), "path", None)
        if not path:
            return
        if path in _PENDING_IMPORT_CLEANUP:
            _PENDING_IMPORT_CLEANUP.discard(path)
            try:
                self.finished.connect(lambda _=None, p=path: _safe_unlink(p))
            except Exception:
                pass

    import_dialog.ImportDialog.__init__ = wrap(
        import_dialog.ImportDialog.__init__, _after_init, "after"
    )
    _IMPORT_DIALOG_HOOKED = True


def _has_latest_importer() -> bool:
    if mw is None:
        return False
    try:
        from aqt.import_export.importing import import_file  # noqa: F401
        return True
    except Exception:
        return False


def _open_with_latest_importer(path: str) -> bool:
    if mw is None:
        return False
    try:
        from aqt.import_export.importing import import_file
    except Exception:
        return False

    _ensure_import_dialog_cleanup_hook()
    _PENDING_IMPORT_CLEANUP.add(path)
    import_file(mw, path)
    return True


def open_with_default_importer(raw_content, deck_combo, deck_infos):
    if mw is None:
        showWarning("Anki is not available.")
        return
    if not raw_content:
        showWarning("Provide CSV via Paste or choose a CSV file first.")
        return

    # Select deck for sane defaults
    deck_idx = deck_combo.currentIndex()
    if deck_idx < 0:
        deck_idx = deck_combo.findText(deck_combo.currentText())
    deck_id = anki_helpers.deck_id_from_index(deck_infos, deck_idx)
    if deck_id is not None:
        try:
            mw.col.decks.select(deck_id)
        except Exception:
            pass

    # Modern Anki natively parses #separator/#html/#notetype/#tags headers;
    # only strip directives when falling back to the legacy importer.
    use_latest = _has_latest_importer()
    csv_content = (
        raw_content.lstrip("\ufeff")
        if use_latest
        else detector.strip_directive_lines(raw_content)
    )
    try:
        fd, path = tempfile.mkstemp(
            prefix="anki_csv_import_plus_", suffix=".csv", text=True
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                fd = -1
                f.write(csv_content)
        except Exception as e:
            if fd >= 0:
                try:
                    os.close(fd)
                except Exception:
                    pass
            _safe_unlink(path)
            showWarning(f"Could not write temp CSV: {e}")
            return
    except Exception as e:
        showWarning(f"Could not create temp file: {e}")
        return

    used_latest = False
    try:
        used_latest = _open_with_latest_importer(path)
        if not used_latest:
            from aqt.importing import importFile

            importFile(mw, path)
            # Dialog intentionally stays open for further imports
    except Exception as e:
        showWarning(f"Could not open import dialog: {e}")
        if used_latest:
            _PENDING_IMPORT_CLEANUP.discard(path)
            _safe_unlink(path)
    finally:
        if not used_latest:
            _safe_unlink(path)


def _format_field_value(raw_val: str, allow_html: bool) -> str:
    val_str = raw_val.strip()
    if not allow_html:
        val_str = html.escape(val_str)
    return val_str.replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def _apply_row_tags(note, row, field_names, field_mapping, extra_tags):
    if field_mapping:
        tags_col_idx = field_mapping.get("Tags")
        if tags_col_idx is not None and 0 <= tags_col_idx < len(row):
            tags_val = row[tags_col_idx].strip()
            if tags_val:
                for t in tags_val.split():
                    if t not in note.tags:
                        note.tags.append(t)
    else:
        if len(row) > len(field_names):
            tags = row[-1].strip()
            if tags:
                for t in tags.split():
                    if t not in note.tags:
                        note.tags.append(t)

    for tag in extra_tags:
        if tag not in note.tags:
            note.tags.append(tag)


def do_import(
    raw_content,
    deck_combo,
    deck_infos,
    notetype_combo,
    model_infos,
    header_check,
    delimiter_combo,
    allow_html=True,
    existing_notes_index=2,
    match_scope_index=0,
    tag_all="",
    tag_updated="",
    field_mapping=None,
):
    if not raw_content:
        showWarning("Provide CSV via Paste or choose a CSV file first.")
        return

    directives = detector.extract_directives(raw_content)
    csv_content = detector.strip_directive_lines(raw_content)

    deck_idx = deck_combo.currentIndex()
    if deck_idx < 0:
        deck_idx = deck_combo.findText(deck_combo.currentText())
    model_idx = notetype_combo.currentIndex()
    deck_id = anki_helpers.deck_id_from_index(deck_infos, deck_idx)
    model_id = anki_helpers.model_id_from_index(model_infos, model_idx)

    if deck_id is None:
        showWarning("Could not resolve target deck.")
        return
    if model_id is None:
        showWarning("Could not resolve note type.")
        return

    try:
        notetype = mw.col.models.get(model_id)
        if not notetype:
            showWarning("Selected note type not found.")
            return

        delimiter = get_delimiter(delimiter_combo, csv_content, raw_content=raw_content)
        reader = csv.reader(io.StringIO(csv_content), delimiter=delimiter)
        rows = [r for r in reader]
        if not rows:
            showWarning("No data rows found.")
            return

        if header_check.isChecked():
            rows = rows[1:]
            if not rows:
                showWarning("No data rows found after skipping header row.")
                return

        field_names = [f["name"] for f in notetype["flds"]]

        # Check if field_mapping is valid (at least one field mapped to a column index)
        is_mapping_valid = False
        if field_mapping:
            for f_name in field_names:
                col_idx = field_mapping.get(f_name)
                if col_idx is not None:
                    is_mapping_valid = True
                    break
        if not is_mapping_valid:
            field_mapping = None

        mw.col.decks.select(deck_id)

        # Retrieve existing notes for duplicate checking if mode is Update or Preserve
        existing_notes = {}
        if existing_notes_index in (0, 1) and mw is not None:
            if match_scope_index == 1:
                # Same note type and deck
                db_rows = mw.col.db.all(
                    "select distinct n.id, n.flds from notes n "
                    "join cards c on n.id = c.nid "
                    "where n.mid = ? and c.did = ?",
                    model_id, deck_id
                )
            else:
                # Same note type
                db_rows = mw.col.db.all(
                    "select id, flds from notes where mid = ?", model_id
                )

            for nid, flds in db_rows:
                first_fld = flds.split("\x1f")[0].strip()
                if first_fld:
                    existing_notes[first_fld] = nid

        added = 0
        updated = 0
        skipped_empty = 0
        notes_to_add = []
        notes_to_update = []
        pending_updates_by_id = {}
        seen_new_keys = set()

        # Merge #tags: header with UI tag_all without duplicates.
        combined_tag_all = " ".join(
            part for part in (tag_all, directives.get("tags", "")) if part
        )
        tags_all_list = list(dict.fromkeys(t for t in combined_tag_all.strip().split() if t))
        tags_updated_list = list(dict.fromkeys(t for t in tag_updated.strip().split() if t))

        for row in rows:
            if not row or all(not c.strip() for c in row):
                skipped_empty += 1
                continue

            # Determine key (first field processed)
            if field_mapping and len(field_names) > 0:
                first_field_col_idx = field_mapping.get(field_names[0])
            else:
                first_field_col_idx = 0

            if first_field_col_idx is not None and 0 <= first_field_col_idx < len(row):
                first_val_processed = _format_field_value(row[first_field_col_idx], allow_html)
            else:
                first_val_processed = ""

            existing_note_id = existing_notes.get(first_val_processed) if first_val_processed else None

            if existing_note_id is not None:
                if existing_notes_index == 1:
                    # Preserve: do nothing, skip this row
                    continue
                elif existing_notes_index == 0:
                    # Update: update existing note (reuse in-flight note if matched again)
                    try:
                        note = pending_updates_by_id.get(existing_note_id)
                        is_new_pending = note is None
                        if is_new_pending:
                            note = mw.col.get_note(existing_note_id)
                        if field_mapping:
                            for f_idx, f_name in enumerate(field_names):
                                col_idx = field_mapping.get(f_name)
                                if col_idx is not None and 0 <= col_idx < len(row):
                                    note.fields[f_idx] = _format_field_value(row[col_idx], allow_html)
                        else:
                            for i, val in enumerate(row[: len(field_names)]):
                                note.fields[i] = _format_field_value(val, allow_html)

                        _apply_row_tags(
                            note,
                            row,
                            field_names,
                            field_mapping,
                            tags_all_list + tags_updated_list,
                        )

                        if is_new_pending:
                            pending_updates_by_id[existing_note_id] = note
                            notes_to_update.append(note)
                        continue
                    except Exception:
                        pass

            # In Preserve mode, also skip duplicate keys within the same CSV batch
            if existing_notes_index == 1 and first_val_processed:
                if first_val_processed in seen_new_keys:
                    continue
                seen_new_keys.add(first_val_processed)

            # Duplicate/Create New Note
            note = mw.col.new_note(notetype)
            if field_mapping:
                for f_idx, f_name in enumerate(field_names):
                    col_idx = field_mapping.get(f_name)
                    if col_idx is not None and 0 <= col_idx < len(row):
                        note.fields[f_idx] = _format_field_value(row[col_idx], allow_html)
            else:
                for i, val in enumerate(row[: len(field_names)]):
                    note.fields[i] = _format_field_value(val, allow_html)

            _apply_row_tags(note, row, field_names, field_mapping, tags_all_list)

            notes_to_add.append(note)

        added_cards_previews = []
        mw.progress.start()
        try:
            # Merge operations in modern Anki for native batch Ctrl+Z
            use_bulk_undo = hasattr(mw.col, "add_custom_undo_entry") and hasattr(mw.col, "merge_undo_entries")
            undo_entry = None
            if use_bulk_undo:
                try:
                    undo_entry = mw.col.add_custom_undo_entry("CSV Import")
                except Exception:
                    pass
            else:
                mw.checkpoint("CSV Import Plus")

            # Save updated notes
            for note in notes_to_update:
                try:
                    if hasattr(mw.col, "update_note"):
                        mw.col.update_note(note)
                    else:
                        note.flush()
                    updated += 1
                    if len(note.fields) > 0:
                        added_cards_previews.append({"id": note.id, "preview": note.fields[0]})
                    else:
                        added_cards_previews.append({"id": note.id, "preview": "Updated Note"})
                except Exception:
                    pass

            # Save new notes
            for note in notes_to_add:
                try:
                    mw.col.add_note(note, deck_id)
                    added += 1
                    if len(note.fields) > 0:
                        added_cards_previews.append({"id": note.id, "preview": note.fields[0]})
                    else:
                        added_cards_previews.append({"id": note.id, "preview": "Empty Note"})
                except Exception:
                    pass

            if use_bulk_undo and undo_entry is not None:
                try:
                    mw.col.merge_undo_entries(undo_entry)
                except Exception:
                    pass
        finally:
            mw.progress.finish()
        mw.reset()

        deck_name = deck_combo.currentText()
        if (added + updated) > 0:
            if not hasattr(mw, "csv_import_plus_history"):
                mw.csv_import_plus_history = []
            now_str = datetime.datetime.now().strftime("%I:%M %p")
            mw.csv_import_plus_history.append({
                "time": now_str,
                "deck_name": deck_name,
                "notetype_name": notetype.get("name", "Unknown"),
                "expanded": False,
                "added": added,
                "updated": updated,
                "cards": added_cards_previews
            })
        return {
            "added": added,
            "updated": updated,
            "skipped_empty": skipped_empty,
            "deck_name": deck_name,
            "used_auto_delimiter": delimiter_combo.currentIndex() == 0,
            "delimiter_name": detector.get_delimiter_name(delimiter),
        }
    except Exception as e:
        showWarning(f"Import failed: {str(e)}")
        return None


def get_delimiter(delimiter_combo, content, raw_content=None):
    selection = delimiter_combo.currentText()
    if delimiter_combo.currentIndex() == 0 or selection.startswith("Auto-detect"):
        # A #separator: header in the original (unstripped) content wins.
        source = raw_content if raw_content is not None else content
        forced = detector.get_directive_delimiter(source) if source else None
        if forced is not None:
            return forced
        if content:
            try:
                delimiter, _ = detector.detect_csv_format(content)
                return delimiter
            except Exception:
                return ","
        return ","
    mapping = {
        "Comma (,)": ",",
        "Tab": "\t",
        "Semicolon (;)": ";",
        "Pipe (|)": "|",
    }
    return mapping.get(selection, ",")
