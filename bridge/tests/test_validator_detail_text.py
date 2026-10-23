"""Validator rules 10-11: DETAIL_TEXT template guards.

Rule 10: the owner removed the «Преимущества» block from the DETAIL_TEXT
"Polnoe opisanie" template — a value with such an <h2> heading is a soft
flag. Rule 11: every item of the «Сферы применения» list must start with
a capital letter — a lowercase first letter is a soft flag. Both guards
are DETAIL_TEXT-only (never PROP[468]) and soft: values are kept for
human review, never stripped or dropped.

Acceptance: docker compose run --rm bridge python -m pytest
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validator import (  # noqa: E402
    DETAIL_TEXT_ADVANTAGES_REVIEW_NOTE,
    DETAIL_TEXT_LIST_CASE_REVIEW_NOTE,
    is_detail_text,
    validate_fill_plan,
)

SNAPSHOT = {
    "card_id": "900004",
    "fields": [
        {"label": "Полное описание", "field_id": "DETAIL_TEXT",
         "type": "textarea", "options": None, "value": "",
         "locked": False},
        {"label": "Особенности", "field_id": "PROP[468][n0]",
         "type": "textarea", "options": None, "value": "",
         "locked": False},
    ],
}

PROFILE = {
    "fields": [
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
        {"name": "Особенности", "code": "PROP[468]",
         "value_type": "html_text", "examples": []},
    ],
}

SOURCE = ["https://maker.example/spec"]


def detail_item(value):
    return {"field_id": "DETAIL_TEXT", "label": "Полное описание",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}


def spheres_list(items):
    return ('<ul style="text-align: justify;">'
            + "".join("<li>%s</li>" % item for item in items) + "</ul>")


def test_detail_text_advantages_section_flagged_for_review():
    """DETAIL_TEXT with a «Преимущества» h2 -> soft flag, kept."""
    value = (
        '<p style="text-align: justify;">Бур — инструмент для сверления.</p>'
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        + spheres_list(["Монтаж металлоконструкций.", "Сборка мебели."])
        + '<h2 style="text-align: justify;">Преимущества</h2>'
        + spheres_list(["Прочный корпус.", "Защитное покрытие."])
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert DETAIL_TEXT_ADVANTAGES_REVIEW_NOTE in item["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["detail_text_advantages_section"]


def test_new_template_shape_passes_rule_10():
    """Intro + Сферы применения + Размеры table, no Преимущества -> clean."""
    value = (
        '<p style="text-align: justify;">Бур — инструмент для сверления.</p>'
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        + spheres_list(["Монтаж металлоконструкций.", "Сборка мебели.",
                        "Ремонт техники.", "Строительство каркасов.",
                        "Производство оборудования."])
        + '<h2 style="text-align: justify;">Размеры</h2>'
        '<table border="1" cellpadding="1" cellspacing="1" '
        'style="width: 100%;"><tr><td>Диаметр, мм</td><td>8</td></tr>'
        "</table>"
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_spheres_lowercase_item_flagged_for_review():
    """Lowercase first letter in a Сферы применения <li> -> soft flag."""
    value = (
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        + spheres_list(["Монтаж металлоконструкций.",
                        "сборка мебели."])
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert DETAIL_TEXT_LIST_CASE_REVIEW_NOTE in item["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["detail_text_list_item_lowercase"]


def test_spheres_uppercase_and_quoted_item_passes():
    """Uppercase items, incl. a leading-« quote, stay clean."""
    value = (
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        + spheres_list(["Монтаж металлоконструкций.",
                        "«Сборка» мебели."])
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_lowercase_only_in_second_ul_still_flagged():
    """Several <ul> blocks before the next <h2> all belong to the section."""
    value = (
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        + spheres_list(["Монтаж металлоконструкций."])
        + spheres_list(["сборка мебели."])
        + '<h2 style="text-align: justify;">Размеры</h2>'
        '<table border="1"><tr><td>Диаметр, мм</td><td>8</td></tr></table>'
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is True
    assert result["forced_review"][0]["reasons"] == [
        "detail_text_list_item_lowercase"]


def test_lowercase_outside_spheres_section_passes():
    """A lowercase <li> after a different <h2> is not the guard's scope."""
    value = (
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        + spheres_list(["Монтаж металлоконструкций."])
        + '<h2 style="text-align: justify;">Дополнительно</h2>'
        + spheres_list(["сборка мебели."])
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_lowercase_list_without_section_passes():
    """Absent «Сферы применения» heading -> rule 11 does not fire."""
    value = spheres_list(["монтаж металлоконструкций."])
    result = validate_fill_plan({"items": [detail_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_features_lowercase_items_not_flagged_by_rule_11():
    """Scope pin: PROP[468] lowercase <li> items never trip rule 11."""
    value = ('<ul style="text-align: justify;">'
             "<li>Применяется для фиксации контейнеров.</li>"
             "<li>стальной корпус с защитным покрытием.</li>"
             "</ul>")
    item = {"field_id": "PROP[468][n0]", "label": "Особенности",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []
def test_features_advantages_heading_not_flagged_by_rule_10():
    """Scope pin: PROP[468] with a «Преимущества» h2 never trips rule 10."""
    value = ('<ul style="text-align: justify;">'
             "<li>Применяется для фиксации контейнеров.</li>"
             "</ul>"
             '<h2 style="text-align: justify;">Преимущества</h2>'
             '<ul style="text-align: justify;">'
             "<li>Стальной корпус.</li></ul>")
    item = {"field_id": "PROP[468][n0]", "label": "Особенности",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    for forced in result["forced_review"]:
        assert "detail_text_advantages_section" not in forced["reasons"]
        assert "detail_text_list_item_lowercase" not in forced["reasons"]


def test_is_detail_text_matching():
    assert is_detail_text("DETAIL_TEXT", "Полное описание") is True
    assert is_detail_text("DETAIL_TEXT", "") is True
    assert is_detail_text("PROP[31][n0]", "Полное описание") is True
    assert is_detail_text("PROP[468][n0]", "Особенности") is False
    assert is_detail_text("PROP[31][n0]", "Диаметр (мм)") is False
