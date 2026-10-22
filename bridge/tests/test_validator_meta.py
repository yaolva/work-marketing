"""Validator rule 9: META TITLE/DESCRIPTION templates carry exact trailers.

The TITLE template must end with the title suffix; the DESCRIPTION
template must end with the delivery trailer. The [INHERITED] checkbox
twins share the same labels but must NEVER match (code-only match).
All flags are soft: values are kept for human review.

Acceptance: docker compose run --rm bridge python -m pytest
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validator import (  # noqa: E402
    META_DESCRIPTION_REVIEW_NOTE,
    META_TITLE_REVIEW_NOTE,
    is_meta_description_field,
    is_meta_title_field,
    validate_fill_plan,
)

SNAPSHOT = {
    "card_id": "900003",
    "fields": [
        {"label": "Шаблон META TITLE",
         "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
         "type": "textarea", "options": None, "value": "",
         "locked": False},
        {"label": "Шаблон META TITLE",
         "field_id": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][INHERITED]",
         "type": "checkbox", "options": None, "value": True,
         "locked": False},
        {"label": "Шаблон META DESCRIPTION",
         "field_id":
             "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
         "type": "textarea", "options": None, "value": "",
         "locked": False},
        {"label": "Шаблон META DESCRIPTION",
         "field_id":
             "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][INHERITED]",
         "type": "checkbox", "options": None, "value": True,
         "locked": False},
    ],
}

PROFILE = {
    "fields": [
        {"code": "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
         "value_type": "template_text"},
        {"code": "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
         "value_type": "template_text"},
    ],
}

SOURCE = ["https://maker.example/spec"]

TITLE_ID = "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]"
TITLE_INHERITED = "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][INHERITED]"
DESCRIPTION_ID = "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]"
DESCRIPTION_INHERITED = \
    "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][INHERITED]"


def meta_item(field_id, value):
    return {"field_id": field_id, "label": "Шаблон META",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}


def test_title_missing_suffix_flagged_for_review():
    item = meta_item(TITLE_ID, "Твистлок для контейнеров")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    assert result["items"][0]["needs_manual_review"] is True
    assert META_TITLE_REVIEW_NOTE in result["items"][0]["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["meta_title_missing_suffix"]


def test_title_with_suffix_passes():
    item = meta_item(TITLE_ID, "Твистлок для контейнеров купить в Москве")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_title_suffix_case_and_trailing_space_pass():
    item = meta_item(TITLE_ID, "Твистлок КУПИТЬ В МОСКВЕ   ")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False


def test_description_missing_trailer_flagged_for_review():
    item = meta_item(DESCRIPTION_ID, "Твистлок для контейнеров. "
                                    "Применяется для фиксации дверей.")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    assert result["items"][0]["needs_manual_review"] is True
    assert META_DESCRIPTION_REVIEW_NOTE in result["items"][0]["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["meta_description_missing_trailer"]


def test_description_with_material_and_trailer_passes():
    item = meta_item(DESCRIPTION_ID,
                     "Твистлок для контейнеров. Применяется для фиксации "
                     "дверей морских контейнеров. Материал: сталь. "
                     "Доставка по РФ. Звоните 8-800-333-21-68")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_inherited_twins_never_match():
    """Same labels, boolean values: the INHERITED checkbox rows are not
    META template fields and must stay unflagged by rule 9."""
    items = [dict(meta_item(TITLE_INHERITED, True)),
             dict(meta_item(DESCRIPTION_INHERITED, True))]
    result = validate_fill_plan({"items": items}, SNAPSHOT, PROFILE)
    assert len(result["items"]) == 2
    for item in result["items"]:
        assert item["needs_manual_review"] is False
    assert result["forced_review"] == []
    assert is_meta_title_field(TITLE_INHERITED) is False
    assert is_meta_description_field(DESCRIPTION_INHERITED) is False
    assert is_meta_title_field(TITLE_ID) is True
    assert is_meta_description_field(DESCRIPTION_ID) is True


def test_empty_meta_values_dropped_not_flagged():
    item = meta_item(TITLE_ID, "   ")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"] == []
    assert result["forced_review"] == []
    assert result["dropped"][0]["reason"] == "empty_value"
