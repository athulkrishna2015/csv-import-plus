import os
import sys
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

    def test_strip_directive_lines(self):
        content = """#notetype: Cloze\n#tags: demo\n\nA,B\n1,2"""
        stripped = detector.strip_directive_lines(content)
        self.assertEqual(stripped.splitlines()[0], "A,B")

    def test_normalize_name(self):
        self.assertEqual(detector.normalize_name("  Front-Text!! "), "front text")

    def test_detect_cloze_in_text(self):
        self.assertTrue(detector.detect_cloze_in_text("{{c1::Answer}}"))
        self.assertFalse(detector.detect_cloze_in_text("No cloze here"))

    def test_detect_csv_format(self):
        delim, rows = detector.detect_csv_format("A,B\n1,2\n3,4")
        self.assertEqual(delim, ",")
        self.assertEqual(rows, 3)

    def test_fallback_delimiter_detection(self):
        sample = "A;B\n1;2\n3;4"
        self.assertEqual(detector.fallback_delimiter_detection(sample), ";")

    def test_get_delimiter_name(self):
        self.assertEqual(detector.get_delimiter_name("|"), "Pipe (|)")

    def test_directive_separator_and_html(self):
        content = "#separator:Semicolon\n#html:true\nA;B\n1;2"
        self.assertEqual(detector.get_directive_delimiter(content), ";")
        self.assertTrue(detector.get_directive_bool(content, "html"))
        # Literal characters and case-insensitivity
        self.assertEqual(detector.get_directive_delimiter("#separator:;\nA;B"), ";")
        self.assertEqual(detector.get_directive_delimiter("#separator:TAB\nA\tB"), "\t")
        self.assertIsNone(detector.get_directive_delimiter("A,B\n1,2"))
        self.assertFalse(detector.get_directive_bool("#html:false\nA,B", "html"))
        self.assertIsNone(detector.get_directive_bool("A,B", "html"))
        self.assertEqual(detector.delimiter_combo_index(";"), 3)
        self.assertIsNone(detector.delimiter_combo_index(":"))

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


if __name__ == "__main__":
    unittest.main()
