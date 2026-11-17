"""Compose sanity-gate tests: degenerate model output triggers the in-run retry.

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
        {"name": "META TITLE", "code": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
         "value_type": "text", "examples": []},
        {"name": "META KEYWORDS", "code": "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
         "value_type": "text", "examples": []},
        {"name": "META DESCRIPTION", "code": "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
         "value_type": "text", "examples": []},
        {"name": "Ключевики", "code": "PROP[506]",
         "value_type": "text", "examples": []},
    ],
}


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    # Empty exemplar dir (pins the no-attach path; the gate and
    # the validator no longer read exemplars at all).
    empty_exemplars = os.path.join(root, "exemplars-empty")
    os.makedirs(empty_exemplars, exist_ok=True)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", empty_exemplars)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    monkeypatch.setattr(hx, "DOCS_DIR", os.path.join(root, "docs"))
    hx.ensure_dirs()
    return root


def compose_snapshot(card_id="900010"):
    return {"card_id": card_id,
            "owner_compose_parent": True,
            "fields": [
                {"label": "Полное описание", "field_id": "DETAIL_TEXT",
                 "type": "textarea", "options": None, "value": "",
                 "locked": False},
                {"label": "Особенности", "field_id": "PROP[468][n0]",
                 "type": "textarea", "options": None, "value": "",
                 "locked": False},
                {"label": "Шаблон META TITLE",
                 "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
                 "type": "textarea", "options": None, "value": "",
                 "locked": False},
                {"label": "Шаблон META KEYWORDS",
                 "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
                 "type": "textarea", "options": None, "value": "",
                 "locked": False},
                {"label": "Шаблон META DESCRIPTION",
                 "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
                 "type": "textarea", "options": None, "value": "",
                 "locked": False},
                {"label": "Ключевики", "field_id": "PROP[506][n0]",
                 "type": "text", "options": None, "value": "",
                 "locked": False},
            ]}


def plain_snapshot():
    return {"card_id": "900011", "fields": [
        {"label": "Диаметр (мм)", "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False},
    ]}


def item(field_id, value):
    return {"field_id": field_id, "label": field_id, "value": value,
            "source_url": ["https://maker.example/p1"], "confidence": 0.9,
            "needs_manual_review": False}


def degenerate_items():
    # The observed degenerate shape: 1 item, short DETAIL_TEXT, both
    # mandatory sections missing.
    return [item("DETAIL_TEXT",
                "<p>Короткое обрезанное описание без нужных разделов.</p>")]


def healthy_items():
    body = ("<p>Вводный абзац в стиле exemplara. " + "Текст. " * 400 + "</p>"
            '<p class="marked">Обратите внимание: соблюдайте режимы.</p>'
            '<h2 style="text-align: justify;">Преимущества</h2>'
            "<ul><li>Прочность.</li><li>Точность.</li></ul>"
            '<h2 style="text-align: justify;">Сферы применения</h2>'
            "<ul><li>Машиностроение.</li><li>Ремонт.</li></ul>"
            '<h2 style="text-align: justify;">Размеры</h2>'
            '<table border="1"><tr><td>8</td></tr></table>')
    assert len(body) > 1500
    return [
        item("DETAIL_TEXT", body),
        item("PROP[468][n0]",
             "<ul><li>Применяется для токарных работ</li></ul>"),
        item("IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
             "Державка купить в Москве"),
        item("IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
             "державка, резец, токарный, купить, москва"),
        item("IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
             "Державка для токарных работ. Доставка по РФ. "
             "Звоните 8-800-333-21-68"),
        item("PROP[506][n0]",
             "державка, резец, токарный, пластина, купить"),
        {"field_id": "MOD_TEXT", "label": "MOD_TEXT",
         "value": "<p>Серия SVJCR объединяет державки для чистового точения. "
                  "Текст. Текст. Текст. Текст. Текст. Текст.</p>",
         "source_url": [], "confidence": 1.0,
         "needs_manual_review": False},
    ]


def run_batch(rid, payload, scripts):
    """scripts: list of raw-items lists, one per runner invocation."""
    calls = []

    def runner(_prompt_file):
        calls.append(1)
        return True, json.dumps({rid: scripts[len(calls) - 1]}), ""

    batch = [{"request_id": rid, "payload": payload}]
    outcomes = hx.process_batch(batch, PROFILE, runner=runner)
    return outcomes, calls


def test_degenerate_then_healthy_retries_once(monkeypatch, tmp_path, capsys):
    """(a) degenerate first attempt + healthy retry: 2 invocations,
    final plan complete."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900010-gate-a"
    outcomes, calls = run_batch(rid, compose_snapshot(),
                               [degenerate_items(), healthy_items()])
    assert len(calls) == 2
    assert outcomes[rid]["ok"] is True
    assert outcomes[rid]["invocations"] == 2
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    by_id = {entry["field_id"]: entry
             for entry in result["fill_plan"]["items"]}
    assert "DETAIL_TEXT" in by_id
    assert len(by_id["DETAIL_TEXT"]["value"]) > 1500
    assert result["agent_items_raw"] == healthy_items()
    reasons = [reason for entry in result["validation"]["forced_review"]
               for reason in entry["reasons"]]
    assert "compose_missing_sections" not in reasons
    out = capsys.readouterr().out
    assert "compose sanity: incomplete" in out
    assert "retrying" in out
    assert "compose sanity: ok" in out


