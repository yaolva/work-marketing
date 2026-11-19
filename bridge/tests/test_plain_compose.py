"""Plain-compose tests (owner decision 2026-11-17): neutral products get
the compose-quality path minus the series specifics.

- payload plumbing: owner_compose_plain -> entry compose_mode "plain"
  (never compose_parent), same exemplar attach, owner-URL cap 5
- validator/gate: the exemplar's sizes <h2>+<table> block is optional
  for plain (require_table_block=False), required for parent
- MOD_TEXT: a plain card's stray sentinel is stripped pre-validation,
  never written to the owner docs
- cache: a plain re-send (same card + links + fingerprint) revalidates
  without an agent run
- prompt: the PLAIN-COMPOSE variant rule rides both filldraft.md and
  the batch-level parent_composer_instruction

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402
from validator import (  # noqa: E402
    COMPOSE_MARKED_NOTE_MISSING,
    _compose_missing_sections,
    is_compose_snapshot,
)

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

FIELD_IDS = ["DETAIL_TEXT", "PROP[468][n0]",
             "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
             "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
             "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
             "PROP[506][n0]"]

# Turning-tools-shaped exemplar: 4 h2s, a plate marked note, and the
# sizes <h2> followed by the family table.
EXEMPLAR_HTML = """<html><body>
<p>Intro paragraph.</p>
<p class="marked">Сменные твердосплавные пластины (СМП) в комплект поставки
не входят и подбираются отдельно.</p>
<h2>Расшифровка обозначения</h2><p>Текст.</p>
<h2>Преимущества</h2><ul><li>Прочность.</li></ul>
<h2>Сферы применения</h2><ul><li>Машиностроение.</li></ul>
<h2>Размеры</h2>
<table border="1"><tr><th>Обозначение</th></tr><tr><td>X</td></tr></table>
</body></html>"""

EXEMPLAR_NO_TABLE = """<html><body>
<h2>Преимущества</h2><ul><li>Прочность.</li></ul>
<h2>Сферы применения</h2><ul><li>Ремонт.</li></ul>
</body></html>"""

SOURCE = ["https://maker.example/spec"]


def use_dirs(monkeypatch, tmp_path, exemplar_html=None):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    exemplars = os.path.join(root, "exemplars")
    os.makedirs(exemplars, exist_ok=True)
    if exemplar_html is not None:
        with open(os.path.join(exemplars, "plaincat.html"), "w",
                  encoding="utf-8") as f:
            f.write(exemplar_html)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exemplars)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    monkeypatch.setattr(hx, "DOCS_DIR", os.path.join(root, "docs"))
    # Fixed prompt file: the compose cache fingerprint is deterministic
    # here (the container image never ships .opencode/agents/filldraft.md
    # at the host default path).
    prompt_path = os.path.join(root, "filldraft.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write("compose prompt v-plain\n")
    monkeypatch.setattr(hx, "COMPOSE_PROMPT_PATH", prompt_path)
    for slug in ("drills", "turning-tools"):
        with open(os.path.join(root, slug + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(PROFILE, f)
    with open(os.path.join(root, "registry.json"), "w",
              encoding="utf-8") as f:
        json.dump({}, f)
    hx.ensure_dirs()
    return root


def snapshot(urls, parent=False, plain=True):
    payload = {
        "card_id": "900300",
        "fields": [
            {"label": "Полное описание", "field_id": "DETAIL_TEXT",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
            {"label": "Особенности", "field_id": "PROP[468][n0]",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
            {"label": "Шаблон META TITLE",
             "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
             "type": "text", "options": None, "value": "",
             "locked": False},
            {"label": "Шаблон META KEYWORDS",
             "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
             "type": "text", "options": None, "value": "",
             "locked": False},
            {"label": "Шаблон META DESCRIPTION",
             "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
             "type": "text", "options": None, "value": "",
             "locked": False},
            {"label": "Ключевики", "field_id": "PROP[506][n0]",
             "type": "text", "options": None, "value": "",
             "locked": False},
        ],
        "owner_source_urls": list(urls),
    }
    if parent:
        payload["owner_compose_parent"] = True
    if plain:
        payload["owner_compose_plain"] = True
    return payload


def item(field_id, value):
    return {"field_id": field_id, "label": field_id, "value": value,
            "source_url": list(SOURCE), "confidence": 0.9,
            "needs_manual_review": False}


def detail_body(with_sizes=True):
    """Gate-passing long DETAIL_TEXT; sizes block optional for plain."""
    body = ("<p>Вводный абзац в стиле exemplara. " + "Текст. " * 400 + "</p>"
            '<p class="marked">Обратите внимание: беречь от влаги.</p>'
            '<h2 style="text-align: justify;">Преимущества</h2>'
            "<ul><li>Прочность.</li><li>Точность.</li></ul>"
            '<h2 style="text-align: justify;">Сферы применения</h2>'
            "<ul><li>Машиностроение.</li><li>Ремонт.</li></ul>")
    if with_sizes:
        body += ('<h2 style="text-align: justify;">Размеры</h2>'
                 '<table border="1"><tr><td>8</td></tr></table>')
    assert len(body) > 1500
    return body


def healthy_plain_items(with_sizes=False, with_mod_text=False):
    items = [
        item("DETAIL_TEXT", detail_body(with_sizes)),
        item("PROP[468][n0]",
             "<ul><li>Применяется для токарных работ</li></ul>"),
        item("IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
             "Державка купить в Москве"),
        item("IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
             "Державка для токарных работ. Доставка по РФ. "
             "Звоните 8-800-333-21-68"),
        item("PROP[506][n0]",
             "державка, резец, токарный, пластина, купить"),
    ]
    if with_mod_text:
        items.append(
            {"field_id": "MOD_TEXT", "label": "MOD_TEXT",
             "value": "<p>Сторонний текст модификации.</p>",
             "source_url": list(SOURCE), "confidence": 0.7,
             "needs_manual_review": False})
    return items


# ---- caps and card-kind helpers ----

def test_caps_defaults():
    assert hx.MAX_OWNER_URLS == 12
    assert hx.MAX_PLAIN_URLS == 5


def test_owner_urls_for_plain_caps_at_five():
    urls = ["https://maker.example/p%d" % n for n in range(7)]
    assert hx.owner_urls_for(snapshot(urls)) == urls[:5]
    assert hx.owner_urls_for(snapshot(urls, parent=True,
                                       plain=False)) == urls
    assert hx.owner_urls_for(snapshot(urls, parent=False,
                                       plain=False)) == urls
    # A contradictory double-flagged payload is treated as a parent.
    assert hx.owner_urls_for(snapshot(urls, parent=True,
                                       plain=True)) == urls


def test_is_plain_only_compose_double_flag_is_parent():
    assert hx.is_compose_parent(snapshot([], parent=True,
                                         plain=True)) is True
    assert hx.is_plain_only_compose(snapshot([], parent=True,
                                             plain=True)) is False
    assert hx.is_plain_only_compose(snapshot([])) is True
    assert hx.is_compose_card(snapshot([], parent=False,
                                        plain=False)) is False
    assert is_compose_snapshot(snapshot([], parent=False,
                                        plain=False)) is False
    assert is_compose_snapshot(snapshot([])) is True


# ---- batch entry plumbing ----

def test_plain_entry_mode_exemplar_and_instruction(monkeypatch, tmp_path):
    exemplars = str(tmp_path / "exemplars")
    os.makedirs(exemplars)
    with open(os.path.join(exemplars, "plaincat.html"), "w",
              encoding="utf-8") as f:
        f.write(EXEMPLAR_HTML)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exemplars)
    urls = ["https://maker.example/p%d" % n for n in range(7)]
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file([{"request_id": "rid-plain",
                           "payload": snapshot(urls)}],
                        PROFILE, dest, category="plaincat")
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    entry = doc["batch"][0]
    assert entry.get("compose_mode") == "plain"
    assert "compose_parent" not in entry
    assert entry["exemplar_file"].endswith("plaincat.html")
    # Plain cap enforced bridge-side too (7 links in, 5 kept).
    assert entry["owner_source_urls"] == urls[:5]
    block = doc["parent_composer_instruction"]
    assert "PLAIN-COMPOSE VARIANT" in block
    assert "Do NOT emit MOD_TEXT" not in block  # filldraft wording only
    assert "NEVER emit a MOD_TEXT item" in block
    assert "нет данных для таблицы" in block


def test_parent_entry_unchanged_no_mode_key(tmp_path):
    urls = ["https://maker.example/p%d" % n for n in range(7)]
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file([{"request_id": "rid-parent",
                           "payload": snapshot(urls, parent=True,
                                               plain=False)}],
                        PROFILE, dest)
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    entry = doc["batch"][0]
    assert entry["compose_parent"] is True
    assert "compose_mode" not in entry
    assert entry["owner_source_urls"] == urls
    block = doc["parent_composer_instruction"]
    assert "PARENT-COMPOSER MODE" in block
    assert "PLAIN-COMPOSE VARIANT" in block


def test_batch_has_compose_plain_only():
    assert hx.batch_has_compose(
        {"batch": [{"compose_mode": "plain"}]}) is True
    assert hx.batch_has_compose(
        {"batch": [{"compose_parent": True}]}) is True
    assert hx.batch_has_compose({"batch": [{"request_id": "r"}]}) is False


# ---- validator: sizes block optional for plain ----

# The fixed owner spec carries no exemplar-derived table title: the
# import-time shim always returns None (kept for compatibility).
def test_table_block_title_shim_is_none():
    from validator import _exemplar_table_block_title
    assert _exemplar_table_block_title(EXEMPLAR_HTML) is None
    assert _exemplar_table_block_title(None) is None


def test_missing_sections_parent_requires_sizes_block():
    value = detail_body(with_sizes=False)
    assert _compose_missing_sections(value, True) == [
        "Размеры/Технические характеристики"]
    assert _compose_missing_sections(detail_body(True), True) == []
    assert _compose_missing_sections("<p>Пусто.</p>", True) == [
        COMPOSE_MARKED_NOTE_MISSING, "Преимущества",
        "Сферы применения", "Размеры/Технические характеристики"]


def test_missing_sections_plain_skips_sizes_block():
    value = detail_body(with_sizes=False)
    assert _compose_missing_sections(value, False) == []
    assert _compose_missing_sections(detail_body(True), False) == []
    assert _compose_missing_sections("<p>Пусто.</p>", False) == [
        COMPOSE_MARKED_NOTE_MISSING, "Преимущества",
        "Сферы применения"]


# ---- gate: plain passes without sizes, parent retries ----

def test_gate_plain_vs_parent_table_requirement():
    items = healthy_plain_items(with_sizes=False)
    complete, count, detail_len, missing = hx.compose_sanity_check(
        items, False)
    assert complete is True and missing == []
    complete, count, detail_len, missing = hx.compose_sanity_check(
        items, True)
    assert complete is False and missing == [
        "Размеры/Технические характеристики",
        "compose table rows=0 (need >=3)"]


def run_batch(rid, payload, scripts):
    calls = []

    def runner(_prompt_file):
        calls.append(1)
        return True, json.dumps({rid: scripts[len(calls) - 1]}), ""

    batch = [{"request_id": rid, "payload": payload}]
    outcomes = hx.process_batch(batch, PROFILE, runner=runner,
                                category="plaincat")
    return outcomes, calls


def test_plain_batch_no_retry_without_sizes(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path, EXEMPLAR_HTML)
    rid = "900300-no-sizes"
    outcomes, calls = run_batch(rid, snapshot([]),
                                [healthy_plain_items(with_sizes=False)])
    assert outcomes[rid]["ok"] is True
    assert outcomes[rid]["invocations"] == 1
    assert calls == [1]
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["prompt_fingerprint"] == hx.compose_prompt_fingerprint()
    by_id = {entry["field_id"]: entry
             for entry in result["fill_plan"]["items"]}
    assert "MOD_TEXT" not in by_id
    detail = by_id["DETAIL_TEXT"]["value"]
    # Injection scoping (owner decision 2026-11-17): plaincat is not a
    # turning-tools category, so no deterministic plate note applies;
    # the agent-authored marked note survives, and no drawing
    # placeholder appears without a table.
    assert "беречь от влаги" in detail
    assert "подбираются отдельно" not in detail
    assert hx.DRAWING_PLACEHOLDER not in detail
    reasons = [flag["reasons"]
               for flag in result["validation"]["forced_review"]
               if flag["field_id"] == "DETAIL_TEXT"]
    assert not any("compose_missing_sections" in found
                   for found in reasons)


def test_parent_batch_same_items_retries(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path, EXEMPLAR_HTML)
    rid = "900300-parent-retry"
    items = healthy_plain_items(with_sizes=False)
    outcomes, calls = run_batch(rid, snapshot([], parent=True,
                                               plain=False),
                                [items, items])
    assert outcomes[rid]["ok"] is True
    assert outcomes[rid]["invocations"] == 2
    assert calls == [1, 1]


def test_plain_batch_stray_mod_text_stripped(monkeypatch, tmp_path, capsys):
    use_dirs(monkeypatch, tmp_path, EXEMPLAR_HTML)
    rid = "900300-stray-modtext"
    outcomes, _calls = run_batch(
        rid, snapshot([]),
        [healthy_plain_items(with_sizes=False, with_mod_text=True)])
    assert outcomes[rid]["ok"] is True
    out = capsys.readouterr().out
    assert ("plain compose %s emitted MOD_TEXT sentinel — stripped, "
            "no file write" % rid) in out
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    by_id = {entry["field_id"]: entry
             for entry in result["fill_plan"]["items"]}
    assert "MOD_TEXT" not in by_id
    docs = os.path.join(hx.DOCS_DIR)
    written = [name for name in os.listdir(docs)
               if name.startswith("mod-text-")] if os.path.isdir(docs) \
        else []
    assert written == []


# ---- cache: plain re-send revalidates without an agent run ----

def drop_request(request_id, payload):
    envelope = {"request_id": request_id,
                "received_at": "2026-01-01T00:00:00",
                "payload": payload}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return path


def drop_stored_result(request_id, card_id, agent_items, fingerprint="current"):
    result = {
        "request_id": request_id,
        "card_id": card_id,
        "category": "plaincat",
        "produced_at": "2026-01-01T00:00:00+00:00",
        "agent": "filldraft",
        "model": "session-default",
        "attempts": 1,
        "fill_plan": {"items": []},
        "brand_ids_attached": 0,
        "validation": {"stripped_locked": [], "dropped": [],
                       "forced_review": []},
        "agent_items_raw": agent_items,
    }
    if fingerprint == "current":
        fingerprint = hx.compose_prompt_fingerprint()
    if fingerprint is not None:
        result["prompt_fingerprint"] = fingerprint
    path = os.path.join(hx.RESULT_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f)
    return path


def test_plain_resend_identical_links_skips_agent(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path, EXEMPLAR_HTML)
    card_id = "900300"
    urls = ["https://maker.example/p1", "https://maker.example/p2"]
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    stored = healthy_plain_items(with_sizes=False, with_mod_text=True)
    drop_request(old_rid, snapshot(urls))
    drop_stored_result(old_rid, card_id, stored)
    drop_request(new_rid, snapshot(urls))

    def runner(_prompt_file):
        raise AssertionError("agent must not run on plain re-send")

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    assert summary["invocations"] == 0
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["agent_items_raw"] == stored
    by_id = {entry["field_id"]: entry
             for entry in result["fill_plan"]["items"]}
    assert "DETAIL_TEXT" in by_id
    assert "MOD_TEXT" not in by_id
    docs = hx.DOCS_DIR
    written = [name for name in os.listdir(docs)
               if name.startswith("mod-text-")] if os.path.isdir(docs) \
        else []
    assert written == []
    status = hx.read_status(new_rid)
    assert status["state"] == "done"
    assert status["invocations"] == 0


def test_plain_resend_links_differ_runs_agent(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path, EXEMPLAR_HTML)
    card_id = "900301"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    drop_request(old_rid, snapshot(["https://maker.example/p1"]))
    drop_stored_result(old_rid, card_id,
                       healthy_plain_items(with_sizes=False))
    drop_request(new_rid, snapshot(["https://maker.example/other"]))

    def runner(_prompt_file):
        return True, json.dumps(
            {new_rid: healthy_plain_items(with_sizes=False)}), ""

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    assert summary["invocations"] == 1


# ---- prompt contract ----

_FILLDRAFT_CANDIDATES = (
    hx.COMPOSE_PROMPT_PATH,
    "/app/.opencode/agents/filldraft.md",
    os.path.join(os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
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


def test_filldraft_plain_compose_rule():
    import re
    text = re.sub(r"\s+", " ", read_filldraft())
    assert '"compose_mode": "plain"' in text
    assert "PLAIN-COMPOSE" in text
    assert "Do NOT emit MOD_TEXT for plain cards" in text
    assert "нет данных для таблицы" in text
    assert "fixed 6-block structure" in text


def test_batch_instruction_plain_variant():
    block = hx.parent_composer_instruction()
    assert '"compose_mode": "plain"' in block
    assert "PLAIN-COMPOSE VARIANT" in block
    assert "NEVER emit a MOD_TEXT item" in block
    assert "нет данных для таблицы" in block
    assert "PARENT-COMPOSER MODE" in block
    assert "fixed six-block structure" in block


def test_plate_note_injection_scoped_to_turning_tools(monkeypatch,
                                                      tmp_path):
    """Owner decision 2026-11-17: required_marked_note returns the
    plate note ONLY for turning-tools; every other category gets
    None so the AGENT authors the category-appropriate marked note
    (before the fix it returned the house-standard plate note for
    any category whose exemplar carried a marked block)."""
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    for slug in ("turning-tools", "plaincat"):
        with open(os.path.join(exdir, slug + ".html"), "w",
                   encoding="utf-8") as f:
            f.write(EXEMPLAR_HTML)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    plate = hx.required_marked_note("turning-tools")
    assert plate is not None and "подбираются отдельно" in plate
    assert hx.required_marked_note("plaincat") is None
    assert hx.required_marked_note("drills") is None
    # ... so the plain post-process never injects the plate note.
    assert hx.ensure_marked_note(detail_body(False),
                                 "plaincat") == detail_body(False)
