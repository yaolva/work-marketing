"""Parent composer MOD_TEXT sentinel tests: docs file extraction.

The agent emits one extra MOD_TEXT item (not a card field) on compose
cards; the executor splits it off before validation and writes it to
docs/mod-text-<category>.html. Non-compose cards keep the validator's
normal unknown-field behavior.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import html as html_lib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402


MOD_TEXT_VALUE = (
    '<p style="text-align: justify;">Резец расточной SVQCL 10х125 мм '
    "в левом исполнении — державка под сменную ромбическую пластину "
    "(СМП) с углом при вершине 35°. Пластина фиксируется винтом, что "
    "позволяет менять кромку без снятия державки со станка. Посадочное "
    "гнездо под державку выполнено по ГОСТ 19042-80 (ISO 1832). Кромка "
    "рассчитана на чистовое и получистовое точение внутренних "
    "поверхностей, уступов и отверстий. Геометрия ромба 35° держит "
    "нагрузку при врезании и работает на малом вылете кромки в глубоких "
    "отверстиях. Державка предназначена для внутренней обработки на "
    "токарных станках с ЧПУ. Опорные поверхности шлифованные, хвостовик "
    "после термообработки — жёсткое базирование резца.</p>"
)

URLS = ["https://maker.example/p1", "https://maker.example/p2"]

SIX_FIELD_IDS = [
    "DETAIL_TEXT",
    "PROP[468][n0]",
    "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
    "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
    "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
    "PROP[506][n0]",
]


def snapshot(card_id, compose=True):
    payload = {
        "card_id": card_id,
        "fields": [
            {"label": "Полное описание", "field_id": "DETAIL_TEXT",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
            {"label": "Особенности", "field_id": "PROP[468][n0]",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
            {"label": "META TITLE",
             "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE]"
                         "[TEMPLATE]",
             "type": "text", "options": None, "value": "",
             "locked": False},
            {"label": "META KEYWORDS",
             "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS]"
                         "[TEMPLATE]",
             "type": "text", "options": None, "value": "",
             "locked": False},
            {"label": "META DESCRIPTION",
             "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION]"
                         "[TEMPLATE]",
             "type": "text", "options": None, "value": "",
             "locked": False},
            {"label": "Ключевики", "field_id": "PROP[506][n0]",
             "type": "textarea", "options": None, "value": "",
             "locked": False},
        ],
    }
    if compose:
        payload["owner_compose_parent"] = True
    return payload


def six_items():
    return [
        {"field_id": field_id, "value": "value for %s" % field_id,
         "source_url": ["https://maker.example/p1"], "confidence": 0.8,
         "needs_manual_review": False}
        for field_id in SIX_FIELD_IDS
    ]


def mod_text_item():
    return {"field_id": "MOD_TEXT", "value": MOD_TEXT_VALUE,
            "source_url": list(URLS), "confidence": 0.7,
            "needs_manual_review": False,
            "note": "short mod text, one paragraph"}


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    # No-exemplar legacy path: an empty exemplar dir (the real repo
    # exemplars would otherwise resolve here for the prompt attach).
    empty_exemplars = os.path.join(root, "exemplars-empty")
    os.makedirs(empty_exemplars, exist_ok=True)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", empty_exemplars)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    monkeypatch.setattr(hx, "DOCS_DIR", os.path.join(root, "docs"))
    prompt_path = os.path.join(root, "filldraft.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write("compose prompt v1\n")
    monkeypatch.setattr(hx, "COMPOSE_PROMPT_PATH", prompt_path)
    for slug in ("drills", "turning-tools"):
        with open(os.path.join(root, slug + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump({"fields": []}, f)
    with open(os.path.join(root, "registry.json"), "w",
              encoding="utf-8") as f:
        json.dump({}, f)
    hx.ensure_dirs()
    return root


# ---- extract_mod_text unit pins ----

def test_extract_splits_sentinel_and_keeps_rest():
    sentinel, rest = hx.extract_mod_text(six_items() + [mod_text_item()])
    assert sentinel == MOD_TEXT_VALUE
    assert [entry["field_id"] for entry in rest] == SIX_FIELD_IDS


def test_extract_no_sentinel_passthrough():
    items = six_items()
    sentinel, rest = hx.extract_mod_text(items)
    assert sentinel is None
    assert rest == items


def test_extract_non_list_passthrough():
    sentinel, rest = hx.extract_mod_text(None)
    assert sentinel is None
    assert rest is None


def test_extract_empty_value_sentinel_excluded_no_write():
    items = six_items() + [dict(mod_text_item(), value="   ")]
    sentinel, rest = hx.extract_mod_text(items)
    assert sentinel is None
    assert [entry["field_id"] for entry in rest] == SIX_FIELD_IDS


def test_mod_text_filename_sanitized():
    assert hx.mod_text_filename("turning-tools") == \
        "mod-text-turning-tools.html"
    assert hx.mod_text_filename("a/b c") == "mod-text-a_b_c.html"
    assert hx.mod_text_filename("") == "mod-text-unknown.html"


# ---- fresh compose path (process_batch) ----

def test_compose_fresh_writes_mod_text_file(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    rid = "334386-abc"
    agent_items = {rid: six_items() + [mod_text_item()]}
    batch = [{"request_id": rid, "payload": snapshot("334386")}]

    def runner(_prompt_file):
        return True, json.dumps(agent_items), ""

    outcomes = hx.process_batch(batch, {}, runner=runner,
                                category="turning-tools")
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    served = [item["field_id"] for item in result["fill_plan"]["items"]]
    assert "MOD_TEXT" not in served
    for field_id in SIX_FIELD_IDS:
        assert field_id in served
    # Stored raw keeps the sentinel (the revalidate path needs it).
    assert any(entry.get("field_id") == "MOD_TEXT"
               for entry in result["agent_items_raw"])
    path = os.path.join(hx.DOCS_DIR, "mod-text-turning-tools.html")
    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as f:
        page = f.read()
    assert '<meta charset="utf-8">' in page
    assert "Готовый текст для модификаций" in page
    assert html_lib.escape(MOD_TEXT_VALUE) in page
    assert "первой модификации серии" in page


def test_compose_fresh_without_sentinel_writes_no_file(monkeypatch,
                                                       tmp_path):
    use_dirs(monkeypatch, tmp_path)
    rid = "900301-abc"
    agent_items = {rid: six_items()}
    batch = [{"request_id": rid, "payload": snapshot("900301")}]

    def runner(_prompt_file):
        return True, json.dumps(agent_items), ""

    outcomes = hx.process_batch(batch, {}, runner=runner,
                                category="turning-tools")
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert [item["field_id"] for item in result["fill_plan"]["items"]] == \
        SIX_FIELD_IDS
    assert not os.path.exists(
        os.path.join(hx.DOCS_DIR, "mod-text-turning-tools.html"))


# ---- revalidate path (compose re-send from cache) ----

def drop_request(request_id, payload):
    envelope = {"request_id": request_id,
                "received_at": "2026-01-01T00:00:00",
                "payload": payload}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return path


def drop_stored_result(request_id, card_id, agent_items):
    result = {
        "request_id": request_id,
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
        "agent_items_raw": agent_items,
        "prompt_fingerprint": hx.compose_prompt_fingerprint(),
    }
    path = os.path.join(hx.RESULT_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f)
    return path


def test_revalidate_rewrites_mod_text_file(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    card_id = "334369"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    payload = snapshot(card_id)
    payload["owner_source_urls"] = list(URLS)
    drop_request(old_rid, payload)
    drop_stored_result(old_rid, card_id, six_items() + [mod_text_item()])
    drop_request(new_rid, snapshot(card_id,
                                   compose=True) | {
        "owner_source_urls": list(URLS)})

    def runner(_prompt_file):
        raise AssertionError("agent must not run on compose re-send")

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["invocations"] == 0
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    served = [item["field_id"] for item in result["fill_plan"]["items"]]
    assert "MOD_TEXT" not in served
    assert result["agent_items_raw"][-1]["field_id"] == "MOD_TEXT"
    path = os.path.join(hx.DOCS_DIR, "mod-text-drills.html")
    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as f:
        assert html_lib.escape(MOD_TEXT_VALUE) in f.read()


# ---- non-compose: validator's normal unknown-field handling ----

def test_non_compose_mod_text_is_unknown_field(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    rid = "900303-abc"
    agent_items = {rid: [
        {"field_id": "DETAIL_TEXT", "value": "<p>Plain description.</p>",
         "source_url": ["https://maker.example/p1"], "confidence": 0.9,
         "needs_manual_review": False},
        mod_text_item(),
    ]}
    batch = [{"request_id": rid, "payload": snapshot("900303",
                                                     compose=False)}]

    def runner(_prompt_file):
        return True, json.dumps(agent_items), ""

    outcomes = hx.process_batch(batch, {}, runner=runner,
                                category="turning-tools")
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    by_id = {item["field_id"]: item
             for item in result["fill_plan"]["items"]}
    # Unknown-field pin: kept in the plan but forced to manual review.
    assert by_id["MOD_TEXT"]["needs_manual_review"] is True
    reasons = [entry["reasons"] for entry in result["validation"]
               ["forced_review"] if entry["field_id"] == "MOD_TEXT"]
    assert reasons and "unknown_field_id" in reasons[0]
    # No docs write for non-compose cards.
    assert not os.path.exists(
        os.path.join(hx.DOCS_DIR, "mod-text-turning-tools.html"))


# ---- synthetic guard: test cards never touch owner-facing docs ----

def test_is_synthetic_card_id_boundary():
    assert hx.is_synthetic_card_id("900300") is True
    assert hx.is_synthetic_card_id("900000") is True
    assert hx.is_synthetic_card_id(900101) is True
    assert hx.is_synthetic_card_id("899999") is False
    assert hx.is_synthetic_card_id("334386") is False
    assert hx.is_synthetic_card_id("nocard") is False
    assert hx.is_synthetic_card_id(None) is False
    assert hx.is_synthetic_card_id("") is False


def test_compose_fresh_synthetic_skips_mod_text_file(monkeypatch, tmp_path,
                                                     capsys):
    use_dirs(monkeypatch, tmp_path)
    rid = "900300-abc"
    agent_items = {rid: six_items() + [mod_text_item()]}
    batch = [{"request_id": rid, "payload": snapshot("900300")}]

    def runner(_prompt_file):
        return True, json.dumps(agent_items), ""

    outcomes = hx.process_batch(batch, {}, runner=runner,
                                category="turning-tools")
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    # Sentinel still stored in raw (revalidate path needs it); the
    # owner-facing file is untouched for synthetic cards.
    assert any(entry.get("field_id") == "MOD_TEXT"
               for entry in result["agent_items_raw"])
    assert not os.path.exists(
        os.path.join(hx.DOCS_DIR, "mod-text-turning-tools.html"))
    assert "skipping mod-text write for synthetic card 900300" in \
        capsys.readouterr().out


def test_revalidate_synthetic_skips_mod_text_file(monkeypatch, tmp_path,
                                                  capsys):
    use_dirs(monkeypatch, tmp_path)
    card_id = "900399"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    payload = snapshot(card_id)
    payload["owner_source_urls"] = list(URLS)
    drop_request(old_rid, payload)
    drop_stored_result(old_rid, card_id, six_items() + [mod_text_item()])
    drop_request(new_rid, snapshot(card_id,
                                   compose=True) | {
        "owner_source_urls": list(URLS)})

    def runner(_prompt_file):
        raise AssertionError("agent must not run on compose re-send")

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["invocations"] == 0
    with open(os.path.join(hx.RESULT_DIR, new_rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    assert result["agent_items_raw"][-1]["field_id"] == "MOD_TEXT"
    assert not os.path.exists(
        os.path.join(hx.DOCS_DIR, "mod-text-drills.html"))
    assert "skipping mod-text write for synthetic card 900399" in \
        capsys.readouterr().out
