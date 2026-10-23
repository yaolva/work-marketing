"""Validator rule 6: PROP[468] "Osobennosti" must be a short feature list.

Regression: the draft prompt lumped PROP[468] with DETAIL_TEXT, so the
model sometimes returns a full description clone (intro <p> + <h2>
sections + table). The validator must NOT hard-fail such items — it
flags them needs_manual_review=true with an explanatory note.

Acceptance: docker compose run --rm bridge python -m pytest
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validator import (  # noqa: E402
    FEATURES_FIRST_LI_REVIEW_NOTE,
    FEATURES_REVIEW_NOTE,
    FEATURES_SIZE_REVIEW_NOTE,
    is_features_field,
    validate_fill_plan,
)

SNAPSHOT = {
    "card_id": "900002",
    "fields": [
        {"label": "Особенности", "field_id": "PROP[468][n0]",
         "type": "textarea", "options": None, "value": "",
         "locked": False},
        {"label": "Полное описание", "field_id": "DETAIL_TEXT",
         "type": "textarea", "options": None, "value": "",
         "locked": False},
    ],
}

PROFILE = {
    "fields": [
        {"name": "Особенности", "code": "PROP[468]",
         "value_type": "html_text", "examples": []},
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
    ],
}

SOURCE = ["https://maker.example/spec"]


def features_item(value):
    return {"field_id": "PROP[468][n0]", "label": "Особенности",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}


def test_features_with_h2_sections_flagged_for_review():
    """Description clone (intro <p> + <h2> + table) -> soft flag, kept."""
    value = (
        '<p style="text-align: justify;">Бур — инструмент для сверления.</p>'
        '<h2 style="text-align: justify;">Преимущества</h2>'
        '<ul style="text-align: justify;">'
        '<li>Применяется для сверления металла.</li></ul>'
        '<table border="1"><tr><td>Диаметр, мм</td><td>8</td></tr></table>'
    )
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert FEATURES_REVIEW_NOTE in item["note"]
    assert FEATURES_SIZE_REVIEW_NOTE in item["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["features_looks_like_description",
                                   "features_contains_sizes"]


def test_features_with_table_only_flagged_for_review():
    value = ('<ul style="text-align: justify;">'
             '<li>Применяется для сверления металла.</li></ul>'
             '<table border="1"><tr><td>Материал</td>'
             '<td>Сталь</td></tr></table>')
    assert len(value) < 1500  # isolate the tag branch, not the length one
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is True
    assert result["forced_review"][0]["reasons"] == [
        "features_looks_like_description"]


def test_overlong_features_without_tags_flagged_for_review():
    value = ("<ul style=\"text-align: justify;\">" +
             "<li>Особенность конструкции номер один</li>" * 60 + "</ul>")
    assert len(value) > 1500
    assert "<h2" not in value and "<table" not in value
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is True


def test_plain_feature_list_passes():
    value = ('<ul style="text-align: justify;">'
             "<li>Применяется для сверления металла.</li>"
             "<li>Подточка главной режущей кромки.</li>"
             "<li>Хвостовик SDS-plus для перфораторов.</li>"
             "<li>Соответствует ГОСТ 22736-77.</li>"
             "</ul>")
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_valid_1200char_feature_list_passes():
    """A long-but-legit list (~1200 chars, no h2/table) stays unflagged."""
    chunk = "<li>Свойство номер %02d — сталь с покрытием, стандарт DIN.</li>"
    n = 0
    while True:
        n += 1
        value = ('<ul style="text-align: justify;">'
                 "<li>Применяется для работ по металлу.</li>" +
                 "".join(chunk % i for i in range(n)) + "</ul>")
        if len(value) >= 1200:
            break
    assert 1000 < len(value) < 1500
    assert "<h2" not in value and "<table" not in value
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_absent_features_dropped_not_flagged():
    """Genuinely absent value -> empty_value drop, no review flag."""
    item = features_item("   ")
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"] == []
    assert result["forced_review"] == []
    assert result["dropped"][0]["reason"] == "empty_value"


def test_full_description_with_h2_not_flagged():
    """The guard is features-only: DETAIL_TEXT keeps its h2 template."""
    value = ('<p style="text-align: justify;">Бур.</p>'
             '<h2 style="text-align: justify;">Сферы применения</h2>'
             '<ul style="text-align: justify;"><li>Прочный</li></ul>')
    item = {"field_id": "DETAIL_TEXT", "label": "Полное описание",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}
    result = validate_fill_plan({"items": [item]}, SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False


def test_is_features_field_matching():
    assert is_features_field("PROP[468][n0]", "Особенности") is True
    assert is_features_field("PROP[468]", "") is True
    assert is_features_field("PROP_468__304065_468__VALUE__TEXT_", "") is True
    assert is_features_field("PROP[999][n0]", "Особенности") is True
    assert is_features_field("PROP[31][n0]", "Диаметр (мм)") is False
    assert is_features_field("DETAIL_TEXT", "Полное описание") is False


def sized_features_item(second_li):
    """First <li> carries the purpose prefix (rule 8 clean); the size
    under test sits in the second <li>, isolating the rule 7 branch."""
    return features_item(
        '<ul style="text-align: justify;">'
        "<li>Применяется для фиксации контейнеров.</li>"
        "<li>%s</li></ul>" % second_li)


def test_features_unit_sizes_flagged_for_review():
    """Unit-adjacent numbers (rule 7) -> soft flag, kept."""
    for second_li in ("Диаметр 8 мм для точной посадки.",
                      "Длина 100 мм, укороченный хвостовик.",
                      "Стенка толщиной 12 мм."):
        result = validate_fill_plan(
            {"items": [sized_features_item(second_li)]}, SNAPSHOT, PROFILE)
        assert len(result["items"]) == 1  # kept, not stripped/dropped
        item = result["items"][0]
        assert item["needs_manual_review"] is True
        assert FEATURES_SIZE_REVIEW_NOTE in item["note"]
        forced = result["forced_review"]
        assert len(forced) == 1
        assert forced[0]["reasons"] == ["features_contains_sizes"]


def test_features_thread_codes_flagged_for_review():
    """Thread codes (rule 7) -> soft flag, kept."""
    for second_li in ("Резьбовой хвостовик М8 под патрон.",
                      "Комплектуется болтами М6х20."):
        result = validate_fill_plan(
            {"items": [sized_features_item(second_li)]}, SNAPSHOT, PROFILE)
        assert result["items"][0]["needs_manual_review"] is True
        assert result["forced_review"][0]["reasons"] == [
            "features_contains_sizes"]


def test_features_standards_and_plain_counts_pass():
    """DIN/ГОСТ/ISO numbers and plain counts are NOT sizes (rule 7)."""
    value = ('<ul style="text-align: justify;">'
             "<li>Применяется для сверления металла.</li>"
             "<li>Соответствует DIN 933.</li>"
             "<li>Изготовлено по ГОСТ 22787-88.</li>"
             "<li>Контроль по ISO 9001, набор из 7 штук.</li>"
             "</ul>")
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_features_first_li_wrong_prefix_flagged_for_review():
    """First <li> without the purpose prefix (rule 8) -> soft flag."""
    value = ('<ul style="text-align: justify;">'
             "<li>Предназначен для фиксации контейнеров.</li>"
             "<li>Сталь с защитным покрытием.</li>"
             "</ul>")
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert FEATURES_FIRST_LI_REVIEW_NOTE in item["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["features_first_li_no_purpose"]


def test_features_first_li_correct_prefix_passes():
    """First <li> starting with the purpose prefix (rule 8) stays clean."""
    value = ('<ul style="text-align: justify;">'
             "<li>Применяется для фиксации контейнеров.</li>"
             "<li>Сталь с защитным покрытием.</li>"
             "</ul>")
    result = validate_fill_plan({"items": [features_item(value)]},
                                SNAPSHOT, PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []
