import os
import sys
import types
import unittest

sys.path.append(os.path.dirname(__file__))

from _helpers import install_anki_stubs, load_addon_module

install_anki_stubs()

importer = load_addon_module("importer")
detector = load_addon_module("detector")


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


class TestImporter(unittest.TestCase):
    def _setup_mock_col(self, existing_rows=None):
        from aqt import mw

        class MockNote:
            def __init__(self, notetype, nid=1):
                self.fields = [""] * len(notetype["flds"])
                self.tags = []
                self.id = nid
                self.mid = notetype["id"]

        existing_map = {}
        for nid, fields in (existing_rows or []):
            n = MockNote({"id": 1, "name": "Basic", "flds": [{"name": "Front"}, {"name": "Back"}]}, nid=nid)
            n.fields = list(fields)
            existing_map[nid] = n

        class MockDecks:
            def select(self, did):
                pass

            def current(self):
                return {"name": "Default"}

        class MockModels:
            def get(self, mid):
                return {"id": 1, "name": "Basic", "flds": [{"name": "Front"}, {"name": "Back"}]}

        added_notes = []
        updated_notes = []
        progress_state = {"started": 0, "finished": 0}

        mock_col = types.SimpleNamespace()
        mock_col.models = MockModels()
        mock_col.decks = MockDecks()
        mock_col.add_note = lambda note, deck_id: added_notes.append(note) or 1
        mock_col.update_note = lambda note: updated_notes.append(note)
        mock_col.new_note = lambda notetype: MockNote(notetype)
        mock_col.get_note = lambda nid: existing_map[nid]
        mock_col.db = types.SimpleNamespace(
            all=lambda *args, **kwargs: [
                (nid, "\x1f".join(n.fields)) for nid, n in existing_map.items()
            ]
        )

        mw.col = mock_col
        mw.checkpoint = lambda *args, **kwargs: None
        mw.progress = types.SimpleNamespace(
            start=lambda: progress_state.__setitem__("started", progress_state["started"] + 1),
            finish=lambda: progress_state.__setitem__("finished", progress_state["finished"] + 1),
        )
        mw.reset = lambda: None
        return added_notes, updated_notes, progress_state

    def test_get_delimiter_auto(self):
        combo = _DummyCombo("Auto-detect", 0)
        delim = importer.get_delimiter(combo, "A\tB\n1\t2")
        self.assertEqual(delim, "\t")

    def test_get_delimiter_manual(self):
        combo = _DummyCombo("Pipe (|)", 4)
        delim = importer.get_delimiter(combo, "A|B\n1|2")
        self.assertEqual(delim, "|")

    def test_get_delimiter_manual_overrides_auto_and_directive(self):
        # Matching bulk-import DummyWidget text produced by delimiter_combo_text()
        combo = _DummyCombo(detector.delimiter_combo_text(1), 1)
        raw = "#separator:Semicolon\nA,B\n1,2"
        delim = importer.get_delimiter(combo, "A,B\n1,2", raw_content=raw)
        self.assertEqual(delim, ",")

    def test_do_import_html_handling(self):
        added_notes, _, _ = self._setup_mock_col()

        deck_combo = _DummyCombo("Default", 0)
        notetype_combo = _DummyCombo("Basic", 0)
        delimiter_combo = _DummyCombo("Comma (,)", 1)
        header_check = types.SimpleNamespace(isChecked=lambda: False)

        raw_csv = "<b>Front</b>,Back <with> HTML\nLine 2 Front,Line 2 Back"

        # 1. HTML Disabled
        added_notes.clear()
        res = importer.do_import(
            raw_csv,
            deck_combo,
            [types.SimpleNamespace(name="Default", id=1)],
            notetype_combo,
            [types.SimpleNamespace(name="Basic", id=1)],
            header_check,
            delimiter_combo,
            allow_html=False,
            existing_notes_index=2,  # Duplicate mode
            tag_all="tag1 tag2",
        )
        self.assertEqual(res["added"], 2)
        self.assertEqual(added_notes[0].fields[0], "&lt;b&gt;Front&lt;/b&gt;")
        self.assertEqual(added_notes[0].fields[1], "Back &lt;with&gt; HTML")
        self.assertEqual(added_notes[0].tags, ["tag1", "tag2"])

        # 2. HTML Enabled
        added_notes.clear()
        res = importer.do_import(
            raw_csv,
            deck_combo,
            [types.SimpleNamespace(name="Default", id=1)],
            notetype_combo,
            [types.SimpleNamespace(name="Basic", id=1)],
            header_check,
            delimiter_combo,
            allow_html=True,
            existing_notes_index=2,  # Duplicate mode
            tag_all="tag1 tag2",
        )
        self.assertEqual(res["added"], 2)
        self.assertEqual(added_notes[0].fields[0], "<b>Front</b>")
        self.assertEqual(added_notes[0].fields[1], "Back <with> HTML")
        self.assertEqual(added_notes[0].tags, ["tag1", "tag2"])

    def test_do_import_tags_directive_and_update_csv_tags(self):
        added_notes, updated_notes, progress_state = self._setup_mock_col(
            existing_rows=[(42, ["Q1", "OldA"])]
        )
        deck_combo = _DummyCombo("Default", 0)
        notetype_combo = _DummyCombo("Basic", 0)
        delimiter_combo = _DummyCombo("Auto-detect", 0)
        header_check = types.SimpleNamespace(isChecked=lambda: False)

        raw_csv = (
            "\ufeff#separator:Semicolon\n"
            "#tags: dir_tag\n"
            "Q1;NewA;csv_tag\n"
            "Q2;Ans2;new_csv_tag\n"
        )
        res = importer.do_import(
            raw_csv,
            deck_combo,
            [types.SimpleNamespace(name="Default", id=1)],
            notetype_combo,
            [types.SimpleNamespace(name="Basic", id=1)],
            header_check,
            delimiter_combo,
            allow_html=True,
            existing_notes_index=0,  # Update mode
            tag_all="ui_tag",
            tag_updated="upd_tag",
        )
        self.assertEqual(res["added"], 1)
        self.assertEqual(res["updated"], 1)
        self.assertEqual(updated_notes[0].fields, ["Q1", "NewA"])
        self.assertIn("csv_tag", updated_notes[0].tags)
        self.assertIn("dir_tag", updated_notes[0].tags)
        self.assertIn("ui_tag", updated_notes[0].tags)
        self.assertIn("upd_tag", updated_notes[0].tags)
        self.assertIn("new_csv_tag", added_notes[0].tags)
        self.assertIn("dir_tag", added_notes[0].tags)
        self.assertEqual(progress_state["started"], 1)
        self.assertEqual(progress_state["finished"], 1)

    def test_do_import_preserve_deduplicates_within_batch(self):
        added_notes, _, _ = self._setup_mock_col()
        deck_combo = _DummyCombo("Default", 0)
        notetype_combo = _DummyCombo("Basic", 0)
        delimiter_combo = _DummyCombo("Comma (,)", 1)
        header_check = types.SimpleNamespace(isChecked=lambda: False)

        raw_csv = "SameKey,First\nSameKey,Second\nOtherKey,Third"
        res = importer.do_import(
            raw_csv,
            deck_combo,
            [types.SimpleNamespace(name="Default", id=1)],
            notetype_combo,
            [types.SimpleNamespace(name="Basic", id=1)],
            header_check,
            delimiter_combo,
            existing_notes_index=1,  # Preserve mode
        )
        self.assertEqual(res["added"], 2)
        self.assertEqual([n.fields for n in added_notes], [["SameKey", "First"], ["OtherKey", "Third"]])


if __name__ == "__main__":
    unittest.main()
