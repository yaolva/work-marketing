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
    # No-exemplar legacy path: an empty exemplar dir (the real repo
    # exemplars would otherwise resolve here and enforce their h2s).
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


# ---- exemplar-plumbed gate (generalized rule 14) ----

CUSTOM_EXEMPLAR = (
    '<p style="text-align: justify;">Intro paragraph.</p>'
    '<h2 style="text-align: justify;">Характеристики</h2>'
    '<ul style="text-align: justify;"><li>Прочность.</li></ul>'
    '<h2 style="text-align: justify;">Размеры</h2>'
    '<table border="1" cellpadding="1" cellspacing="1" '
    'style="width: 100%;"><tr><td>8</td></tr></table>'
)


def custom_items():
    """Gate-size output for CUSTOM_EXEMPLAR (no legacy h2s at all)."""
    body = ("<p>Вводный абзац. " + "Текст. " * 400 + "</p>"
            '<h2 style="text-align: justify;">Характеристики</h2>'
            "<ul><li>Прочность.</li></ul>"
            '<h2 style="text-align: justify;">Размеры</h2>'
            '<table border="1"><tr><td>8</td></tr></table>')
    assert len(body) > 1500
    return [
        item("DETAIL_TEXT", body),
        item("PROP[468][n0]",
             "<ul><li>Применяется для работ</li></ul>"),
        item("IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
             "Виджет купить в Москве"),
        item("PROP[506][n0]", "a, b, c, d, e"),
    ]


def point_exemplar_dir(monkeypatch, tmp_path, files):
    exdir = str(tmp_path / "ex-custom")
    os.makedirs(exdir, exist_ok=True)
    for name, content in files.items():
        with open(os.path.join(exdir, name), "w",
                  encoding="utf-8") as f:
            f.write(content)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    return exdir


def test_gate_direct_with_exemplar_ignores_legacy_pair():
    """Output with the exemplar's h2s (but no Преимущества/Сферы):
    complete under the exemplar, incomplete under the legacy pair."""
    complete, count, _detail_len, missing = hx.compose_sanity_check(
        custom_items(), CUSTOM_EXEMPLAR)
    assert complete is True
    assert missing == []
    complete, _count, _detail_len, missing = hx.compose_sanity_check(
        custom_items())
    assert complete is False
    assert missing == ["Преимущества", "Сферы применения"]


def test_gate_process_batch_passes_category_exemplar(monkeypatch,
                                                     tmp_path):
    """End to end: the resolved category exemplar drives the gate and
    the validator — a custom-healthy output needs no retry and stays
    free of compose_missing_sections."""
    use_dirs(monkeypatch, tmp_path)
    point_exemplar_dir(monkeypatch, tmp_path,
                       {"widgets.html": CUSTOM_EXEMPLAR})
    rid = "900010-widgets"
    outcome_calls = []

    def runner(_prompt_file):
        outcome_calls.append(1)
        return True, json.dumps({rid: custom_items()}), ""

    batch = [{"request_id": rid, "payload": compose_snapshot()}]
    outcomes = hx.process_batch(batch, PROFILE, runner=runner,
                                category="widgets")
    assert len(outcome_calls) == 1  # no retry: exemplar-complete
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    reasons = [reason for entry in result["validation"]["forced_review"]
               for reason in entry["reasons"]]
    assert "compose_missing_sections" not in reasons


def test_gate_process_batch_exemplar_missing_block_retries(monkeypatch,
                                                           tmp_path):
    """End to end: output missing an exemplar h2 retries once, then the
    healthy retry wins (best-attempt selection under the exemplar)."""
    use_dirs(monkeypatch, tmp_path)
    point_exemplar_dir(monkeypatch, tmp_path,
                       {"widgets.html": CUSTOM_EXEMPLAR})
    rid = "900010-widgets-retry"
    broken = custom_items()
    broken[0] = item("DETAIL_TEXT",
                     "<p>Коротко без разделов exemplara.</p>")

    def runner(_prompt_file):
        attempt = len(calls)
        calls.append(1)
        return True, json.dumps({rid: [broken, custom_items()][attempt]}), ""

    calls = []
    batch = [{"request_id": rid, "payload": compose_snapshot()}]
    outcomes = hx.process_batch(batch, PROFILE, runner=runner,
                                category="widgets")
    assert len(calls) == 2
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["agent_items_raw"] == custom_items()
