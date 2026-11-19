"""Server-side series fill tests: table parsing, pairing, stamping.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402
import series_fill as sf  # noqa: E402
from validator import validate_fill_plan  # noqa: E402

PROFILE = {
    "fields": [
        {"name": "Size", "code": "PROP[31]",
         "value_type": "text", "examples": []},
        {"name": "Full description", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
    ],
}

TABLE_HTML = (
    '<table border="1" style="width: 100%;">'
    "<tbody>"
    "<tr><td><b>Code</b></td><td><b>Type</b></td>"
    "<td><b>Length, mm</b></td></tr>"
    "<tr><td>A1024</td><td>Widget 10-12&nbsp;(1/4&quot;)</td>"
    "<td>59</td></tr>"
    "<tr><td>B2048X</td><td>Widget 15-19 &amp; co</td><td>65</td></tr>"
    "<tr><td>C4096-7</td><td>Widget 20-25</td><td>71</td></tr>"
    "</tbody></table>"
)


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    profile_path = os.path.join(root, "drills.json")
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(PROFILE, f)
    monkeypatch.setattr(hx, "PROFILE_PATH", profile_path)
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    hx.ensure_dirs()
    return root


def parent_payload():
    return {"card_id": "500000", "fields": [
        {"label": "Name:", "field_id": "NAME", "type": "text",
         "options": None, "value": "Parent widget", "locked": True},
        {"label": "Modifications:", "field_id": "PROP[256][500000:256]",
         "type": "text", "options": None,
         "value": "500001, 500002, 500003", "locked": False,
         "note": 'linked/search (popup "..." button sibling)',
         "display_value": "Widget 10-12, Widget 15-19, Widget 20-25"},
        {"label": "Full description:", "field_id": "DETAIL_TEXT",
         "type": "textarea", "options": None, "value": TABLE_HTML,
         "locked": False},
        {"label": "Size:", "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False},
    ]}


def child_payload(card_id, article=""):
    return {"card_id": card_id, "fields": [
        {"label": "Name:", "field_id": "NAME", "type": "text",
         "options": None, "value": "Widget sample " + card_id,
         "locked": True},
        {"label": "Parent element:",
         "field_id": "PROP[14][%s:14]" % card_id,
         "type": "text", "options": None, "value": "500000",
         "locked": False,
         "note": 'linked/search (popup "..." button sibling)',
         "display_value": "Parent widget"},
        {"label": "Article:", "field_id": "PROP[104][n0]", "type": "text",
         "options": None, "value": article, "locked": True},
        {"label": "Size:", "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False},
        {"label": "Full description:", "field_id": "DETAIL_TEXT",
         "type": "textarea", "options": None,
         "value": "<p>reference body</p>" if card_id == "500001" else "",
         "locked": False},
    ]}


def drop_request(request_id, payload, stamp):
    hx.ensure_dirs()
    envelope = {"request_id": request_id, "received_at": stamp,
                "payload": payload}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return path


# ---- series_fill pure functions ----

def test_parse_generic_headers_rows_and_entities():
    tables = sf.parse_html_tables(TABLE_HTML)
    assert len(tables) == 1
    table = tables[0]
    assert table["headers"] == ["Code", "Type", "Length, mm"]
    assert len(table["rows"]) == 3
    assert table["rows"][0][0] == "A1024"
    # nbsp -> space, entities decoded, nested tags stripped
    assert table["rows"][0][1] == 'Widget 10-12 (1/4")'
    assert table["rows"][1][1] == "Widget 15-19 & co"


def test_parse_empty_and_bad_input():
    assert sf.parse_html_tables("") == []
    assert sf.parse_html_tables(None) == []
    assert sf.parse_html_tables("<p>no tables here</p>") == []
    assert sf.parse_html_tables("<table></table>") == []


def test_pick_largest_table_and_min_rows():
    small = {"headers": ["A"], "rows": [["1"], ["2"]]}
    big = {"headers": ["A"], "rows": [["1"], ["2"], ["3"], ["4"]]}
    assert sf.pick_largest_table([small, big]) is big
    assert sf.pick_largest_table([small, big], min_rows=5) is None
    assert sf.pick_largest_table([], min_rows=3) is None


def test_detect_key_column_article_wins_over_sizes():
    table = {"headers": ["Code", "Length", "Note"],
             "rows": [["A1024", "59", "x"],
                      ["B2048X", "65", "y"],
                      ["C4096-7", "71", "z"]]}
    assert sf.detect_key_column(table) == 0


def test_detect_key_column_falls_back_to_first_nonempty():
    table = {"headers": ["Color", "Note"],
             "rows": [["red", ""], ["blue", ""], ["green", ""]]}
    assert sf.detect_key_column(table) == 0
    assert sf.detect_key_column({}) == 0
    assert sf.detect_key_column({"headers": [], "rows": []}) == 0


def test_extract_child_ids_parsing():
    assert sf.extract_child_ids("305788, 332031 332032") == \
        ["305788", "332031", "332032"]
    assert sf.extract_child_ids("500001\n500002;500003") == \
        ["500001", "500002", "500003"]
    assert sf.extract_child_ids("0") == []
    assert sf.extract_child_ids("abc 12x , 77") == ["77"]
    assert sf.extract_child_ids(["500001", "500001", "nope"]) == ["500001"]
    assert sf.extract_child_ids(None) == []
    assert sf.extract_child_ids(42) == []


def test_code_like_port_matches_userscript_semantics():
    assert sf.is_code_like("534133") is True
    assert sf.is_code_like("512 12") is True  # whitespace stripped first
    assert sf.is_code_like("TR200-220M12HDR41") is True
    assert sf.is_code_like("M8") is False  # too short
    assert sf.is_code_like("no-digits-here") is False


FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


def load_fixture(name):
    with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as f:
        return f.read()


def test_parse_two_level_merged_header_slings_shape():
    tables = sf.parse_html_tables(
        load_fixture("slings-two-level-header.html"))
    assert len(tables) == 1
    table = tables[0]
    assert table["headers"] == [
        "Load, t — Straight (1 t)",
        "Load, t — Choker (0,8 t)",
        "Load, t — Basket (2 t)",
        "Length L, m",
        "Rope dia, mm — GOST A",
        "Rope dia, mm — GOST B",
        "Rope dia, mm — GOST C",
        "Loop, mm",
    ]
    # The second header row is structure, not data: 18 rows, not 19.
    assert len(table["rows"]) == 18
    assert table["rows"][0][0] == "0,25"
    assert table["rows"][-1][0] == "20,0"
    assert all(len(row) >= 8 for row in table["rows"])
    # Generic load column: not code-like, first >= 50% non-empty.
    assert sf.detect_key_column(table) == 0


def test_parse_single_header_mid_table_subheader_skipped():
    html = (
        "<table><tbody>"
        "<tr><th>Code</th><th>Size</th></tr>"
        "<tr><td>A1024</td><td>10</td></tr>"
        '<tr><th colspan="2">Group B</th></tr>'
        '<tr><td>B2048X</td><td colspan="2">20</td></tr>'
        "</tbody></table>"
    )
    tables = sf.parse_html_tables(html)
    assert len(tables) == 1
    table = tables[0]
    assert table["headers"] == ["Code", "Size"]
    assert [row[0] for row in table["rows"]] == ["A1024", "B2048X"]
    # Data colspan repeats the cell text under the expanded header.
    assert table["rows"][1][1] == "20" and table["rows"][1][2] == "20"
    assert sf.detect_key_column(table) == 0


def test_parse_header_dedup_and_blank_fallback():
    html = (
        "<table><tbody>"
        "<tr><th>Code</th><th>Code</th><th></th></tr>"
        "<tr><td>A1024</td><td>x</td><td>y</td></tr>"
        "<tr><td>B2048X</td><td>x</td><td>y</td></tr>"
        "<tr><td>C4096-7</td><td>x</td><td>y</td></tr>"
        "</tbody></table>"
    )
    table = sf.parse_html_tables(html)[0]
    assert table["headers"] == ["Code", "Code (2)", "Колонка 3"]
    assert len(table["rows"]) == 3


_FILLDRAFT_CANDIDATES = (
    hx.COMPOSE_PROMPT_PATH,
    "/app/.opencode/agents/filldraft.md",
    os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))),
        ".opencode", "agents", "filldraft.md"),
)


def read_filldraft():
    for path in _FILLDRAFT_CANDIDATES:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return handle.read()
        except OSError:
            continue
    raise AssertionError("filldraft.md not found in any known location")


def test_filldraft_series_mod_table_rule():
    text = re.sub(r"\s+", " ", read_filldraft())
    assert "keeps the REFERENCE card's table structure" in text
    assert "Match the series row by the NAME's numbers " \
        "against the series key" in text


# ---- executor pairing ----

def test_parent_stores_series_state(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    state = hx.store_parent_series(parent_payload(), "rid-parent")
    assert state is not None
    assert state["parent_id"] == "500000"
    assert state["key_col"] == 0
    assert [c["id"] for c in state["children"]] == \
        ["500001", "500002", "500003"]
    assert state["children"][1]["name"] == "Widget 15-19"
    assert len(state["table"]["rows"]) == 3
    path = os.path.join(hx.SERIES_DIR, "500000.json")
    assert os.path.isfile(path)


def test_parent_without_children_or_table_stores_nothing(monkeypatch,
                                                         tmp_path):
    use_dirs(monkeypatch, tmp_path)
    payload = parent_payload()
    for field in payload["fields"]:
        if field["field_id"].startswith("PROP[256]"):
            field["value"] = "500001"  # only one id: not a series parent
    assert hx.store_parent_series(payload, "rid-solo") is None
    payload2 = parent_payload()
    for field in payload2["fields"]:
        if field["field_id"] == "DETAIL_TEXT":
            field["value"] = "<p>no table here</p>"
    assert hx.store_parent_series(payload2, "rid-notable") is None
    try:
        assert os.listdir(hx.SERIES_DIR) == []
    except FileNotFoundError:
        pass  # lazy series dir: never created, nothing stored


def test_match_series_row_paths(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    state = hx.store_parent_series(parent_payload(), "rid-parent")
    # (1) index of the card in the children ID list
    assert hx.match_series_row(state, {"card_id": "500002",
                                       "fields": []}) == 1
    # (2) name-token match (child name carries a size token); the card
    # sits past the row range so the index path cannot fire first.
    state2 = dict(state)
    state2["children"] = [{"id": "111111", "name": "Widget 10-12"},
                          {"id": "222222", "name": "Widget 15-19"},
                          {"id": "333333", "name": "Widget 20-25"},
                          {"id": "444444", "name": "Widget 30-35"},
                          {"id": "999999", "name": "Widget 15-19"}]
    assert hx.match_series_row(state2, {"card_id": "999999",
                                        "fields": []}) == 1
    # (3) article/code match against the key column
    art = {"card_id": "888888", "fields": [
        {"label": "Артикул:", "field_id": "PROP[104][n0]",
         "type": "text", "options": None, "value": "B2048X",
         "locked": True}]}
    assert hx.match_series_row(state, art) == 1
    # no match at all
    assert hx.match_series_row(state, {"card_id": "777777",
                                       "fields": []}) is None


def test_full_flow_parent_reference_target(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    drop_request("500000-p", parent_payload(), "2026-01-01T00:00:00+00:00")
    drop_request("500001-r", child_payload("500001"),
                 "2026-01-02T00:00:00+00:00")
    drop_request("500002-t", child_payload("500002"),
                 "2026-01-03T00:00:00+00:00")
    seen_docs = []
    calls = []

    def runner(prompt_file):
        calls.append(1)
        with open(prompt_file, encoding="utf-8") as f:
            seen_docs.append(json.load(f))
        return True, json.dumps({
            "500000-p": [
                {"field_id": "PROP[31][n0]", "value": "10-12",
                 "source_url": ["https://maker.example/spec"],
                 "confidence": 0.9, "needs_manual_review": False}],
            "500002-t": [
                {"field_id": "PROP[31][n0]", "value": "15-19",
                 "confidence": 0.8, "needs_manual_review": False}],
        }), ""

    summary = hx.run_once(runner=runner)
    # Reference classified WITHOUT any agent run: one batch (parent +
    # target), reference done via the skip path.
    assert len(calls) == 1
    assert summary["pending"] == 3 and summary["done"] == 3
    assert summary["errors"] == 0
    ref_status = hx.read_status("500001-r")
    assert ref_status["state"] == "done"
    assert ref_status["result"] is None
    assert ref_status["invocations"] == 0
    assert "reference" in (ref_status.get("note") or "")
    assert not os.path.isfile(os.path.join(hx.RESULT_DIR,
                                           "500001-r.json"))
    # Reference sample persisted in the series file.
    with open(os.path.join(hx.SERIES_DIR, "500000.json"),
              encoding="utf-8") as f:
        state = json.load(f)
    assert state["reference"]["card_id"] == "500001"
    assert state["reference"]["identity"]["name"] == \
        "Widget sample 500001"
    # Batch injection: parent plain, target carries the series block.
    entries = {entry["request_id"]: entry
               for entry in seen_docs[0]["batch"]}
    assert set(entries) == {"500000-p", "500002-t"}
    assert "series" not in entries["500000-p"]
    assert "series_instruction" not in entries["500000-p"]
    target = entries["500002-t"]
    assert target["series"]["parent_id"] == "500000"
    assert target["series"]["matched_row_index"] == 1
    assert target["series"]["matched_row"]["Code"] == "B2048X"
    assert target["series"]["all_headers"] == \
        ["Code", "Type", "Length, mm"]
    assert target["series"]["key_col_label"] == "Code"
    assert target["series"]["reference"]["NAME"] == \
        "Widget sample 500001"
    assert "reference body" in \
        target["series"]["reference"]["DETAIL_TEXT"]
    assert "BY ANALOGY" in target["series_instruction"]
    # Stamping: the sourceless target item passes thanks to the stamp.
    with open(os.path.join(hx.RESULT_DIR, "500002-t.json"),
              encoding="utf-8") as f:
        result = json.load(f)
    item = result["fill_plan"]["items"][0]
    assert item["series_transferred"] is True
    assert item["needs_manual_review"] is False
    assert result["validation"]["forced_review"] == []


def test_unmatched_target_gets_full_table(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    state = hx.store_parent_series(parent_payload(), "rid-parent")
    profile = PROFILE
    hx.store_series_reference(state, child_payload("500001"), "500001-r",
                              profile, "drills")
    block = hx.build_series_block(state, {"card_id": "777777",
                                          "fields": []})
    assert block["matched_row_index"] is None
    assert block["matched_row"] is None
    assert len(block["table"]) == 3
    assert block["table"][0]["Code"] == "A1024"


def test_non_series_card_has_no_series_key_and_no_stamp(monkeypatch,
                                                        tmp_path):
    use_dirs(monkeypatch, tmp_path)
    seen = {}

    def runner(prompt_file):
        with open(prompt_file, encoding="utf-8") as f:
            seen["doc"] = json.load(f)
        return True, json.dumps({"rid-plain": [
            {"field_id": "PROP[31][n0]", "value": "13,8",
             "confidence": 0.9, "needs_manual_review": False}]}), ""

    payload = {"card_id": "900001", "fields": [
        {"label": "Size:", "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False}]}
    outcomes = hx.process_batch([{"request_id": "rid-plain",
                                  "payload": payload}],
                                PROFILE, runner=runner)
    assert outcomes["rid-plain"]["ok"] is True
    entry = seen["doc"]["batch"][0]
    assert set(entry.keys()) == {"request_id", "card_id",
                                 "identity", "fields"}
    with open(os.path.join(hx.RESULT_DIR, "rid-plain.json"),
              encoding="utf-8") as f:
        result = json.load(f)
    item = result["fill_plan"]["items"][0]
    assert "series_transferred" not in item
    assert item["needs_manual_review"] is True  # missing_source, unstamped
    forced = result["validation"]["forced_review"]
    assert forced[0]["reasons"] == ["missing_source"]


# ---- validator series rule ----

SNAPSHOT = {
    "card_id": "900001",
    "fields": [
        {"label": "Size:", "field_id": "PROP[31][n0]",
         "type": "text", "options": None, "value": "", "locked": False},
        {"label": "Units", "field_id": "PROP[33][n0]",
         "type": "select",
         "options": [{"value": "12", "text": "pcs"}],
         "value": "", "locked": False},
    ],
}


def test_validator_stamped_item_without_source_passes():
    item = {"field_id": "PROP[31][n0]", "value": "15-19",
            "confidence": 0.8, "needs_manual_review": False,
            "series_transferred": True}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, None)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_validator_unstamped_item_without_source_still_flagged():
    item = {"field_id": "PROP[31][n0]", "value": "15-19",
            "confidence": 0.8, "needs_manual_review": False}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, None)
    assert result["items"][0]["needs_manual_review"] is True
    assert result["forced_review"][0]["reasons"] == ["missing_source"]


def test_validator_select_rule_still_applies_to_stamped():
    item = {"field_id": "PROP[33][n0]", "value": "box",
            "confidence": 0.8, "needs_manual_review": False,
            "series_transferred": True}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, None)
    assert result["items"][0]["needs_manual_review"] is True
    reasons = result["forced_review"][0]["reasons"]
    assert "select_value_not_in_options" in reasons
    assert "missing_source" not in reasons
