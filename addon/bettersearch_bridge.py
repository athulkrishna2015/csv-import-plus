# -*- coding: utf-8 -*-
"""Optional integration with AnkiWeb add-on BetterSearch (1052724801).

Provides access to BetterSearch's FilterDialog for fuzzy-filtering decks,
note types, and tags inside CSV Import +. Fails gracefully when
BetterSearch is not installed or disabled.
"""

import importlib
import sys
from typing import Iterable, List, Optional

BETTERSEARCH_ADDON_ID = "1052724801"


def get_filter_dialog_class():
    """Return BetterSearch's FilterDialog class if installed, else None."""
    direct_name = f"{BETTERSEARCH_ADDON_ID}.filter_dialog"
    mod = sys.modules.get(direct_name)
    if mod is not None:
        cls = getattr(mod, "FilterDialog", None)
        if cls is not None:
            return cls

    # Try importing directly by AnkiWeb add-on ID if not yet imported.
    if BETTERSEARCH_ADDON_ID in sys.modules:
        try:
            mod = importlib.import_module(direct_name)
            cls = getattr(mod, "FilterDialog", None)
            if cls is not None:
                return cls
        except Exception:
            pass

    # Fallback for renamed or development installs of BetterSearch.
    for mod_name, candidate in list(sys.modules.items()):
        if not mod_name or candidate is None:
            continue
        if mod_name == "filter_dialog" or mod_name.endswith(".filter_dialog"):
            cls = getattr(candidate, "FilterDialog", None)
            if cls is not None and isinstance(cls, type):
                return cls

    return None


def is_available() -> bool:
    """Return True if BetterSearch's FilterDialog can be opened."""
    return get_filter_dialog_class() is not None


def open_filter_dialog(
    parent,
    values: Iterable[str],
    window_title: str,
    *,
    context: str,
    multi_selection: bool = False,
    prefill: str = "",
    sort_vals: bool = True,
) -> Optional[List[str]]:
    """Open BetterSearch's FilterDialog and return selected strings, or None.

    Uses a CSV Import +-specific `context` and disables browser-only controls
    (`show_run_search_on_exit=False`, `show_prepend_minus_button=False`) so
    BetterSearch's own Card Browser settings are never overwritten.
    """
    filter_dialog_cls = get_filter_dialog_class()
    if filter_dialog_cls is None:
        return None

    items = [str(v) for v in values if v]
    if not items:
        return None

    try:
        dialog = filter_dialog_cls(
            parent=parent,
            parent_is_browser=False,
            values_as_list_or_dict=items,
            windowtitle=window_title,
            prefill=prefill,
            adjPos=False,
            show_star=False,
            check_star=False,
            show_prepend_minus_button=False,
            check_prepend_minus_button=False,
            show_run_search_on_exit=False,
            sort_vals=sort_vals,
            multi_selection_enabled=multi_selection,
            context=context,
        )
    except TypeError:
        # Fallback if a future BetterSearch release changes optional kwargs.
        dialog = filter_dialog_cls(
            parent=parent,
            values_as_list_or_dict=items,
            windowtitle=window_title,
        )

    if not dialog.exec():
        return None

    raw_selected = getattr(dialog, "sel_keys_list", None)
    if isinstance(raw_selected, str):
        selected = [raw_selected] if raw_selected.strip() else []
    elif isinstance(raw_selected, (list, tuple)):
        selected = [str(x).strip() for x in raw_selected if str(x).strip()]
    else:
        selected = []

    return selected or None


def merge_tags_text(existing_text: str, new_tags: Iterable[str]) -> str:
    """Merge space-separated tags into existing text without duplicates."""
    existing = [t for t in (existing_text or "").strip().split() if t]
    seen = set(existing)
    for tag in new_tags or ():
        clean = str(tag).strip()
        if clean and clean not in seen:
            existing.append(clean)
            seen.add(clean)
    return " ".join(existing)
