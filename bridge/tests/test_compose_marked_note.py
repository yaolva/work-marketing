"""Compose marked-note guarantee tests (owner plate-exclusion note).

The owner's standard template note must survive as a standalone
<p class="marked"> block after the intro <p>s and before the first
<h2> (the exemplar position) — never folded into an intro paragraph.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402

INTRO_1 = ('<p style="text-align: justify;">'
           'Расточная державка — инструмент для растачивания.</p>')
INTRO_2 = ('<p style="text-align: justify;">'
           'Гнезда соответствуют ГОСТ 19042-80.</p>')
SIZES_H2 = '<h2 style="text-align: justify;">Размеры</h2>'
TABLE = ('<table border="1" cellpadding="1" cellspacing="1" '
         'style="width: 100%;"><tr><td>Диаметр, мм</td><td>8</td></tr>'
         '</table>')
PLACEHOLDER = '<p style="text-align: center;"></p>'

STANDARD_TEXT = ("Сменные твердосплавные пластины (СМП) в комплект поставки "
                 "не входят и подбираются отдельно в соответствии с "
                 "обрабатываемым материалом, геометрией стружколома и "
                 "режимами резания.")

# Committed-exemplar shape: a marked block WITHOUT the plate sentence
# (series-specific right-hand execution note) plus an unmarked plate
# paragraph. The post-process must inject the house-standard plate note
# and must NOT inject the series-specific block.
EXEMPLAR_R_NOTE = (
    '<p style="text-align: justify;">Токарные резцы серии SCLCR.</p>'
    '<p style="text-align: justify;">Обратите внимание: пластины '
    'не входят в базовый комплект.</p>'
    '<p style="text-align: justify;" class="marked">Данная линейка '
    'представлена строго в правом конструктивном исполнении (R).</p>'
    '<h2 style="text-align: justify;">Размеры</h2>'
)

# Exemplar carrying its own plate marked block (custom wording): that
# verbatim block wins over the house standard.
EXEMPLAR_PLATE_VARIANT = (
    '<p style="text-align: justify;">Токарные резцы серии SCLCR.</p>'
    '<p style="text-align: justify;" class="marked">Пластины в комплект '
    'поставки не входят, подбираются отдельно под материал.</p>'
    '<h2 style="text-align: justify;">Размеры</h2>'
)

EXEMPLAR_NO_MARKED = (
    '<p style="text-align: justify;">Токарные резцы серии SCLCR.</p>'
    '<h2 style="text-align: justify;">Размеры</h2>'
)

DETAIL_NO_NOTE = INTRO_1 + INTRO_2 + SIZES_H2 + TABLE


def use_exemplar_dir(monkeypatch, tmp_path, files):
    """Tmp exemplar dir {slug.html: content}; category resolves here."""
    root = str(tmp_path)
    exdir = os.path.join(root, "exemplars")
    os.makedirs(exdir, exist_ok=True)
    for name, content in files.items():
        with open(os.path.join(exdir, name), "w",
                   encoding="utf-8") as f:
            f.write(content)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    return exdir


def test_injects_standard_note_at_exemplar_position(monkeypatch, tmp_path):
    """(a) missing marked note: verbatim block with class, intro->note->h2."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    out = hx.ensure_marked_note(DETAIL_NO_NOTE, "turning-tools")
    assert out.count(hx.MARKED_PLATE_NOTE_HTML) == 1
    assert 'class="marked"' in out
    assert STANDARD_TEXT in out
    # Exemplar position: after the last intro </p>, before first <h2>.
    assert out.index(INTRO_2) < out.index(STANDARD_TEXT) \
        < out.index(SIZES_H2)
    # Series-specific R-note must NOT leak into this series.
    assert "правом конструктивном исполнении" not in out
    # Untouched otherwise.
    assert out.startswith(INTRO_1 + INTRO_2)
    assert out.endswith(SIZES_H2 + TABLE)


def test_exemplar_plate_block_preferred_verbatim(monkeypatch, tmp_path):
    """Exemplar's own plate marked block wins verbatim over the standard."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_PLATE_VARIANT})
    out = hx.ensure_marked_note(DETAIL_NO_NOTE, "turning-tools")
    assert "Пластины в комплект поставки не входят" in out
    assert out.count("marked") == 1
    assert STANDARD_TEXT not in out


def test_already_present_no_duplication(monkeypatch, tmp_path):
    """(b) verbatim note already there: byte-identical, no second copy."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    value = INTRO_1 + hx.MARKED_PLATE_NOTE_HTML + INTRO_2 + SIZES_H2 + TABLE
    assert hx.ensure_marked_note(value, "turning-tools") == value
    assert value.count("marked") == 1


def test_whitespace_variant_no_duplication(monkeypatch, tmp_path):
    """Same sentence with different inner whitespace: no duplication."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    variant = ('<p style="text-align: justify;" class="marked">\n\t '
                + STANDARD_TEXT.replace(" ", "  ")
                + '\n</p>')
    value = INTRO_1 + variant + INTRO_2 + SIZES_H2 + TABLE
    assert hx.ensure_marked_note(value, "turning-tools") == value


def test_folded_paraphrase_does_not_suppress(monkeypatch, tmp_path):
    """Paraphrase folded into an intro <p> still triggers the injection."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    folded = ('<p style="text-align: justify;">Обратите внимание: сменная '
              'пластина не входит в комплект поставки и подбирается '
              'отдельно.</p>')
    value = INTRO_1 + folded + SIZES_H2 + TABLE
    out = hx.ensure_marked_note(value, "turning-tools")
    assert out.count(hx.MARKED_PLATE_NOTE_HTML) == 1