def test_degenerate_twice_accepted_with_flags(monkeypatch, tmp_path, capsys):
    """(b) degenerate twice: 2 invocations, accepted (not error) with
    honest flags + WARNING line."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900010-gate-b"
    outcomes, calls = run_batch(rid, compose_snapshot(),
                               [degenerate_items(), degenerate_items()])
    assert len(calls) == 2
    assert outcomes[rid]["ok"] is True
    assert outcomes[rid]["invocations"] == 2
    assert os.path.isfile(os.path.join(hx.RESULT_DIR, rid + ".json"))
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    reasons = [reason for entry in result["validation"]["forced_review"]
               for reason in entry["reasons"]]
    assert "compose_missing_sections" in reasons
    out = capsys.readouterr().out
    assert "compose incomplete after retry" in out
    assert "WARNING" in out


def test_healthy_first_attempt_no_retry(monkeypatch, tmp_path, capsys):
    """(c) healthy first attempt: exactly 1 invocation, no retry."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900010-gate-c"
    outcomes, calls = run_batch(rid, compose_snapshot(), [healthy_items()])
    assert len(calls) == 1
    assert outcomes[rid]["ok"] is True
    assert outcomes[rid]["invocations"] == 1
    out = capsys.readouterr().out
    assert "compose sanity: ok" in out
    assert "retrying" not in out
    assert "after retry" not in out


