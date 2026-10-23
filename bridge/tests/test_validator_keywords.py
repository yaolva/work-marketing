"""Validator rule 12: PROP[506] search-keywords keep+expand guards.

The field is always proposed with as many sourced phrases as possible.
Two soft flags (kept for human review, never stripped/dropped): a
non-empty value with fewer than 5 comma-separated phrases is
"keywords_too_few"; when the snapshot current value is non-empty, every
existing phrase must survive in the proposed value
("keywords_missing_existing", case-insensitive substring check). The
META KEYWORDS template row must never match this guard.

Acceptance: docker compose run --rm bridge python -m pytest
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validator import (  # noqa: E402
    KEYWORDS_MISSING_REVIEW_NOTE,
    KEYWORDS_TOO_FEW_REVIEW_NOTE,
    is_keywords_field,
    validate_fill_plan,
)

KEYWORDS_ID = "PROP[506][332824:506]"
MANGLED_ID = "PROP_506__n0__VALUE__TEXT_"
META_KEYWORDS_ID = "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]"

SNAPSHOT = {
    "card_id": "900005",
    "fields": [
        {"label": "Ключевики для поиска", "field_id": KEYWORDS_ID,
         "type": "text", "options": None, "value": "",
         "locked": False},
        {"label": "Шаблон META KEYWORDS", "field_id": META_KEYWORDS_ID,
         "type": "textarea", "options": None, "value": "",
         "locked": False},
    ],
}

FILLED_SNAPSHOT = {
    "card_id": "900005",
    "fields": [
        {"label": "Ключевики для поиска", "field_id": KEYWORDS_ID,
         "type": "text", "options": None,
         "value": "твистлок полуавтоматический, замок контейнера, twistlock",
         "locked": False},
    ],
}

PROFILE = {
    "fields": [
        {"name": "Ключевики для поиска", "code": "PROP[506]",
         "value_type": "text", "examples": []},
    ],
}

SOURCE = ["https://maker.example/spec"]

SIX_PHRASES = ("твистлок полуавтоматический, замок контейнера полуавтомат, "
               "semi-automatic twistlock, межфитинговый твистлок, "
               "судовой твистлок с тросиком, автоматический замок контейнера")


def keywords_item(value, field_id=KEYWORDS_ID,
                  label="Ключевики для поиска"):
    return {"field_id": field_id, "label": label,
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}


def test_too_few_phrases_flagged_for_review():
    """4 comma-separated phrases -> soft flag, value kept."""
    value = ("твистлок полуавтоматический, замок контейнера, "
             "twistlock, твистлок судовой")
    result = validate_fill_plan({"items": [keywords_item(value)]},
                                SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["value"] == value
    assert item["needs_manual_review"] is True
    assert KEYWORDS_TOO_FEW_REVIEW_NOTE in item["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["keywords_too_few"]


def test_six_phrases_pass():
    """6 phrases with empty current value -> clean."""
    result = validate_fill_plan({"items": [keywords_item(SIX_PHRASES)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_empty_value_dropped_not_flagged():
    """Empty value is dropped (rule 4), rule 12 does not fire."""
    result = validate_fill_plan({"items": [keywords_item("  ")]},
                                SNAPSHOT, PROFILE)
    assert result["items"] == []
    assert result["dropped"] == [
        {"item": keywords_item("  "), "reason": "empty_value"}]
    assert result["forced_review"] == []


def test_mangled_snapshot_id_matched():
    """PROP_506__n0__VALUE__TEXT_ form trips the too-few guard."""
    snapshot = {"card_id": "900005", "fields": [
        {"label": "Ключевики для поиска", "field_id": MANGLED_ID,
         "type": "text", "options": None, "value": "", "locked": False},
    ]}
    value = "твистлок, twistlock, замок контейнера"
    result = validate_fill_plan(
        {"items": [keywords_item(value, field_id=MANGLED_ID)]},
        snapshot, PROFILE)
    assert result["items"][0]["needs_manual_review"] is True
    assert result["forced_review"][0]["reasons"] == ["keywords_too_few"]


def test_bracket_snapshot_id_matched():
    """PROP[506][332824:506] form is the canonical match."""
    assert is_keywords_field(KEYWORDS_ID, "Ключевики для поиска") is True
    result = validate_fill_plan(
        {"items": [keywords_item(SIX_PHRASES, field_id=KEYWORDS_ID)]},
        SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_label_fallback_matched():
    """Unknown id with a «Ключевики для поиска» label still matches."""
    assert is_keywords_field("SOME_TEXT_506",
                             "Ключевики для поиска") is True
    snapshot = {"card_id": "900005", "fields": [
        {"label": "Ключевики для поиска", "field_id": "SOME_TEXT_506",
         "type": "text", "options": None, "value": "", "locked": False},
    ]}
    value = "твистлок, twistlock"
    result = validate_fill_plan(
        {"items": [keywords_item(value, field_id="SOME_TEXT_506")]},
        snapshot, PROFILE)
    assert result["items"][0]["needs_manual_review"] is True
    assert result["forced_review"][0]["reasons"] == ["keywords_too_few"]


def test_meta_keywords_template_row_not_matched():
    """Scope pin: META KEYWORDS row never trips rule 12."""
    assert is_keywords_field(META_KEYWORDS_ID,
                             "Шаблон META KEYWORDS") is False
    value = "twistlock, твистлок"  # only 2 phrases, would flag a keyword field
    item = keywords_item(value, field_id=META_KEYWORDS_ID,
                         label="Шаблон META KEYWORDS")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []
    for forced in result["forced_review"]:
        assert "keywords_too_few" not in forced["reasons"]
        assert "keywords_missing_existing" not in forced["reasons"]


def test_missing_existing_phrase_flagged_for_review():
    """Filled current value losing a phrase -> soft flag, value kept."""
    value = ("замок контейнера, twistlock, твистлок судовой, "
             "semi-automatic twistlock, автоматический замок контейнера, "
             "межфитинговый твистлок")
    result = validate_fill_plan({"items": [keywords_item(value)]},
                                FILLED_SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert KEYWORDS_MISSING_REVIEW_NOTE in item["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["keywords_missing_existing"]


def test_superset_of_existing_passes():
    """All existing phrases kept + additions -> clean."""
    value = ("твистлок полуавтоматический, замок контейнера, twistlock, "
             "судовой твистлок с тросиком, "
             "автоматический замок контейнера, semi-automatic twistlock")
    result = validate_fill_plan({"items": [keywords_item(value)]},
                                FILLED_SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_is_keywords_field_matching():
    assert is_keywords_field("PROP[506][n0]", "Ключевики для поиска") is True
    assert is_keywords_field(MANGLED_ID, "") is True
    assert is_keywords_field("PROP[31][n0]", "Ключевики для поиска") is True
    assert is_keywords_field("PROP[468][n0]", "Особенности") is False
    assert is_keywords_field("DETAIL_TEXT", "Полное описание") is False
    assert is_keywords_field(
        "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
        "Шаблон META TITLE") is False
