"""Brand dictionary tests: harvest owner-entered brands + id attachment.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: pure stdlib logic over seeded snapshots and tmp dict files.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import brand_dict as bd  # noqa: E402


BRAND_FIELD = {"label": "Бренд:", "field_id": "PROP[32][267582:32]",
               "type": "text", "options": None, "value": "73323",
               "display_value": "RUKO"}


def test_is_brand_field_by_label_and_code():
    assert bd.is_brand_field(BRAND_FIELD) is True
    assert bd.is_brand_field({"label": "Бренд", "field_id": "X"}) is True
    # Relabeled snapshot: drills-contract PROP[32] still matches.
    assert bd.is_brand_field({"label": "Vendor", "field_id": "PROP[32][n0]"})
    assert bd.is_brand_field({"label": "Диаметр (мм)",
                              "field_id": "PROP[31][n0]"}) is False
    assert bd.is_brand_field({}) is False
    assert bd.is_brand_field(None) is False


def test_harvest_pairs_needs_id_and_display_text():
    fields = [dict(BRAND_FIELD),
              {"label": "Бренд:", "field_id": "PROP[32][n0]",
               "type": "text", "value": "0", "display_value": "RUKO"},
              {"label": "Бренд:", "field_id": "PROP[32][n0]",
               "type": "text", "value": "", "display_value": "RUKO"},
              {"label": "Бренд:", "field_id": "PROP[32][n0]",
               "type": "text", "value": "73323"},  # no display text
              {"label": "Диаметр (мм):", "field_id": "PROP[31][n0]",
               "type": "text", "value": "73323", "display_value": "x"}]
    assert bd.harvest_pairs(fields) == [("RUKO", 73323)]
    assert bd.harvest_pairs([]) == []
    assert bd.harvest_pairs(None) == []


def test_upsert_case_insensitive_preserves_first_casing():
    brands = {}
    assert bd.upsert_brand(brands, "RUKO", 73323) is True
    assert bd.upsert_brand(brands, "ruko", 73323) is False  # no change
    assert list(brands) == ["RUKO"]
    assert bd.upsert_brand(brands, "  Ruko ", 99999) is True  # id changed
    assert brands["RUKO"]["id"] == 99999
    assert "updated_at" in brands["RUKO"]
    assert bd.upsert_brand(brands, "", 1) is False
    assert bd.upsert_brand(brands, "X", None) is False


def test_load_tolerates_missing_corrupt_and_flat_shapes(tmp_path):
    missing = str(tmp_path / "nope.json")
    assert bd.load_brand_dict(missing) == {"brands": {}}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert bd.load_brand_dict(str(bad)) == {"brands": {}}
    flat = tmp_path / "flat.json"
    flat.write_text(json.dumps({"brands": {"RUKO": 73323, "junk": "x"}}),
                    encoding="utf-8")
    assert bd.load_brand_dict(str(flat))["brands"]["RUKO"]["id"] == 73323
    assert "junk" not in bd.load_brand_dict(str(flat))["brands"]


def test_save_load_roundtrip(tmp_path):
    path = str(tmp_path / "sub" / "brand_dict.json")
    bd.save_brand_dict(path, {"brands": {"RUKO": {"id": 73323,
                                                 "updated_at": "t"}}})
    assert bd.load_brand_dict(path)["brands"]["RUKO"]["id"] == 73323


def test_harvest_payload_writes_only_on_change(tmp_path):
    path = str(tmp_path / "brand_dict.json")
    payload = {"card_id": "267582", "fields": [dict(BRAND_FIELD)]}
    report = bd.harvest_payload(payload, path)
    assert (report["added"], report["updated"]) == (1, 0)
    assert os.path.isfile(path)
    mtime = os.path.getmtime(path)
    report2 = bd.harvest_payload(payload, path)
    assert (report2["added"], report2["updated"]) == (0, 0)
    assert os.path.getmtime(path) == mtime  # untouched, no churn
    # Owner re-links the brand to another element: id updates.
    changed = {"card_id": "267582", "fields": [
        {"label": "Бренд:", "field_id": "PROP[32][267582:32]",
         "type": "text", "value": "80000", "display_value": "ruko"}]}
    report3 = bd.harvest_payload(changed, path)
    assert (report3["added"], report3["updated"]) == (0, 1)
    assert bd.load_brand_dict(path)["brands"]["RUKO"]["id"] == 80000
    # Snapshot without a usable brand: no file created.
    empty_path = str(tmp_path / "empty.json")
    report4 = bd.harvest_payload({"card_id": "1", "fields": []}, empty_path)
    assert (report4["added"], report4["updated"]) == (0, 0)
    assert not os.path.exists(empty_path)


def test_brand_id_for_case_insensitive():
    data = {"brands": {"RUKO": {"id": 73323, "updated_at": "t"}}}
    assert bd.brand_id_for("ruko", data) == 73323
    assert bd.brand_id_for("  RUKO ", data) == 73323
    assert bd.brand_id_for("Bosch", data) is None
    assert bd.brand_id_for("RUKO", {}) is None


def test_attach_brand_ids_attaches_without_overwriting():
    snapshot_fields = [dict(BRAND_FIELD),
                       {"label": "Диаметр (мм):", "field_id": "PROP[31][n0]",
                        "type": "text", "value": ""}]
    data = {"brands": {"RUKO": {"id": 73323, "updated_at": "t"}}}
    items = [
        {"field_id": "PROP[32][267582:32]", "value": "ruko",
         "source_url": ["https://maker.example/ruko"], "confidence": 0.9},
        {"field_id": "PROP[32][267582:32]", "value": "Bosch",
         "source_url": ["https://x.example"], "confidence": 0.8},
        {"field_id": "PROP[31][n0]", "value": "RUKO",
         "source_url": ["https://x.example"], "confidence": 0.8},
        {"field_id": "PROP[32][267582:32]", "value": "RUKO",
         "value_id": 111, "source_url": ["https://x.example"],
         "confidence": 0.9},
    ]
    before = json.dumps(items)
    out, count = bd.attach_brand_ids(items, snapshot_fields, data)
    assert count == 1
    assert out[0]["value_id"] == 73323
    assert "value_id" not in out[1]  # unknown name: stays as today
    assert "value_id" not in out[2]  # non-brand field untouched
    assert out[3]["value_id"] == 111  # existing id kept
    assert json.dumps(items) == before  # inputs never mutated


def test_attach_brand_ids_empty_dict_passthrough():
    items = [{"field_id": "PROP[32][n0]", "value": "RUKO",
              "source_url": ["https://x.example"]}]
    out, count = bd.attach_brand_ids(items, [dict(BRAND_FIELD)],
                                     {"brands": {}})
    assert count == 0
    assert out == items
