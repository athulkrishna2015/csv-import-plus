import os
import sys
import types
import unittest

sys.path.append(os.path.dirname(__file__))

from _helpers import install_anki_stubs, load_addon_module

install_anki_stubs()

detector = load_addon_module("detector")


class TestDetector(unittest.TestCase):
    def test_extract_directives(self):
        content = """#notetype: Basic\n#foo: bar\n\nFront,Back\n1,2"""
        directives = detector.extract_directives(content)
        self.assertEqual(directives.get("notetype"), "Basic")
        self.assertEqual(directives.get("foo"), "bar")

    def test_extract_and_strip_with_utf8_bom(self):
        content = (
            "\ufeff#separator:Semicolon\n"
            "#html:true\n"
            "#notetype:cloze\n"
            "Line {{c1::one, two}} end\n"
            "Line {{c1::three}} end\n"
        )
        directives = detector.extract_directives(content)
        self.assertEqual(directives.get("separator"), "Semicolon")
        self.assertEqual(directives.get("html"), "true")
        self.assertEqual(directives.get("notetype"), "cloze")
        stripped = detector.strip_directive_lines(content)
        self.assertEqual(stripped.splitlines()[0], "Line {{c1::one, two}} end")
        self.assertEqual(len(stripped.splitlines()), 2)

    def test_strip_directive_lines(self):
        content = """#notetype: Cloze\n#tags: demo\n\nA,B\n1,2"""
        stripped = detector.strip_directive_lines(content)
        self.assertEqual(stripped.splitlines()[0], "A,B")

    def test_normalize_name(self):
        self.assertEqual(detector.normalize_name("  Front-Text!! "), "front text")

    def test_detect_cloze_in_text(self):
        self.assertTrue(detector.detect_cloze_in_text("{{c1::Answer}}"))
        self.assertTrue(detector.detect_cloze_in_text("{{C2::Uppercase}}"))
        self.assertFalse(detector.detect_cloze_in_text("No cloze here"))

    def test_detect_csv_format(self):
        delim, rows = detector.detect_csv_format("A,B\n1,2\n\n3,4\n")
        self.assertEqual(delim, ",")
        self.assertEqual(rows, 3)

    def test_fallback_delimiter_detection(self):
        sample = "A;B\n1;2\n3;4"
        self.assertEqual(detector.fallback_delimiter_detection(sample), ";")

    def test_get_delimiter_name(self):
        self.assertEqual(detector.get_delimiter_name("|"), "Pipe (|)")
        self.assertEqual(detector.get_delimiter_name(":"), "Colon (:)")
        self.assertEqual(detector.get_delimiter_name(" "), "Space")

    def test_directive_separator_and_html(self):
        content = "#separator:Semicolon\n#html:true\nA;B\n1;2"
        self.assertEqual(detector.get_directive_delimiter(content), ";")
        self.assertTrue(detector.get_directive_bool(content, "html"))
        # Literal characters (including space/tab) and case-insensitivity
        self.assertEqual(detector.get_directive_delimiter("#separator:;\nA;B"), ";")
        self.assertEqual(detector.get_directive_delimiter("#separator:TAB\nA\tB"), "\t")
        self.assertEqual(detector.get_directive_delimiter("#separator: \nA B"), " ")
        self.assertEqual(detector.get_directive_delimiter("#separator:\t\nA\tB"), "\t")
        self.assertIsNone(detector.get_directive_delimiter("A,B\n1,2"))
        self.assertFalse(detector.get_directive_bool("#html:false\nA,B", "html"))
        self.assertIsNone(detector.get_directive_bool("A,B", "html"))
        self.assertEqual(detector.delimiter_combo_index(";"), 3)
        self.assertIsNone(detector.delimiter_combo_index(":"))
        self.assertEqual(detector.delimiter_combo_text(3), "Semicolon (;)")
        self.assertEqual(detector.delimiter_combo_text(0), "Auto-detect")

    def test_detect_content_honors_directives_and_strips_rows(self):
        # The reported case: semicolon directive + cloze one-field lines.
        # Directive lines must not inflate the row count, the forced
        # semicolon must win over comma sniffing (commas live inside the
        # cloze text), and #notetype:cloze must resolve.
        content = (
            "#separator:Semicolon\n"
            "#html:true\n"
            "#notetype:cloze\n"
            "A {{c1::x, y}} line\n"
            "B {{c1::z}} line"
        )

        class _Model:
            def __init__(self, name, id_):
                self.name = name
                self.id = id_

        models = [_Model("Basic", 1), _Model("Cloze", 2)]
        result = detector.detect_content(content, model_infos=models)
        self.assertEqual(result["delimiter"], ";")
        self.assertEqual(result["directive_delimiter"], ";")
        self.assertEqual(result["rows_count"], 2)
        self.assertEqual(result["model_idx"], 1)
        self.assertEqual(result["model_source"], "directive")
        self.assertTrue(result["allow_html"])
        self.assertEqual(result["content"].splitlines()[0], "A {{c1::x, y}} line")

    def test_detect_content_auto_without_directives(self):
        result = detector.detect_content("A,B\n1,2\n3,4")
        self.assertEqual(result["delimiter"], ",")
        self.assertEqual(result["rows_count"], 3)
        self.assertIsNone(result["directive_delimiter"])
        self.assertIsNone(result["allow_html"])

    def test_auto_pick_note_type_handles_none_header_check_and_localized_cloze(self):
        from aqt import mw

        old_col = mw.col
        try:
            mw.col = types.SimpleNamespace(
                models=types.SimpleNamespace(
                    get=lambda mid: {
                        1: {"id": 1, "name": "Basic", "type": 0, "flds": [{"name": "Front"}, {"name": "Back"}]},
                        2: {"id": 2, "name": "Lueckentext", "type": 1, "flds": [{"name": "Text"}, {"name": "Extra"}]},
                    }[mid]
                )
            )
            models = [
                types.SimpleNamespace(name="Basic", id=1),
                types.SimpleNamespace(name="Lueckentext", id=2),
            ]
            # Without header_check (None), non-cloze CSV should still pick Basic cleanly.
            res_basic = detector.detect_content("Front,Back\nQ,A", model_infos=models, header_check=None)
            self.assertEqual(res_basic["model_name"], "Basic")
            self.assertEqual(res_basic["model_idx"], 0)

            # Cloze text with localized Cloze note type (type == 1) should pick it.
            res_cloze = detector.detect_content("Hello {{c1::world}}", model_infos=models, header_check=None)
            self.assertEqual(res_cloze["model_name"], "Lueckentext")
            self.assertEqual(res_cloze["model_idx"], 1)
        finally:
            mw.col = old_col


if __name__ == "__main__":
    unittest.main()