def test_non_compose_card_gate_never_runs(monkeypatch, tmp_path, capsys):
    """(d) non-compose card (even a 1-item short output): gate never runs."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900011-plain"
    tiny = [item("PROP[31][n0]", "13,8")]
    outcomes, calls = run_batch(rid, plain_snapshot(), [tiny])
    assert len(calls) == 1
    assert outcomes[rid]["ok"] is True
    out = capsys.readouterr().out
    assert "compose sanity" not in out


# ---- fixed-spec gate (owner decision 2026-11-17) ----

MARKED_BLOCK = ('<p class="marked">Обратите внимание: '
                'соблюдайте режимы.</p>')


def without_marked(items):
    """Copy of a gate-passing output with the marked note removed."""
    out = [dict(entry) for entry in items]
    out[0] = dict(out[0])
    out[0]["value"] = out[0]["value"].replace(MARKED_BLOCK, "")
    return out


def without_sizes_block(items):
    """Copy with the sizes h2 + table removed (plain-shape output)."""
    out = [dict(entry) for entry in items]
    out[0] = dict(out[0])
    value = out[0]["value"]
    cut = value.index('<h2 style="text-align: justify;">Размеры</h2>')
    out[0]["value"] = value[:cut]
    return out


def point_exemplar_dir(monkeypatch, tmp_path, files):
    exdir = str(tmp_path / "ex-custom")
    os.makedirs(exdir, exist_ok=True)
    for name, content in files.items():
        with open(os.path.join(exdir, name), "w",
                   encoding="utf-8") as f:
            f.write(content)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    return exdir


def test_gate_direct_fixed_spec_complete():
    """Fixed-shape output: complete under the default parent rules."""
    complete, count, _detail_len, missing = hx.compose_sanity_check(
        healthy_items())
    assert complete is True
    assert missing == []


def test_gate_direct_missing_marked_note():
    """Output without the marked note: incomplete, note named."""
    complete, _count, _detail_len, missing = hx.compose_sanity_check(
        without_marked(healthy_items()))
    assert complete is False
    assert missing == ["нет примечания (marked)"]


def test_gate_direct_sizes_title_variant_accepted():
    """Tekhnicheskie kharakteristiki h2 + table: complete as well."""
    items = healthy_items()
    value = items[0]["value"].replace(
        '<h2 style="text-align: justify;">Размеры</h2>',
        '<h2 style="text-align: justify;">Технические '
        'характеристики</h2>')
    items = [dict(items[0], value=value)] + items[1:]
    complete, _count, _detail_len, missing = hx.compose_sanity_check(
        items)
    assert complete is True
    assert missing == []


def test_gate_direct_plain_skips_sizes_block():
    """Plain rules: no sizes block is still complete; parent is not."""
    plain = without_sizes_block(healthy_items())
    complete, _count, _detail_len, missing = hx.compose_sanity_check(
        plain, False)
    assert complete is True and missing == []
    complete, _count, _detail_len, missing = hx.compose_sanity_check(
        plain, True)
    assert complete is False
    assert missing == ["Размеры/Технические характеристики"]


def test_gate_direct_card_name_honored():
    """The gate checks NAME tokens in the intro when a name is given."""
    complete, _count, _detail_len, missing = hx.compose_sanity_check(
        healthy_items(), True, "Резец SVJCR 16х16")
    assert complete is False
    assert missing == ["в первом абзаце нет названия товара"]
    named = [dict(entry) for entry in healthy_items()]
    named[0] = dict(named[0])
    named[0]["value"] = (
        "<p>Резец SVJCR 16х16 для растачивания. "
        + "Текст. " * 400 + "</p>"
        + named[0]["value"][named[0]["value"].index(MARKED_BLOCK):])
    complete, _count, _detail_len, missing = hx.compose_sanity_check(
        named, True, "Резец SVJCR 16х16")
    assert complete is True
    assert missing == []


def test_gate_process_batch_ignores_exemplar_file(monkeypatch,
                                                  tmp_path):
    """End to end: a foreign-h2 exemplar file no longer drives the
    gate or the validator — the fixed-healthy output needs no retry
    and stays free of compose_missing_sections."""
    use_dirs(monkeypatch, tmp_path)
    point_exemplar_dir(monkeypatch, tmp_path,
                       {"widgets.html": (
                           "<p>Intro.</p>"
                           "<h2>Характеристики</h2><ul><li>x.</li></ul>"
                           "<h2>Комплектация</h2><ul><li>y.</li></ul>")})
    rid = "900010-widgets"
    outcome_calls = []

    def runner(_prompt_file):
        outcome_calls.append(1)
        return True, json.dumps({rid: healthy_items()}), ""

    batch = [{"request_id": rid, "payload": compose_snapshot()}]
    outcomes = hx.process_batch(batch, PROFILE, runner=runner,
                                category="widgets")
    assert len(outcome_calls) == 1  # no retry: exemplar-foreign h2s ignored
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    reasons = [reason for entry in result["validation"]["forced_review"]
               for reason in entry["reasons"]]
    assert "compose_missing_sections" not in reasons


def test_gate_process_batch_missing_block_retries(monkeypatch,
                                                  tmp_path):
    """End to end: output missing the marked note retries once, then
    the healthy retry wins (best-attempt selection)."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900010-widgets-retry"
    broken = without_marked(healthy_items())

    def runner(_prompt_file):
        attempt = len(calls)
        calls.append(1)
        return True, json.dumps({rid: [broken, healthy_items()][attempt]}), ""

    calls = []
    batch = [{"request_id": rid, "payload": compose_snapshot()}]
    outcomes = hx.process_batch(batch, PROFILE, runner=runner,
                                category="widgets")
    assert len(calls) == 2
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["agent_items_raw"] == healthy_items()
