# -*- coding: utf-8 -*-

import csv
import io
import re

from aqt import mw


def _strip_bom(content: str) -> str:
    return (content or "").lstrip("\ufeff")


def extract_directives(content: str) -> dict:
    directives = {}
    for line in _strip_bom(content).splitlines():
        if not line.strip():
            continue
        if not line.lstrip().startswith("#"):
            break
        m = re.match(r"^\s*#\s*([A-Za-z0-9_\-]+)\s*:(.*)$", line)
        if m:
            key = m.group(1).lower()
            raw_val = m.group(2)
            val = raw_val.strip()
            if not val and key == "separator" and raw_val in (" ", "\t"):
                val = raw_val
            if val:
                directives[key] = val
    return directives


def strip_directive_lines(content: str) -> str:
    out = []
    skipping = True
    for line in _strip_bom(content).splitlines():
        if skipping and line.strip().startswith("#"):
            continue
        skipping = skipping and not line.strip()
        if not skipping:
            out.append(line)
    return "\n".join(out)


def normalize_name(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"[\s_\-]+", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", "", s)
    return s


def detect_cloze_in_text(content: str) -> bool:
    return bool(re.search(r"\{\{c\d+::", content or "", re.IGNORECASE))


def find_model_index_by_name(model_infos, name: str):
    if not name or not model_infos:
        return None
    target = name.strip().lower()
    alias_map = {
        "cloze": "cloze",
        "basic": "basic",
        "basic (and reversed card)": "basic (and reversed card)",
        "basic (type in the answer)": "basic (type in the answer)",
    }
    target = alias_map.get(target, target)
    for i, m in enumerate(model_infos):
        if m.name.strip().lower() == target:
            return i
    return None


def count_non_empty_rows(content: str, delimiter: str) -> int:
    if not content:
        return 0
    try:
        reader = csv.reader(io.StringIO(content), delimiter=delimiter)
        return sum(1 for row in reader if any(c.strip() for c in row))
    except Exception:
        return 0


def detect_csv_format(content: str):
    sample = content[:2048]
    try:
        sniffer = csv.Sniffer()
        dialect = sniffer.sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except Exception:
        delimiter = fallback_delimiter_detection(sample)
    rows = count_non_empty_rows(content, delimiter)
    return delimiter, rows


def fallback_delimiter_detection(sample: str):
    lines = [line for line in sample.splitlines() if line.strip()][:5]
    if not lines:
        return ","
    delims = [",", "\t", ";", "|"]
    delimiter_counts = {}
    for d in delims:
        counts = [line.count(d) for line in lines]
        if counts:
            avg = sum(counts) / len(counts)
            if len(set(counts)) == 1 and counts[0] > 0:
                delimiter_counts[d] = (avg, True)
            elif avg > 0:
                delimiter_counts[d] = (avg, False)
    if delimiter_counts:
        sorted_delims = sorted(
            delimiter_counts.items(),
            key=lambda x: (x[1][1], x[1][0]),
            reverse=True,
        )
        return sorted_delims[0][0]
    return ","


def get_delimiter_name(delimiter: str):
    names = {
        ",": "Comma (,)",
        "\t": "Tab",
        ";": "Semicolon (;)",
        "|": "Pipe (|)",
        ":": "Colon (:)",
        " ": "Space",
    }
    return names.get(delimiter, f"'{delimiter}'")


# Anki file headers (Anki manual > Importing > Text files > File Headers):
# #separator / #html / #notetype / #tags / #columns / #deck ...
# Values are case-insensitive; separator also accepts the literal character.
_SEPARATOR_NAMES = {
    "comma": ",",
    "semicolon": ";",
    "tab": "\t",
    "pipe": "|",
    "colon": ":",
    "space": " ",
    ",": ",",
    ";": ";",
    "\t": "\t",
    "|": "|",
    ":": ":",
    " ": " ",
}


def get_directive_delimiter(content: str):
    """Delimiter forced by a #separator: header, or None to auto-detect."""
    value = extract_directives(content).get("separator", "")
    if not value:
        return None
    if value in (" ", "\t"):
        return value
    key = value.strip().lower()
    if key in _SEPARATOR_NAMES:
        return _SEPARATOR_NAMES[key]
    if len(value.strip()) == 1:
        return value.strip()
    return None


def get_directive_bool(content: str, key: str):
    """Boolean forced by a #<key>: header (true/false), or None if absent."""
    value = extract_directives(content).get((key or "").lower(), "")
    text = value.strip().lower()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off"):
        return False
    return None


def delimiter_combo_index(delimiter: str):
    """Index into a CSV delimiter dropdown for a literal delimiter char."""
    return {",": 1, "\t": 2, ";": 3, "|": 4}.get(delimiter)


def delimiter_combo_text(combo_idx: int) -> str:
    """Display label in a CSV delimiter dropdown for a given combo index."""
    return {
        0: "Auto-detect",
        1: "Comma (,)",
        2: "Tab",
        3: "Semicolon (;)",
        4: "Pipe (|)",
    }.get(combo_idx, "Auto-detect")


def detect_content(content: str, model_infos=None, header_check=None,
                   auto_delimiter: bool = True, auto_notetype: bool = True):
    """Single shared detector used by paste, clipboard, and file drops.

    Always strips #directive lines before counting/sniffing/auto-picking,
    honors #separator/#notetype/#html/#tags headers, drops the separator
    from sniffing when the data has no per-line separator (e.g. one-field
    cloze lines), and never lets a no-separator sample fall back to comma
    when a directive forced a delimiter.
    """
    raw = _strip_bom(content)
    directives = extract_directives(raw)
    stripped = strip_directive_lines(raw)

    directive_delimiter = (
        get_directive_delimiter(raw) if auto_delimiter else None
    )
    detected_delimiter = None
    rows_count = 0
    if directive_delimiter is not None:
        delimiter = directive_delimiter
        rows_count = count_non_empty_rows(stripped, delimiter)
    elif auto_delimiter:
        try:
            detected_delimiter, rows_count = detect_csv_format(stripped)
            delimiter = detected_delimiter
        except Exception:
            delimiter = ","
            rows_count = 0
    else:
        delimiter = ","
        rows_count = count_non_empty_rows(stripped, delimiter)

    model_idx = None
    model_name = None
    field_count = None
    model_source = None
    if auto_notetype and model_infos:
        nt_name = directives.get("notetype")
        if nt_name:
            idx = find_model_index_by_name(model_infos, nt_name)
            if idx is not None:
                model_idx = idx
                model_name = model_infos[idx].name
                model_source = "directive"
                try:
                    field_count = len(mw.col.models.get(model_infos[idx].id)["flds"])
                except Exception:
                    field_count = None
        if model_idx is None:
            try:
                best_name, best_fields, best_idx = auto_pick_note_type(
                    stripped, delimiter, model_infos, header_check
                )
            except Exception:
                best_name, best_fields, best_idx = None, None, None
            if best_idx is not None:
                model_idx = best_idx
                model_name = best_name
                field_count = best_fields
                model_source = "auto"

    return {
        "directives": directives,
        "content": stripped,
        "delimiter": delimiter,
        "detected_delimiter": detected_delimiter,
        "directive_delimiter": directive_delimiter,
        "rows_count": rows_count,
        "model_idx": model_idx,
        "model_name": model_name,
        "field_count": field_count,
        "model_source": model_source,
        "allow_html": get_directive_bool(raw, "html"),
        "tags": directives.get("tags", ""),
    }


def _find_cloze_model_index(model_infos):
    cloze_idx = find_model_index_by_name(model_infos, "Cloze")
    if cloze_idx is not None:
        return cloze_idx
    # Fallback for localized/renamed Cloze note types (Anki MODEL_CLOZE == 1).
    for idx, m in enumerate(model_infos or []):
        try:
            nt = mw.col.models.get(m.id)
            if nt and nt.get("type") == 1:
                return idx
        except Exception:
            continue
    return None


def auto_pick_note_type(content: str, delimiter: str, model_infos, header_check=None):
    # Prefer Cloze if we detect cloze patterns
    if detect_cloze_in_text(content):
        cloze_idx = _find_cloze_model_index(model_infos)
        if cloze_idx is not None:
            try:
                cloze_model = mw.col.models.get(model_infos[cloze_idx].id)
                return (
                    model_infos[cloze_idx].name,
                    len(cloze_model["flds"]),
                    cloze_idx,
                )
            except Exception:
                return (model_infos[cloze_idx].name, None, cloze_idx)

    try:
        reader = csv.reader(io.StringIO(content), delimiter=delimiter)
        rows = [r for r in reader if any(c.strip() for c in r)]
    except Exception:
        rows = []

    if not rows:
        return None, None, None

    # Header guess
    header_hint = bool(header_check.isChecked()) if header_check is not None else False
    try:
        sniffer = csv.Sniffer()
        has_header_guess = sniffer.has_header(content[:2048])
    except Exception:
        has_header_guess = False
    has_header = header_hint or has_header_guess

    header = [c.strip() for c in rows[0]] if has_header else None
    sample_rows = rows[1:21] if has_header else rows[:20]
    col_counts = [len(r) for r in sample_rows] or [len(rows[0])]
    observed_cols = max(col_counts) if col_counts else len(rows[0])

    if not model_infos:
        return None, None, None

    best = None
    best_idx = None
    best_name = None
    best_fields = None

    header_norm = [normalize_name(h) for h in (header or [])]
    for idx, m in enumerate(model_infos):
        try:
            nt = mw.col.models.get(m.id)
            field_names = [f["name"] for f in nt["flds"]]
        except Exception:
            continue

        field_count = len(field_names)
        fields_norm = [normalize_name(x) for x in field_names]

        # header-name similarity
        score_name = 0
        if header_norm:
            for h in header_norm:
                if not h:
                    continue
                if h in fields_norm:
                    score_name += 3
                else:
                    if any(h in fn or fn in h for fn in fields_norm if fn):
                        score_name += 1

        # column closeness
        diff = abs(observed_cols - field_count)
        if diff == 0:
            score_cols = 3
        elif diff == 1:
            score_cols = 2
        elif diff == 2:
            score_cols = 1
        else:
            score_cols = 0

        score_tuple = (score_name, score_cols, -field_count)
        if (best is None) or (score_tuple > best):
            best = score_tuple
            best_idx = idx
            best_name = m.name
            best_fields = field_count

    if best_idx is None:
        return None, None, None

    return best_name, best_fields, best_idx
