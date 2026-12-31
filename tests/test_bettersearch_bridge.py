import os
import sys
import types
import unittest

sys.path.append(os.path.dirname(__file__))

from _helpers import install_anki_stubs, load_addon_module

install_anki_stubs()

bridge = load_addon_module("bettersearch_bridge")


class _FakeFilterDialog:
    last_kwargs = None
    next_accept = True
    next_selection = []

    def __init__(self, **kwargs):
        _FakeFilterDialog.last_kwargs = kwargs
        self.sel_keys_list = list(_FakeFilterDialog.next_selection)

    def exec(self):
        return 1 if _FakeFilterDialog.next_accept else 0


class TestBetterSearchBridge(unittest.TestCase):
    def setUp(self):
        self._saved_modules = {}
        for name in list(sys.modules):
            if name == "1052724801" or name.endswith(".filter_dialog"):
                self._saved_modules[name] = sys.modules.pop(name)

    def tearDown(self):
        for name in list(sys.modules):
            if name == "1052724801" or name.endswith(".filter_dialog"):
                sys.modules.pop(name, None)
        sys.modules.update(self._saved_modules)

    def test_unavailable_when_not_installed(self):
        self.assertFalse(bridge.is_available())
        self.assertIsNone(bridge.get_filter_dialog_class())
        self.assertIsNone(
            bridge.open_filter_dialog(
                None, ["Default"], "Select Deck", context="csv_import_plus_deck"
            )
        )

    def test_discovers_official_addon_id_and_returns_selection(self):
        mod = types.ModuleType("1052724801.filter_dialog")
        mod.FilterDialog = _FakeFilterDialog
        sys.modules["1052724801.filter_dialog"] = mod

        _FakeFilterDialog.next_accept = True
        _FakeFilterDialog.next_selection = ["Social Science::Geography"]

        self.assertTrue(bridge.is_available())
        selected = bridge.open_filter_dialog(
            None,
            ["Default", "Social Science::Geography"],
            "Select Target Deck",
            context="csv_import_plus_deck",
            multi_selection=False,
        )
        self.assertEqual(selected, ["Social Science::Geography"])
        self.assertEqual(_FakeFilterDialog.last_kwargs["context"], "csv_import_plus_deck")
        self.assertFalse(_FakeFilterDialog.last_kwargs["show_run_search_on_exit"])
        self.assertFalse(_FakeFilterDialog.last_kwargs["show_prepend_minus_button"])
        self.assertFalse(_FakeFilterDialog.last_kwargs["multi_selection_enabled"])

    def test_discovers_renamed_dev_install_and_handles_cancel(self):
        mod = types.ModuleType("anki__BetterSearch.filter_dialog")
        mod.FilterDialog = _FakeFilterDialog
        sys.modules["anki__BetterSearch.filter_dialog"] = mod

        _FakeFilterDialog.next_accept = False
        _FakeFilterDialog.next_selection = ["tag1"]

        self.assertTrue(bridge.is_available())
        self.assertIsNone(
            bridge.open_filter_dialog(
                None,
                ["tag1", "tag2"],
                "Select Tags",
                context="csv_import_plus_tags",
                multi_selection=True,
            )
        )
        self.assertTrue(_FakeFilterDialog.last_kwargs["multi_selection_enabled"])

    def test_merge_tags_text_deduplicates_preserving_order(self):
        merged = bridge.merge_tags_text("geo kerala", ["kerala", "psc", "monsoon", "geo"])
        self.assertEqual(merged, "geo kerala psc monsoon")
        self.assertEqual(bridge.merge_tags_text("", ["tagA", "tagB"]), "tagA tagB")


if __name__ == "__main__":
    unittest.main()
