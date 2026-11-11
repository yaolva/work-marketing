"""Server-side series fill helpers (stdlib only).

Pure parsing/detection for the parent-size-table -> modification-cards
flow: the parent card carries the size table in DETAIL_TEXT and the child
ID list in PROP[256]; one filled child is the reference sample, the rest
are filled by analogy. File IO and pipeline wiring live in
host_executor.py — this module never touches the network or the disk.
"""

import re
from html.parser import HTMLParser

# Code-like cell values (article/vendor codes): port of the userscript
# MODM_ARTICLE_RE semantics — 4-24 chars, letters/digits/hyphen, >= 2
# digits. Internal whitespace is stripped BEFORE matching (v1.3.12:
# '512 12' -> '51212').
CODE_LIKE_RE = re.compile(
    r"^(?=(?:[^0-9]*[0-9]){2})[A-Za-z\u0400-\u04ff0-9-]{4,24}$")

# Parsing caps (generous; the executor passes its own env-overridable
# values explicitly, these are the standalone defaults).
DEFAULT_MAX_TABLES = 20
DEFAULT_MAX_ROWS = 500
DEFAULT_MAX_CELLS = 50
DEFAULT_MAX_CELL_CHARS = 2000


def normalize_code(text):
    """Strip ALL whitespace (spaces/nbsp/tabs) for code comparison."""
    return re.sub(r"\s+", "", str(text or ""), flags=re.UNICODE)


def is_code_like(text):
    """True when the whitespace-stripped cell looks like an article code."""
    return bool(CODE_LIKE_RE.match(normalize_code(text)))


def _clean_cell(text, max_chars=DEFAULT_MAX_CELL_CHARS):
    """Collapse whitespace (nbsp -> space), strip, truncate."""
    collapsed = re.sub(r"\s+", " ", str(text or "").replace(" ", " "))
    collapsed = collapsed.strip()
    if max_chars is not None and len(collapsed) > max_chars:
        collapsed = collapsed[:max_chars]
    return collapsed


class _TableParser(HTMLParser):
    """Tolerant outermost-table parser (attrs/styles/nested tags/nbsp).

    Nested <table> tags inside a cell are ignored as structure (their
    text still lands in the cell). Rows are lists of cell strings;
    short rows are padded with "" so column indexing is always safe.
    """

    def __init__(self, max_tables=DEFAULT_MAX_TABLES,
                 max_rows=DEFAULT_MAX_ROWS, max_cells=DEFAULT_MAX_CELLS,
                 max_cell_chars=DEFAULT_MAX_CELL_CHARS):
        super().__init__(convert_charrefs=True)
        self.max_tables = max_tables
        self.max_rows = max_rows
        self.max_cells = max_cells
        self.max_cell_chars = max_cell_chars
        self.tables = []  # list of {"rows": [[cell, ...], ...]}
        self._depth = 0
        self._current = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        name = tag.lower()
        if name == "table":
            self._depth += 1
            if self._depth == 1 and len(self.tables) < self.max_tables:
                self._current = {"rows": []}
                self.tables.append(self._current)
        elif name == "tr":
            if self._depth == 1 and self._current is not None \
                    and len(self._current["rows"]) < self.max_rows:
                self._row = []
        elif name in ("td", "th"):
            if self._depth == 1 and self._row is not None \
                    and len(self._row) < self.max_cells:
                self._cell = []

    def handle_endtag(self, tag):
        name = tag.lower()
        if name == "table":
            if self._depth == 1:
                self._current = None
            self._depth = max(0, self._depth - 1)
        elif name in ("td", "th"):
            if self._cell is not None and self._row is not None:
                self._row.append(_clean_cell("".join(self._cell),
                                             self.max_cell_chars))
            self._cell = None
        elif name == "tr":
            if self._row is not None and self._current is not None:
                self._current["rows"].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None and self._depth >= 1:
            self._cell.append(data)


def parse_html_tables(detail_html, max_tables=DEFAULT_MAX_TABLES,
                      max_rows=DEFAULT_MAX_ROWS, max_cells=DEFAULT_MAX_CELLS,
                      max_cell_chars=DEFAULT_MAX_CELL_CHARS):
    """Parse every outermost <table> into {headers, rows}.

    The first <tr> is the header row, the rest are data rows. Tables
    with no rows at all are dropped. Never raises on bad input.
    """
    if not isinstance(detail_html, str) or not detail_html.strip():
        return []
    parser = _TableParser(max_tables=max_tables, max_rows=max_rows,
                          max_cells=max_cells,
                          max_cell_chars=max_cell_chars)
    try:
        parser.feed(detail_html)
        parser.close()
    except Exception:
        return []
    tables = []
    for raw in parser.tables:
        rows = raw.get("rows", []) if isinstance(raw, dict) else []
        rows = [row for row in rows if isinstance(row, list)]
        if not rows:
            continue
        width = max(len(row) for row in rows)
        headers = list(rows[0]) + [""] * (width - len(rows[0]))
        data = [list(row) + [""] * (width - len(row)) for row in rows[1:]]
        tables.append({"headers": headers, "rows": data})
    return tables


def pick_largest_table(tables, min_rows=3):
    """Best table = most data rows with >= min_rows rows, else None."""
    best = None
    best_count = -1
    for table in tables or []:
        if not isinstance(table, dict):
            continue
        rows = table.get("rows")
        if not isinstance(rows, list):
            continue
        count = len(rows)
        if count >= min_rows and count > best_count:
            best, best_count = table, count
    return best


def detect_key_column(table):
    """Column index carrying the row codes (article-like values).

    Wins the column with the most code-like cells; tie/none falls back
    to the first column where >= 50% of rows are non-empty; final
    fallback is 0.
    """
    if not isinstance(table, dict):
        return 0
    headers = table.get("headers") or []
    rows = table.get("rows") or []
    if not rows:
        return 0
    width = max(len(headers), max((len(row) for row in rows), default=0))
    if width <= 0:
        return 0
    code_hits = [0] * width
    nonempty = [0] * width
    for row in rows:
        for col in range(width):
            cell = row[col] if col < len(row) else ""
            if isinstance(cell, str) and cell.strip():
                nonempty[col] += 1
                if is_code_like(cell):
                    code_hits[col] += 1
    best_col = max(range(width), key=lambda col: code_hits[col])
    if code_hits[best_col] > 0:
        return best_col
    total = len(rows)
    for col in range(width):
        if nonempty[col] * 2 >= total:
            return col
    return 0


def extract_child_ids(value):
    """Child element ids from a PROP[256] carrier value.

    Accepts the snapshot string form (comma/whitespace separated, as the
    userscript stores several URLs/ids) or a list; keeps digit-only
    tokens except "0" (never a real element id).
    """
    if isinstance(value, str):
        tokens = re.split(r"[\s,;]+", value)
    elif isinstance(value, (list, tuple)):
        tokens = list(value)
    else:
        return []
    ids = []
    for token in tokens:
        text = str(token).strip() if token is not None else ""
        if re.match(r"^\d+$", text) and text != "0":
            if text not in ids:
                ids.append(text)
    return ids
