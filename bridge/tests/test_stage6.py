"""Stage 6 tests: per-snapshot category resolution + corrections analyzer.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402

# tools/analyze_corrections.py reaches the container via the read-only
# ./tools:/app/tools mount in docker-compose.yml; on the host it is the
# repo tools/ dir. Either location works for these stdlib-only tests.
_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _cand in ("/app/tools", os.path.join(_REPO_ROOT, "tools")):
    if os.path.isdir(_cand) and _cand not in sys.path:
        sys.path.insert(0, _cand)
import analyze_corrections as ac  # noqa: E402

REGISTRY = {
    "drills": {"category": "Свёрла", "breadcrumb_keywords": ["свёрл",
                                                              "сверл"],
               "section_ids": []},
    "fasteners": {"category": "Крепёж", "breadcrumb_keywords": ["болт",
                                                                "крепеж"],
                  "section_ids": ["12"]},
    "clamps": {"category": "Хомуты и зажимы",
               "breadcrumb_keywords": ["хомут", "зажим"],
               "section_ids": []},
}

# Twistlocks entry sits FIRST (mirrors knowledge/categories/registry.json):
# registry order breaks same-source-text ties, so a twistlock section
# text can never lose to a later slug matching the same text.
REGISTRY_TW = {
    "twistlocks": {"category": "Твистлоки и крепления для контейнеров",
                   "breadcrumb_keywords": ["твистлок"],
                   "section_ids": []},
    **REGISTRY,
}


def payload_with(breadcrumb=None, sections=None):
    return {"card_id": "900001",
            "category_hint": {"breadcrumb": breadcrumb or [],
                              "sections": sections or []},
            "fields": []}


# ---- (a) resolve_category ----

def test_resolve_category_section_id_hit_beats_breadcrumb():
    payload = payload_with(
        breadcrumb=["Каталог", "Свёрла и наборы свёрл"],
        sections=[{"value": "12", "text": "Болты"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "fasteners"


def test_resolve_category_breadcrumb_keyword_hit():
    payload = payload_with(breadcrumb=["Каталог", "Крепёж (болты)"])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "fasteners"


def test_resolve_category_breadcrumb_only_empty_sections():
    # breadcrumb-only still resolves when no section texts are present
    payload = payload_with(breadcrumb=["Каталог", "Крепёж (болты)"],
                           sections=[])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "fasteners"


def test_resolve_category_section_text_hit_for_clamps():
    # generic admin breadcrumb; the category lives in sections[].text
    # (real 332077 hint shape, clamp section only)
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "24", "text": ".  . Хомуты"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "clamps"


def test_resolve_category_clamps_breadcrumb_keyword():
    payload = payload_with(breadcrumb=["Каталог", "Хомуты и зажимы"])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "clamps"


def test_resolve_category_most_specific_section_text_wins():
    # real card 332077: listed in both «Нержавеющий крепеж» and
    # «Хомуты» sections; the shorter (leaf-level) section text wins,
    # even though fasteners precedes clamps in registry order
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "15", "text": ".  . Нержавеющий крепеж"},
                  {"value": "24", "text": ".  . Хомуты"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "clamps"


def test_resolve_category_most_specific_section_text_wins_reversed():
    # same hits, opposite section order: specificity beats position
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "24", "text": ".  . Хомуты"},
                  {"value": "15", "text": ".  . Нержавеющий крепеж"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "clamps"


def test_resolve_category_section_text_beats_breadcrumb():
    # breadcrumb matches the earlier registry slug (fasteners), but any
    # section-text hit wins over a breadcrumb-only hit
    payload = payload_with(
        breadcrumb=["Каталог", "Крепёж (болты)"],
        sections=[{"value": "24", "text": ".  . Хомуты"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "clamps"


def test_resolve_category_equal_length_section_texts_keep_registry_order():
    # same-length section texts matching different slugs: registry
    # order breaks the tie (fasteners precedes clamps)
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Продукция"],
        sections=[{"value": "24", "text": ". Хомут"},
                  {"value": "15", "text": ". Болты"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "fasteners"


def test_resolve_category_section_text_case_insensitive():
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Продукция"],
        sections=[{"value": "99", "text": ".  . ХОМУТЫ"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "clamps"


def test_resolve_category_unmatched_sections_fall_back(capsys):
    # real 332087 hint shape: twistlock section matches no keyword
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "840",
                   "text": ".  . Твистлоки и крепления для контейнеров"}])
    assert hx.resolve_category(payload, REGISTRY, "drills") == "drills"
    assert "using fallback drills" in capsys.readouterr().out


def test_resolve_category_twistlock_section_text_hit():
    # real card 332087 hint shape: generic admin breadcrumb, the
    # category lives in sections[].text
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "840",
                   "text": ".  . Твистлоки и крепления для контейнеров"}])
    assert hx.resolve_category(payload, REGISTRY_TW, "drills") \
        == "twistlocks"


def test_resolve_category_specificity_wins_over_twistlocks_order():
    # twistlocks precedes clamps in registry order, but the shorter
    # (leaf-level) section text still wins
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "840",
                   "text": ".  . Твистлоки и крепления для контейнеров"},
                  {"value": "24", "text": ".  . Хомуты"}])
    assert hx.resolve_category(payload, REGISTRY_TW, "drills") == "clamps"


def test_resolve_category_case_insensitive():
    payload = payload_with(breadcrumb=["Каталог", "СВЁРЛА НАБОРЫ"])
    assert hx.resolve_category(payload, REGISTRY, "fasteners") == "drills"


def test_resolve_category_fallback_with_warning(capsys):
    assert hx.resolve_category({"card_id": "old-no-hint"},
                               REGISTRY, "drills") == "drills"
    out = capsys.readouterr().out
    assert "WARNING" in out and "using fallback drills" in out


def test_resolve_category_empty_registry_falls_back(capsys):
    payload = payload_with(breadcrumb=["Каталог", "Свёрла"])
    assert hx.resolve_category(payload, {}, "fasteners") == "fasteners"
    assert "using fallback fasteners" in capsys.readouterr().out


# ---- (b) analyzer aggregation ----

FIXTURE_LINES = [
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "1",
     "field_id": "PROP[31][n0]", "event": "approved",
     "proposed": None, "final": None},
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "1",
     "field_id": "PROP[31][n0]", "event": "approved",
     "proposed": None, "final": None},
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "2",
     "field_id": "PROP[31][n0]", "event": "rejected",
     "proposed": None, "final": None},
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "1",
     "field_id": "PROP[47][n0]", "event": "rejected",
     "proposed": None, "final": None},
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "2",
     "field_id": "PROP[47][n0]", "event": "rejected",
     "proposed": None, "final": None},
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "2",
     "field_id": "PROP[47][n0]", "event": "rejected",
     "proposed": None, "final": None},
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "3",
     "field_id": "DETAIL_TEXT", "event": "approved",
     "proposed": None, "final": None},
    {"timestamp": "2026-09-24T00:00:00+00:00", "card_id": "3",
     "field_id": "DETAIL_TEXT", "event": "corrected",
     "proposed": "<p>agent</p>", "final": "<p>owner-fixed</p>"},
]


def write_fixture(tmp_path):
    path = os.path.join(str(tmp_path), "fasteners.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for line in FIXTURE_LINES:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return str(tmp_path)


def test_analyzer_aggregation_counts(tmp_path):
    stats = ac.aggregate(write_fixture(tmp_path))
    assert stats["files"] == 1 and stats["lines"] == len(FIXTURE_LINES)
    fields = stats["categories"]["fasteners"]["fields"]
    assert fields["PROP[31][n0]"] == {"total": 3, "approved": 2,
                                      "rejected": 1, "corrected": 0,
                                      "finals": []}
    cell = fields["DETAIL_TEXT"]
    assert (cell["total"], cell["approved"],
            cell["corrected"]) == (2, 1, 1)
    assert cell["finals"] == ["<p>owner-fixed</p>"]


def test_analyzer_flags_zero_approval_and_corrections(tmp_path):
    stats = ac.aggregate(write_fixture(tmp_path))
    flags = ac.flagged(stats["categories"]["fasteners"]["fields"])
    assert flags["zero_approval"] == ["PROP[47][n0]"]
    assert [fid for fid, _ in flags["with_corrections"]] == ["DETAIL_TEXT"]
    report = ac.render_report(stats)
    assert "PROP[47][n0]" in report and "owner-fixed" in report


def test_analyzer_empty_dir_reports_no_data(tmp_path):
    stats = ac.aggregate(str(tmp_path))
    assert stats["files"] == 0
    assert "Нет данных" in ac.render_report(stats)


# ---- (c) seeded negative: zero-match warning names the category ----

CONTRACT_PROFILE = {
    "fields": [{"name": "Диаметр (мм)", "code": "PROP[31]",
                "value_type": "number", "examples": ["13,8"]}],
}


def test_batch_fields_zero_match_warning_names_category(capsys):
    snapshot = {"card_id": "900008",
                "category_hint": {"breadcrumb": ["Каталог",
                                                 "Крепёж (болты)"],
                                  "sections": []},
                "fields": [
                    {"label": "Unrelated A:", "field_id": "PROP[901][n0]",
                     "type": "text", "options": None, "value": "",
                     "locked": False},
                ]}
    kept = hx.batch_fields(snapshot, CONTRACT_PROFILE,
                           category="fasteners")
    assert [f["field_id"] for f in kept] == ["PROP[901][n0]"]
    out = capsys.readouterr().out
    assert "WARNING" in out and "unfiltered fallback" in out
    assert "fasteners" in out


# ---- category stamping + per-category run_once grouping ----

def use_stage6_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    for slug in ("drills", "fasteners"):
        with open(os.path.join(root, slug + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump({"fields": []}, f)
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    reg_path = os.path.join(root, "registry.json")
    with open(reg_path, "w", encoding="utf-8") as f:
        json.dump(REGISTRY, f, ensure_ascii=False)
    monkeypatch.setattr(hx, "REGISTRY_PATH", reg_path)
    hx.ensure_dirs()
    return root


def drop_payload(request_id, payload):
    hx.ensure_dirs()
    envelope = {"request_id": request_id,
                "received_at": "2026-01-01T00:00:00",
                "payload": payload}
    with open(os.path.join(hx.REQUEST_DIR, request_id + ".json"), "w",
              encoding="utf-8") as f:
        json.dump(envelope, f)


def test_process_batch_stamps_resolved_category(monkeypatch, tmp_path):
    use_stage6_dirs(monkeypatch, tmp_path)
    rid = "900001-stamp"
    batch = [{"request_id": rid, "payload": payload_with(
        breadcrumb=["Крепёж"])}]

    def runner(_prompt_file):
        return True, json.dumps({rid: []}), ""

    outcomes = hx.process_batch(batch, {"fields": []}, runner=runner,
                                category="fasteners")
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        assert json.load(f)["category"] == "fasteners"


def test_run_once_groups_by_resolved_category(monkeypatch, tmp_path):
    use_stage6_dirs(monkeypatch, tmp_path)
    monkeypatch.setattr(hx, "BATCH_SIZE", 10)
    drop_payload("900001-dr", payload_with(breadcrumb=["Свёрла"]))
    drop_payload("900001-fa", payload_with(breadcrumb=["Крепёж болты"]))

    def runner(_prompt_file):
        return True, json.dumps({"900001-dr": [], "900001-fa": []}), ""

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 2 and summary["errors"] == 0
    for rid, slug in (("900001-dr", "drills"), ("900001-fa", "fasteners")):
        with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
                  encoding="utf-8") as f:
            assert json.load(f)["category"] == slug
