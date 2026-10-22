"""Stage 4 executor tests: batching, idempotency, retry, validation wiring.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402


SNAPSHOT = {
    "card_id": "900001",
    "fields": [
        {"label": "Drill set", "field_id": "NAME", "type": "text",
         "options": None, "value": "Drill set 4-12mm", "locked": True},
        {"label": "Артикул", "field_id": "PROP[104][n0]", "type": "text",
         "options": None, "value": "202367", "locked": True},
        {"label": "Диаметр (мм)", "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False},
        {"label": "Единицы измерения", "field_id": "PROP[33][n0]",
         "type": "select",
         "options": [{"value": "12", "text": "шт"},
                     {"value": "13", "text": "уп"}],
         "value": "", "locked": False},
    ],
}

PROFILE = {
    "fields": [
        {"name": "Диаметр (мм)", "code": "PROP[31]",
         "value_type": "number", "examples": ["13,8"]},
        {"name": "Единицы измерения", "code": "PROP[33]",
         "value_type": "select", "examples": ["уп", "шт"]},
    ],
}


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    profile_path = os.path.join(root, "drills.json")
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(PROFILE, f)
    monkeypatch.setattr(hx, "PROFILE_PATH", profile_path)
    # Stage 6: isolate the category globals too, so run_once() resolves
    # against the fixture profile (no category_hint -> fallback drills).
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    hx.ensure_dirs()
    return root


def drop_request(request_id, payload=None):
    hx.ensure_dirs()
    envelope = {"request_id": request_id, "received_at": "2026-01-01T00:00:00",
                "payload": payload if payload is not None else dict(SNAPSHOT)}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return path


def stub_ok(items_by_rid, seen=None):
    def runner(_prompt_file):
        if seen is not None:
            seen.append(1)
        return True, json.dumps(items_by_rid), ""
    return runner


def test_batch_fields_omits_locked():
    fields = hx.batch_fields(SNAPSHOT)
    ids = [f["field_id"] for f in fields]
    assert "NAME" not in ids
    assert "PROP[104][n0]" not in ids
    assert "PROP[31][n0]" in ids
    ident = hx.identity_of(SNAPSHOT)
    assert ident == {"name": "Drill set 4-12mm", "article": "202367"}


def test_process_batch_validates_before_writing(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    rid = "900001-abc"
    agent_items = {rid: [
        {"field_id": "PROP[31][n0]", "value": "13,8",
         "source_url": ["https://maker.example/spec"], "confidence": 0.9,
         "needs_manual_review": False},
        {"field_id": "NAME", "value": "HACKED NAME",  # locked: stripped
         "source_url": ["https://x.example"], "confidence": 1.0,
         "needs_manual_review": False},
        {"field_id": "PROP[33][n0]", "value": "коробка",  # bad option
         "source_url": ["https://shop.example/p"], "confidence": 0.8,
         "needs_manual_review": False},
    ]}
    batch = [{"request_id": rid, "payload": dict(SNAPSHOT)}]
    outcomes = hx.process_batch(batch, PROFILE, runner=stub_ok(agent_items))
    assert outcomes[rid]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid + ".json"),
              encoding="utf-8") as f:
        result = json.load(f)
    items = {i["field_id"]: i for i in result["fill_plan"]["items"]}
    assert "NAME" not in items  # stripped, never in a result file
    assert items["PROP[31][n0]"]["needs_manual_review"] is False
    assert items["PROP[33][n0]"]["needs_manual_review"] is True
    assert (result["validation"]["stripped_locked"] == ["NAME"])
    assert result["agent_items_raw"] == agent_items[rid]


def test_retry_once_then_error(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    calls = []

    def failing(_prompt_file):
        calls.append(1)
        return False, "", "boom"

    batch = [{"request_id": "900001-retry", "payload": dict(SNAPSHOT)}]
    outcomes = hx.process_batch(batch, PROFILE, runner=failing)
    assert outcomes["900001-retry"]["ok"] is False
    assert outcomes["900001-retry"]["invocations"] == hx.MAX_ATTEMPTS == 2
    assert len(calls) == 2
    assert not os.path.exists(os.path.join(hx.RESULT_DIR,
                                           "900001-retry.json"))


def test_retry_recovers_on_second_attempt(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    rid = "900001-flaky"
    calls = []

    def flaky(_prompt_file):
        calls.append(1)
        if len(calls) == 1:
            return False, "", "transient"
        return True, json.dumps({rid: []}), ""

    outcomes = hx.process_batch([{"request_id": rid,
                                  "payload": dict(SNAPSHOT)}],
                                PROFILE, runner=flaky)
    assert outcomes[rid]["ok"] is True
    assert len(calls) == 2


def test_run_once_idempotent_and_batches(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    monkeypatch.setattr(hx, "BATCH_SIZE", 1)
    drop_request("900001-one")
    drop_request("900001-two")
    seen = []
    summary = hx.run_once(runner=stub_ok({"900001-one": [], "900001-two": []},
                                         seen))
    assert summary == {"pending": 2, "done": 2, "errors": 0,
                       "invocations": 2, "elapsed_s": summary["elapsed_s"]}
    assert len(seen) == 2  # one opencode invocation per batch
    # Second run: both done, runner must not be called again.
    seen.clear()
    summary2 = hx.run_once(runner=stub_ok({}, seen))
    assert summary2["done"] == 0 and summary2["pending"] == 0
    assert seen == []


def test_run_once_error_status_leaves_no_result(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    drop_request("900001-bad")

    def bad_output(_prompt_file):
        return True, "not json at all", ""

    summary = hx.run_once(runner=bad_output)
    assert summary["errors"] == 1
    status = hx.read_status("900001-bad")
    assert status["state"] == "error"
    assert "unparseable" in (status["error"] or "")
    assert not os.path.isfile(os.path.join(hx.RESULT_DIR, "900001-bad.json"))


def test_batch_temp_file_is_writable(tmp_path, monkeypatch):
    path = hx.batch_temp_file()
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        assert os.path.isfile(path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def test_summary_counts_actual_process_calls_per_batch(monkeypatch, tmp_path):
    """Reviewer item 1: one `opencode run` call serving 3 requests counts
    as 1 invocation in the summary, not 3."""
    use_dirs(monkeypatch, tmp_path)
    monkeypatch.setattr(hx, "BATCH_SIZE", 10)
    drop_request("900001-a")
    drop_request("900001-b")
    drop_request("900001-c")
    seen = []
    items = {"900001-a": [], "900001-b": [], "900001-c": []}
    summary = hx.run_once(runner=stub_ok(items, seen))
    assert summary["pending"] == 3
    assert summary["done"] == 3 and summary["errors"] == 0
    assert len(seen) == 1  # a single batch = a single process call
    assert summary["invocations"] == 1
    for rid in items:
        assert hx.read_status(rid)["invocations"] == 1


def test_pending_requests_sorted_by_received_at(monkeypatch, tmp_path):
    """Reviewer item 4: processing order is chronological by received_at,
    not filename order."""
    use_dirs(monkeypatch, tmp_path)
    hx.ensure_dirs()
    for rid, stamp in [("900001-late", "2026-03-03T00:00:00+00:00"),
                       ("900001-early", "2026-01-01T00:00:00+00:00"),
                       ("900001-mid", "2026-02-02T00:00:00+00:00")]:
        envelope = {"request_id": rid, "received_at": stamp,
                    "payload": dict(SNAPSHOT)}
        with open(os.path.join(hx.REQUEST_DIR, rid + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(envelope, f)
    order = [item["request_id"] for item in hx.pending_requests()]
    assert order == ["900001-early", "900001-mid", "900001-late"]


CONTRACT_PROFILE = {
    "fields": [
        {"name": "Диаметр (мм)", "code": "PROP[31]",
         "value_type": "number", "examples": ["13,8"]},
        {"name": "Единицы измерения", "code": "PROP[33]",
         "value_type": "select", "examples": ["уп", "шт"]},
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
        {"name": "Особенности товара", "code": "PROP[468]",
         "value_type": "html_text", "examples": []},
        {"name": "ГОСТ", "code": "PROP[29]",
         "value_type": "text", "examples": ["10903-77"]},
    ],
    "extra_fields": [
        {"label": "Материал сверла", "code": "PROP[316]",
         "value_type": "select", "examples": ["Р6М5"]},
    ],
}


def make_big_snapshot(n_filler=420):
    """Snapshot shaped like a REAL card: contract fields (in real-card
    id forms) buried in hundreds of unlocked filler fields carrying
    heavy option lists, plus locked fields."""
    fields = [
        {"label": "Drill", "field_id": "NAME", "type": "text",
         "options": None, "value": "Drill 13.8mm", "locked": True},
        {"label": "Артикул:", "field_id": "PROP[104][n0]", "type": "text",
         "options": None, "value": "202367", "locked": True},
        # contract fields in real-card id/label forms
        {"label": ("BX.hint_replace(BX('hint_31'), 'Только числовые "
                   "значения'); Диаметр (мм):"),
         "field_id": "PROP[31][n0]", "type": "text",
         "options": None, "value": "", "locked": False},
        {"label": "Единицы измерения:", "field_id": "PROP[33][]",
         "type": "select",
         "options": [{"value": str(i), "text": "opt%d" % i}
                     for i in range(9)],
         "value": "", "locked": False},
        {"label": "whatever admin chrome", "field_id": "DETAIL_TEXT",
         "type": "textarea", "options": None, "value": "<p>x</p>",
         "locked": False},
        {"label": "Особенности товара:",
         "field_id": "PROP_468__304065_468__VALUE__TEXT_",
         "type": "textarea", "options": None, "value": "<ul><li>y</li></ul>",
         "locked": False},
        # code unknown, label matches contract ("ГОСТ")
        {"label": "ГОСТ:", "field_id": "WEIRD_ID_1", "type": "text",
         "options": None, "value": "", "locked": False},
        {"label": "Материал сверла:", "field_id": "PROP[316][]",
         "type": "select-multiple",
         "options": [{"value": str(i), "text": "alloy%d" % i}
                     for i in range(35)],
         "value": "", "locked": False},
    ]
    for i in range(n_filler):
        fields.append({
            "label": "Filler field %d:" % i,
            "field_id": "PROP[%d][n0]" % (900 + i), "type": "select",
            "options": [{"value": str(j), "text": "f%d-o%d" % (i, j)}
                        for j in range(10)],
            "value": "", "locked": False})
    # heavy-option red herrings that must NOT travel
    fields.append({"label": "Разделы:", "field_id": "IBLOCK_SECTION[]",
                   "type": "select-multiple",
                   "options": [{"value": str(i), "text": "sec%d" % i}
                               for i in range(100)],
                   "value": "", "locked": False})
    return {"card_id": "900009", "fields": fields}


def test_norm_label_strips_hints_units_case():
    assert hx.norm_label("Диаметр (мм):") == "диаметр"
    assert hx.norm_label(
        "BX.hint_replace(BX('hint_31'), 'Только числовые'); Диаметр (мм):"
    ) == "диаметр"
    assert hx.norm_label("ГОСТ:") == "гост"
    assert hx.snapshot_code("PROP[32][304065:32]") == "PROP[32]"
    assert hx.snapshot_code("PROP[33][]") == "PROP[33]"
    assert hx.snapshot_code(
        "PROP_468__304065_468__VALUE__TEXT_") == "PROP[468]"
    assert hx.snapshot_code("DETAIL_TEXT") == "DETAIL_TEXT"


def test_norm_label_strips_admin_menu_garbage():
    garbage = (
        "BX.adminMenu.setMinimizedState(true);"
        "BX.adminMenu.registerTopMenu(["
        "{id:'menu1',text:'Menu 1'},{id:'menu2',text:'Menu 2'}]);"
        "BX.adminMenu.registerItem({id:'item1',action:'doFoo(1)'});"
        "Описание:"
    )
    assert hx.norm_label(garbage) == "описание"


def test_norm_label_admin_menu_prefix_with_hint_and_unit():
    assert hx.norm_label(
        "BX.adminMenu.setMinimizedState(false);"
        "BX.hint_replace(BX('hint_31'), 'Только числовые'); Диаметр (мм):"
    ) == "диаметр"


def test_batch_fields_filters_to_contract():
    snapshot = make_big_snapshot()
    assert len(snapshot["fields"]) > 400
    kept = hx.batch_fields(snapshot, CONTRACT_PROFILE)
    ids = [f["field_id"] for f in kept]
    # 6 contract entries survive: 5 code matches + 1 label-only match
    assert len(kept) == 6
    assert "PROP[31][n0]" in ids
    assert "PROP[33][]" in ids
    assert "DETAIL_TEXT" in ids
    assert "PROP_468__304065_468__VALUE__TEXT_" in ids
    assert "WEIRD_ID_1" in ids  # label-matched despite unknown code
    assert "PROP[316][]" in ids
    # no filler / red-herring field travels, so no filler options either
    assert not any("Filler field" in f["label"] for f in kept)
    assert "IBLOCK_SECTION[]" not in ids
    assert "NAME" not in ids  # locked stays omitted
    # options travel ONLY on matched selects
    by_id = {f["field_id"]: f for f in kept}
    assert len(by_id["PROP[33][]"]["options"]) == 9
    assert len(by_id["PROP[316][]"]["options"]) == 35
    assert by_id["PROP[31][n0]"]["options"] is None


def test_batch_field_entry_truncates_giant_labels():
    field = {"field_id": "DETAIL_TEXT", "label": "x" * 5000,
             "type": "textarea", "options": None, "value": "<p>x</p>"}
    entry = hx._batch_field_entry(field)
    assert len(entry["label"]) <= hx.MAX_BATCH_LABEL_CHARS + 1
    assert entry["value"] == "<p>x</p>"  # values never truncated


def test_batch_fields_fallback_on_zero_matches(capsys):
    snapshot = {"card_id": "900008", "fields": [
        {"label": "Drill", "field_id": "NAME", "type": "text",
         "options": None, "value": "x", "locked": True},
        {"label": "Unrelated A:", "field_id": "PROP[901][n0]",
         "type": "text", "options": None, "value": "", "locked": False},
        {"label": "Unrelated B:", "field_id": "PROP[902][n0]",
         "type": "text", "options": None, "value": "", "locked": False},
    ]}
    kept = hx.batch_fields(snapshot, CONTRACT_PROFILE)
    # fallback: every unlocked field kept, locked still omitted
    assert [f["field_id"] for f in kept] == ["PROP[901][n0]",
                                            "PROP[902][n0]"]
    out = capsys.readouterr().out
    assert "WARNING" in out and "unfiltered fallback" in out


def test_build_batch_file_logs_counts_and_size(monkeypatch, tmp_path,
                                               capsys):
    snapshot = make_big_snapshot(n_filler=10)
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-1", "payload": snapshot}],
        CONTRACT_PROFILE, dest)
    out = capsys.readouterr().out
    assert "kept fields per card [6]" in out
    assert "bytes" in out
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    assert len(doc["batch"][0]["fields"]) == 6
    # identity block and locked_note untouched
    assert doc["batch"][0]["identity"]["article"] == "202367"
    assert "DO-NOT-PROPOSE" in doc["locked_note"]


def test_batch_fields_always_includes_filled_description():
    """Owner rule: DETAIL_TEXT reaches the batch even when the card already
    carries a value (the plan UI diffs current->proposed; the draft agent
    rewrites it)."""
    snapshot = {"card_id": "267582", "fields": [
        {"label": "admin chrome", "field_id": "DETAIL_TEXT",
         "type": "textarea", "options": None,
         "value": "<p>owner-filled description</p>", "locked": False},
        {"label": "Диаметр (мм):", "field_id": "PROP[31][n0]",
         "type": "text", "options": None, "value": "", "locked": False},
    ]}
    kept = hx.batch_fields(snapshot, CONTRACT_PROFILE)
    by_id = {f["field_id"]: f for f in kept}
    assert by_id["DETAIL_TEXT"]["value"] == "<p>owner-filled description</p>"


def test_batch_fields_always_includes_filled_features_verbatim():
    """Owner rule: PROP[468] reaches the batch even when filled; the
    executor never rewrites description HTML itself (dealer-plate stripping
    lives in tools/extract_cards.py at profile-build time, untouched)."""
    value = "<ul><li>owner-filled body</li></ul>"
    snapshot = {"card_id": "267582", "fields": [
        {"label": "Особенности товара:",
         "field_id": "PROP_468__267582_468__VALUE__TEXT_",
         "type": "textarea", "options": None, "value": value,
         "locked": False},
        {"label": "Диаметр (мм):", "field_id": "PROP[31][n0]",
         "type": "text", "options": None, "value": "", "locked": False},
    ]}
    kept = hx.batch_fields(snapshot, CONTRACT_PROFILE)
    by_id = {f["field_id"]: f for f in kept}
    assert (by_id["PROP_468__267582_468__VALUE__TEXT_"]["value"] == value)


def test_process_batch_attaches_brand_id_from_dict(monkeypatch, tmp_path):
    """Seeded dict + seeded snapshot: a brand proposal matching the
    dictionary (case-insensitively) gets value_id; an unknown brand
    passes through exactly as today (no value_id)."""
    use_dirs(monkeypatch, tmp_path)
    dict_path = os.path.join(str(tmp_path), "brand_dict.json")
    with open(dict_path, "w", encoding="utf-8") as f:
        json.dump({"brands": {"RUKO": {"id": 73323,
                                       "updated_at": "2026-09-22T00:00:00"}}},
                  f)
    monkeypatch.setattr(hx, "BRAND_DICT_PATH", dict_path)

    def brand_snapshot():
        return {"card_id": "900001", "fields": [
            {"label": "Бренд:", "field_id": "PROP[32][n0]", "type": "text",
             "options": None, "value": "", "locked": False,
             "note": 'linked/search (popup "..." button sibling)'},
        ]}

    rid_known, rid_unknown = "900001-brand", "900002-brand"
    agent_items = {
        rid_known: [{"field_id": "PROP[32][n0]", "value": "ruko",
                     "source_url": ["https://maker.example/ruko"],
                     "confidence": 0.9, "needs_manual_review": False}],
        rid_unknown: [{"field_id": "PROP[32][n0]", "value": "Bosch",
                       "source_url": ["https://shop.example/bosch"],
                       "confidence": 0.8, "needs_manual_review": False}],
    }
    batch = [{"request_id": rid_known, "payload": brand_snapshot()},
             {"request_id": rid_unknown, "payload": brand_snapshot()}]
    outcomes = hx.process_batch(batch, PROFILE, runner=stub_ok(agent_items))
    assert outcomes[rid_known]["ok"] is True
    assert outcomes[rid_unknown]["ok"] is True
    with open(os.path.join(hx.RESULT_DIR, rid_known + ".json"),
              encoding="utf-8") as f:
        known = json.load(f)
    with open(os.path.join(hx.RESULT_DIR, rid_unknown + ".json"),
              encoding="utf-8") as f:
        unknown = json.load(f)
    assert known["fill_plan"]["items"][0]["value_id"] == 73323
    assert known["brand_ids_attached"] == 1
    assert "value_id" not in unknown["fill_plan"]["items"][0]
    assert unknown["brand_ids_attached"] == 0


META_CONTRACT_PROFILE = {
    "fields": [
        # Code-only entries (no name/label): the [INHERITED] checkbox
        # twins share the TEMPLATE rows' labels, so label-based matching
        # would drag them into the batch. Code-only keeps them out.
        {"code": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
         "value_type": "template_text"},
        {"code": "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
         "value_type": "template_text"},
    ],
}


def meta_seo_snapshot():
    """Real-card SEO rows (card 332824 shapes): TEMPLATE textareas plus
    the [INHERITED] checkbox twins carrying the SAME labels, plus an
    unlocked empty-label row."""
    return {"card_id": "332824", "fields": [
        {"label": "Шаблон META TITLE",
         "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
         "type": "textarea", "options": None,
         "value": " купить в Москве", "locked": False},
        {"label": "Шаблон META TITLE",
         "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][INHERITED]",
         "type": "checkbox", "options": None, "value": True,
         "locked": False},
        {"label": "Шаблон META DESCRIPTION",
         "field_id":
             "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
         "type": "textarea", "options": None,
         "value": "Быстрая доставка по РФ. Звоните 8-800-333-21-68",
         "locked": False},
        {"label": "Шаблон META DESCRIPTION",
         "field_id":
             "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][INHERITED]",
         "type": "checkbox", "options": None, "value": True,
         "locked": False},
        {"label": "",
         "field_id": "CAT_BASE_PRICE_0",
         "type": "text", "options": None, "value": "", "locked": False},
    ]}


def test_contract_sets_skips_code_only_entries_for_labels():
    """A profile entry with no name/label must not plant an empty-string
    label in the contract set (the real snapshot carries 22 unlocked
    empty-label rows that must never match)."""
    codes, labels = hx._contract_sets(META_CONTRACT_PROFILE)
    assert codes == {"IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
                     "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION]"
                     "[TEMPLATE]"}
    assert labels == set()
    assert "" not in labels


def test_batch_fields_keeps_meta_templates_excludes_inherited():
    kept = hx.batch_fields(meta_seo_snapshot(), META_CONTRACT_PROFILE)
    ids = [f["field_id"] for f in kept]
    assert ("IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]" in ids)
    assert ("IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]"
            in ids)
    assert ("IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][INHERITED]"
            not in ids)
    assert ("IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][INHERITED]"
            not in ids)
    assert "CAT_BASE_PRICE_0" not in ids  # empty label never matches
