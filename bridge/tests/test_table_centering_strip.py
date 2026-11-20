"""Table-cell centering strip tests (owner plain-cell rule, 2026-11-20).

Sizes/characteristics tables inside composed DETAIL_TEXT must use PLAIN
<td> cells — strip_table_cell_centering (bridge/host_executor.py) removes
text-align:center declarations and align="center" attributes from
<td>/<th> opening tags INSIDE <table> subtrees only. Alignment outside
tables (centered drawing-placeholder <p>, centered <h2> styles) stays.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402


PROFILE = {
    "fields": [
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
        {"name": "Особенности", "code": "PROP[468]",
         "value_type": "html_text", "examples": []},
    ],
}

URLS = ["https://maker.example/p1", "https://maker.example/p2"]

TABLE_OPEN = ('<table border="1" cellpadding="1" cellspacing="1" '
              'style="width: 100%;">')
PLACEHOLDER = '<p style="text-align: center;"></p>'
INTRO = ('<p style="text-align: justify;">'
         'Строп канатный — грузозахватное приспособление.</p>')
SIZES_H2 = '<h2 style="text-align: justify;">Размеры</h2>'


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    empty_exemplars = os.path.join(root, "exemplars-empty")
    os.makedirs(empty_exemplars, exist_ok=True)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", empty_exemplars)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    prompt_path = os.path.join(root, "filldraft.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write("compose prompt v1\n")
    monkeypatch.setattr(hx, "COMPOSE_PROMPT_PATH", prompt_path)
    for slug in ("drills", "turning-tools"):
        with open(os.path.join(root, slug + ".json"), "w",
                   encoding="utf-8") as f:
            json.dump(PROFILE, f)
    with open(os.path.join(root, "registry.json"), "w",
               encoding="utf-8") as f:
        json.dump({}, f)
    monkeypatch.setattr(hx, "fetch_compose_attachments",
                        lambda urls, request_id, work_parent=None: {
                            "request_id": request_id, "pages": [],
                            "manifest": None, "work_dir": None})
    hx.ensure_dirs()


def drop_request(request_id, payload):
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"request_id": request_id,
                   "received_at": "2026-01-01T00:00:00",
                   "payload": payload}, f)


def snapshot(card_id, urls):
    return {
        "card_id": card_id,
        "fields": [
            {"label": "Полное описание", "field_id": "DETAIL_TEXT",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
            {"label": "Особенности", "field_id": "PROP[468][n0]",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
        ],
        "owner_source_urls": list(urls),
        "owner_compose_parent": True,
    }


def centered_table():
    return (TABLE_OPEN +
            '<tr><th style="text-align: center;">Обозначение</th>'
            '<th style="text-align:center">Грузоподъемность, т</th></tr>'
            '<tr><td style="text-align: center;" align="center">СКП-1,0</td>'
            '<td align="center">1,0</td></tr>'
            '<tr><td style="TEXT-ALIGN: CENTER">СКП-2,0</td>'
            "<td align='center'>2,0</td></tr>"
            '<tr><td style="color: red; text-align: center;">СКП-3,0</td>'
            '<td style="text-align:center; font-weight: bold;">3,0</td></tr>'
            '</table>')


def plain_table():
    return (TABLE_OPEN +
            '<tr><th>Обозначение</th>'
            '<th>Грузоподъемность, т</th></tr>'
            '<tr><td>СКП-1,0</td><td>1,0</td></tr>'
            '<tr><td>СКП-2,0</td><td>2,0</td></tr>'
            '<tr><td style="color: red">СКП-3,0</td>'
            '<td style="font-weight: bold">3,0</td></tr>'
            '</table>')


# ---- pure-function unit tests ----

def test_centered_cells_cleaned():
    out = hx.strip_table_cell_centering(centered_table())
    assert out == plain_table()
    assert "text-align" not in out.replace('style="width: 100%;"', "")
    assert "align=" not in out


def test_align_variants_cleaned():
    value = ('<table><tr><td ALIGN="CENTER">a</td>'
             "<td align='Center'>b</td>"
             '<td align=center>c</td>'
             '<td align="left">d</td>'
             '<td valign="middle">e</td></tr></table>')
    out = hx.strip_table_cell_centering(value)
    assert out == ('<table><tr><td>a</td><td>b</td><td>c</td>'
                   '<td align="left">d</td>'
                   '<td valign="middle">e</td></tr></table>')


def test_style_variants_cleaned():
    value = ("<table><tr>"
             "<td style='text-align:center'>a</td>"
             '<td style="TEXT-ALIGN : CENTER ;">b</td>'
             '<td style="width: 50%; text-align: center">c</td>'
             '<td style="">d</td>'
             "</tr></table>")
    out = hx.strip_table_cell_centering(value)
    assert out == ("<table><tr>"
                   "<td>a</td>"
                   "<td>b</td>"
                   '<td style="width: 50%">c</td>'
                   '<td style="">d</td>'
                   "</tr></table>")


def test_non_table_content_untouched():
    value = (INTRO + SIZES_H2 + PLACEHOLDER
             + '<div style="text-align: center;">схема</div>')
    assert hx.strip_table_cell_centering(value) == value
    assert hx.strip_table_cell_centering("plain text") == "plain text"


def test_placeholder_before_table_survives():
    value = INTRO + SIZES_H2 + PLACEHOLDER + centered_table()
    out = hx.strip_table_cell_centering(value)
    assert out == INTRO + SIZES_H2 + PLACEHOLDER + plain_table()
    assert out.count(PLACEHOLDER) == 1


def test_h2_justify_inside_table_kept():
    # Only CENTERING is stripped; other alignment forms stay verbatim.
    value = ('<table><tr><td style="text-align: justify;">a</td>'
             '<td style="text-align: right;">b</td></tr></table>')
    assert hx.strip_table_cell_centering(value) == value


def test_idempotent_second_pass():
    once = hx.strip_table_cell_centering(INTRO + PLACEHOLDER
                                         + centered_table())
    assert hx.strip_table_cell_centering(once) == once


def test_non_string_passthrough():
    assert hx.strip_table_cell_centering(None) is None
    assert hx.strip_table_cell_centering(123) == 123
    assert hx.strip_table_cell_centering("") == ""


def test_multiple_and_nested_and_unclosed_tables():
    two = centered_table() + "<p>x</p>" + centered_table()
    out = hx.strip_table_cell_centering(two)
    assert out == plain_table() + "<p>x</p>" + plain_table()
    nested = ('<table><tr><td style="text-align: center;">'
              '<table><tr><td align="center">in</td></tr></table>'
              '</td></tr></table>')
    assert hx.strip_table_cell_centering(nested) == (
        '<table><tr><td>'
        '<table><tr><td>in</td></tr></table>'
        '</td></tr></table>')
    unclosed = '<p>lead</p><table><tr><td align="center">a</td>'
    assert hx.strip_table_cell_centering(unclosed) == (
        '<p>lead</p><table><tr><td>a</td>')


def test_uppercase_table_tags():
    value = ('<TABLE><TR><TD STYLE="text-align: center;">a</TD></TR></TABLE>')
    out = hx.strip_table_cell_centering(value)
    assert out == '<TABLE><TR><TD>a</TD></TR></TABLE>'


# ---- post-process wiring: fresh compose + cache-revalidate paths ----

def healthy_centered_items():
    body = ("<p>Intro paragraph. " + "Текст. " * 400 + "</p>"
            '<p class="marked">Обратите внимание: соблюдайте режимы.</p>'
            "<h2>Преимущества</h2><ul><li>Прочность.</li></ul>"
            "<h2>Сферы применения</h2><ul><li>Машиностроение.</li></ul>"
            "<h2>Размеры</h2>" + centered_table())
    assert len(body) > 1500

    def item(field_id, value):
        return {"field_id": field_id, "label": field_id, "value": value,
                "source_url": ["https://maker.example/p1"],
                "confidence": 0.9, "needs_manual_review": False}

    return [item("DETAIL_TEXT", body),
            item("PROP[468][n0]",
                 "<ul><li>Применяется для такелажных работ</li></ul>"),
            item("IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
                 "Строп канатный купить в Москве"),
            item("PROP[506][n0]", "a, b, c, d, e")]


def detail_of(result):
    by_id = {item["field_id"]: item
             for item in result["fill_plan"]["items"]}
    assert "DETAIL_TEXT" in by_id
    return by_id["DETAIL_TEXT"]["value"]


def test_fresh_compose_path_strips_cells(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    card_id = "900300"
    new_rid = card_id + "-newhash5678"
    drop_request(new_rid, snapshot(card_id, URLS))

    def runner(_prompt_file):
        return True, json.dumps({new_rid: healthy_centered_items()}), ""

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
               encoding="utf-8") as f:
        result = json.load(f)
    value = detail_of(result)
    assert "text-align: center" not in value.replace(PLACEHOLDER, "")
    assert "text-align:center" not in value
    assert "align=" not in value.replace('cellpadding="1"', "").replace(
        'cellspacing="1"', "")
    # Placeholder still injected exactly once before the table.
    assert value.count(PLACEHOLDER) == 1
    assert PLACEHOLDER + "<table" in value


def test_revalidate_path_strips_cells(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    card_id = "900301"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(card_id, URLS))
    stored = {
        "request_id": old_rid,
        "card_id": card_id,
        "category": "drills",
        "produced_at": "2026-01-01T00:00:00+00:00",
        "agent": "filldraft",
        "model": "session-default",
        "attempts": 1,
        "fill_plan": {"items": []},
        "brand_ids_attached": 0,
        "validation": {"stripped_locked": [], "dropped": [],
                       "forced_review": []},
        "agent_items_raw": healthy_centered_items(),
        "prompt_fingerprint": hx.compose_prompt_fingerprint(),
    }
    with open(os.path.join(hx.RESULT_DIR, old_rid + ".json"), "w",
               encoding="utf-8") as f:
        json.dump(stored, f)
    drop_request(new_rid, snapshot(card_id, URLS))

    def runner(_prompt_file):
        raise AssertionError("agent must not run on compose re-send")

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["invocations"] == 0
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
               encoding="utf-8") as f:
        result = json.load(f)
    value = detail_of(result)
    assert "text-align: center" not in value.replace(PLACEHOLDER, "")
    assert "text-align:center" not in value
    assert "align=" not in value.replace('cellpadding="1"', "").replace(
        'cellspacing="1"', "")
    assert value.count(PLACEHOLDER) == 1
