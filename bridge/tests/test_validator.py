"""Stage 4 hard-validator tests (run in Docker; host venv has no deps).

Acceptance: docker compose run --rm bridge python -m pytest
Covers both hard rules with one seeded negative case each, plus the
locked-field strip and empty-value drop.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validator import (  # noqa: E402
    build_field_index,
    is_locked,
    normalize_prop_key,
    validate_fill_plan,
)

SNAPSHOT = {
    "card_id": "900001",
    "fields": [
        {"label": "Диаметр (мм)", "field_id": "PROP[31][n0]",
         "type": "text", "options": None, "value": "", "locked": False},
        {"label": "Единицы измерения", "field_id": "PROP[33][n0]",
         "type": "select",
         "options": [{"value": "12", "text": "шт"},
                     {"value": "13", "text": "уп"}],
         "value": "", "locked": False},
        {"label": "Наименование", "field_id": "NAME",
         "type": "text", "options": None, "value": "Drill",
         "locked": True},
        {"label": "Артикул", "field_id": "PROP[104][n0]",
         "type": "text", "options": None, "value": "202367",
         "locked": True},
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


def good_diameter_item():
    return {"field_id": "PROP[31][n0]", "label": "Диаметр (мм)",
            "value": "13,8", "source_url": ["https://maker.example/spec"],
            "confidence": 0.9, "needs_manual_review": False}


def test_valid_item_passes_untouched():
    result = validate_fill_plan({"items": [good_diameter_item()]},
                                SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1
    item = result["items"][0]
    assert item["needs_manual_review"] is False
    assert result["forced_review"] == []
    assert result["stripped_locked"] == []
    assert result["dropped"] == []


def test_seeded_negative_unsourceable_fact_forced_to_review():
    """Seeded negative #1: no source_url -> needs_manual_review."""
    item = good_diameter_item()
    item["source_url"] = []
    item["note"] = "could not find any source, best guess"
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1
    assert result["items"][0]["needs_manual_review"] is True
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["field_id"] == "PROP[31][n0]"
    assert "missing_source" in forced[0]["reasons"]


def test_seeded_negative_out_of_options_forced_to_review():
    """Seeded negative #2: select value outside options -> review."""
    item = {"field_id": "PROP[33][n0]", "label": "Единицы измерения",
            "value": "коробка", "source_url": ["https://shop.example/p"],
            "confidence": 0.8, "needs_manual_review": False}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1
    assert result["items"][0]["needs_manual_review"] is True
    forced = result["forced_review"]
    assert len(forced) == 1
    assert "select_value_not_in_options" in forced[0]["reasons"]


def test_select_value_matching_option_text_passes():
    item = {"field_id": "PROP[33][n0]", "label": "Единицы измерения",
            "value": "шт", "source_url": ["https://shop.example/p"],
            "confidence": 0.75, "needs_manual_review": False}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False