def test_exemplar_without_marked_note_no_injection(monkeypatch, tmp_path):
    """(d) exemplar has no marked block at all: value unchanged."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_NO_MARKED})
    assert hx.ensure_marked_note(DETAIL_NO_NOTE, "turning-tools") \
        == DETAIL_NO_NOTE


def test_missing_exemplar_dir_skips_silently(monkeypatch, tmp_path):
    """No exemplar file for the category: unchanged, never raises."""
    use_exemplar_dir(monkeypatch, tmp_path, {})
    assert hx.ensure_marked_note(DETAIL_NO_NOTE, "turning-tools") \
        == DETAIL_NO_NOTE
    assert hx.ensure_marked_note(None, "turning-tools") is None
    assert hx.ensure_marked_note("", "turning-tools") == ""
    assert hx.ensure_marked_note(123, "turning-tools") == 123


def test_no_h2_inserts_before_table(monkeypatch, tmp_path):
    """Degenerate compose (intro + table, no h2): note lands pre-table."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    value = INTRO_1 + INTRO_2 + TABLE
    out = hx.ensure_marked_note(value, "turning-tools")
    assert out == INTRO_1 + INTRO_2 + hx.MARKED_PLATE_NOTE_HTML + TABLE


def test_both_fixes_in_one_pass(monkeypatch, tmp_path):
    """(c) one post-process call: marked note AND drawing placeholder."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    items = [
        {"field_id": "DETAIL_TEXT", "label": "Полное описание",
         "value": DETAIL_NO_NOTE,
         "source_url": ["https://maker.example/p1"], "confidence": 0.9,
         "needs_manual_review": False},
        {"field_id": "PROP[468]", "label": "Особенности",
         "value": "<ul><li>Применяется для токарных работ</li></ul>",
         "source_url": ["https://maker.example/p2"], "confidence": 0.8,
         "needs_manual_review": False},
    ]
    hx.apply_compose_post_process(items, "turning-tools")
    detail = items[0]["value"]
    assert detail.count(hx.MARKED_PLATE_NOTE_HTML) == 1
    assert detail.count(PLACEHOLDER) == 1
    assert PLACEHOLDER + "<table" in detail
    assert detail.index(STANDARD_TEXT) < detail.index(SIZES_H2) \
        < detail.index(PLACEHOLDER)
    # Second pass is a fixed point.
    hx.apply_compose_post_process(items, "turning-tools")
    assert items[0]["value"] == detail
    # Non-DETAIL_TEXT entry untouched.
    assert items[1]["value"] == \
        "<ul><li>Применяется для токарных работ</li></ul>"


def test_non_detail_text_with_table_untouched(monkeypatch, tmp_path):
    """(e) non-DETAIL_TEXT values never gain the note or placeholder."""
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    items = [{"field_id": "DETAIL_TEXT", "value": None},
             {"field_id": "DETAIL_TEXT", "value": 123},
             {"field_id": "PROP[468]", "value": INTRO_1 + TABLE}]
    hx.apply_compose_post_process(items, "turning-tools")
    assert items[0]["value"] is None
    assert items[1]["value"] == 123
    assert items[2]["value"] == INTRO_1 + TABLE
    assert hx.apply_compose_post_process("nope",
                                         "turning-tools") == "nope"


def _use_run_dirs(monkeypatch, tmp_path):
    """Minimal run_once dirs resolving category to turning-tools."""
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    monkeypatch.setattr(hx, "CATEGORY", "turning-tools")
    profile = {"fields": [
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
    ]}
    with open(os.path.join(root, "turning-tools.json"), "w",
               encoding="utf-8") as f:
        json.dump(profile, f)
    with open(os.path.join(root, "registry.json"), "w",
               encoding="utf-8") as f:
        json.dump({}, f)
    prompt_path = os.path.join(root, "filldraft.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write("compose prompt v1\n")
    monkeypatch.setattr(hx, "COMPOSE_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(hx, "fetch_compose_attachments",
                        lambda urls, request_id, work_parent=None: {
                            "request_id": request_id, "pages": [],
                            "manifest": None, "work_dir": None})
    hx.ensure_dirs()


def _drop_request(payload):
    rid = payload["request_id"]
    path = os.path.join(hx.REQUEST_DIR, rid + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"request_id": rid, "received_at": "2026-01-01T00:00:00",
                   "payload": payload}, f)


def _compose_payload(card_id):
    return {
        "card_id": card_id,
        "fields": [
            {"label": "Полное описание", "field_id": "DETAIL_TEXT",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
        ],
        "owner_source_urls": ["https://maker.example/p1"],
        "owner_compose_parent": True,
    }


def test_fresh_compose_path_injects_note_and_placeholder(monkeypatch,
                                                         tmp_path):
    """Fresh compose (agent run): served plan gains note + placeholder."""
    _use_run_dirs(monkeypatch, tmp_path)
    use_exemplar_dir(monkeypatch, tmp_path,
                     {"turning-tools.html": EXEMPLAR_R_NOTE})
    rid = "910300-newhash"
    _drop_request({"request_id": rid, **_compose_payload("910300")})

    def runner(_prompt_file):
        return True, json.dumps({rid: [
            {"field_id": "DETAIL_TEXT", "label": "Полное описание",
             "value": DETAIL_NO_NOTE,
             "source_url": ["https://maker.example/p1"],
             "confidence": 0.9, "needs_manual_review": False},
        ]}), ""

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    value = result["fill_plan"]["items"][0]["value"]
    assert value.count(hx.MARKED_PLATE_NOTE_HTML) == 1
    assert value.count(PLACEHOLDER) == 1
    assert result["category"] == "turning-tools"