def test_locked_fields_stripped():
    items = [
        {"field_id": "NAME", "label": "Наименование", "value": "X",
         "source_url": ["https://x.example"], "confidence": 1.0,
         "needs_manual_review": False},
        {"field_id": "PROP[104][n0]", "label": "Артикул", "value": "Y",
         "source_url": ["https://x.example"], "confidence": 1.0,
         "needs_manual_review": False},
        good_diameter_item(),
    ]
    result = validate_fill_plan({"items": items}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1
    assert result["items"][0]["field_id"] == "PROP[31][n0]"
    assert sorted(result["stripped_locked"]) == ["NAME", "PROP[104][n0]"]


def test_empty_value_dropped():
    item = good_diameter_item()
    item["value"] = "   "
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"] == []
    assert len(result["dropped"]) == 1
    assert result["dropped"][0]["reason"] == "empty_value"


def test_confidence_coerced_and_clamped():
    item = good_diameter_item()
    item["confidence"] = "not-a-number"
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["confidence"] == 0.0
    item2 = good_diameter_item()
    item2["confidence"] = 7.5
    result2 = validate_fill_plan({"items": [item2]}, SNAPSHOT, PROFILE)
    assert result2["items"][0]["confidence"] == 1.0


def test_is_locked_helpers():
    assert is_locked("NAME", "whatever") is True
    assert is_locked("CODE", "whatever") is True
    assert is_locked("PROP[359][n0]", "Штрих код") is True
    assert is_locked("PROP[359][n0]", "Штрих код", snapshot_locked=False) is True
    assert is_locked("PROP[31][n0]", "Диаметр (мм)") is False
    assert normalize_prop_key("PROP[32][n0]") == "PROP[32]"
    assert normalize_prop_key("DETAIL_TEXT") == "DETAIL_TEXT"


def test_profile_examples_backfill_select_options():
    snapshot = {"card_id": "1", "fields": [
        {"label": "Тип хвостовика", "field_id": "PROP[299][n0]",
         "type": "select", "options": [], "value": "", "locked": False}]}
    profile = {"extra_fields": [
        {"label": "Тип хвостовика", "code": "PROP[299]",
         "value_type": "select",
         "examples": ["Цилиндрический", "Конусный"]}]}
    index = build_field_index(snapshot, profile)
    assert "конусный" in [o.casefold() for o in
                          index["PROP[299][n0]"]["options"]]
    bad = {"field_id": "PROP[299][n0]", "value": "SDS-plus",
           "source_url": ["https://x.example"], "confidence": 0.6,
           "needs_manual_review": False}
    result = validate_fill_plan({"items": [bad]}, snapshot, profile)
    assert result["items"][0]["needs_manual_review"] is True


def test_legit_quantity_components_label_survives():
    """Reviewer item 2: free-substring lock must not strip fillable fields.

    "Quantity of components" (chemistry PROP[516]) starts with the same
    word as the locked STOCK label but is a real fillable select.
    """
    snapshot = {"card_id": "1", "fields": [
        {"label": "Количество компонентов", "field_id": "PROP[516][n0]",
         "type": "select", "options": ["1", "2"], "value": "",
         "locked": False}]}
    item = {"field_id": "PROP[516][n0]",
            "label": "Количество компонентов",
            "value": "2", "source_url": ["https://maker.example/x"],
            "confidence": 0.9, "needs_manual_review": False}
    result = validate_fill_plan({"items": [item]}, snapshot, None)
    assert len(result["items"]) == 1
    assert result["items"][0]["needs_manual_review"] is False
    assert result["stripped_locked"] == []
    assert result["forced_review"] == []


def test_strict_lock_matching():
    """Reviewer item 2: exact-or-suffix lock, trailing units dropped."""
    # Still stripped: fixed ids, locked PROP codes, canonical labels.
    assert is_locked("NAME", "whatever") is True
    assert is_locked("PROP[104][n0]", "Артикул") is True
    assert is_locked("PROP[359][n0]", "Штрих код") is True
    assert is_locked("PROP[359][n0]", "Штрих-код") is True
    assert is_locked("PROP[900][n0]", "Остаток (шт)") is True
    assert is_locked("PROP[900][n0]", "Количество, шт") is True
    assert is_locked("PROP[900][n0]", "товар: артикул") is True
    # Survivors: legit fields sharing a word stem with a locked label.
    assert is_locked("PROP[516][n0]", "Количество компонентов") is False
    assert is_locked("PROP[516][n0]", "Количество компонентов",
                     snapshot_locked=False) is False
    assert is_locked("PROP[31][n0]", "Диаметр (мм)") is False


def test_seeded_negative_hallucinated_field_id_forced_to_review():
    """Seeded negative #3: field_id absent from snapshot -> review."""
    item = good_diameter_item()
    item["field_id"] = "PROP[999][n0]"
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1
    assert result["items"][0]["needs_manual_review"] is True
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["field_id"] == "PROP[999][n0]"
    assert "unknown_field_id" in forced[0]["reasons"]


def test_prop_key_without_suffix_is_not_hallucinated():
    """Agents may drop the [n0] suffix: PROP[31] for PROP[31][n0] is fine."""
    item = good_diameter_item()
    item["field_id"] = "PROP[31]"
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1
    assert result["items"][0]["needs_manual_review"] is False
