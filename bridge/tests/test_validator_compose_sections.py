"""Validator rule 14: compose-parent DETAIL_TEXT must keep its blocks.

Rule 14 fires only when the SNAPSHOT carries owner_compose_parent
truthy and the item is a non-empty DETAIL_TEXT value: the <h2>
headings for advantages and applications are REQUIRED (the
designation-key heading is exemplar-conditional, so its absence
never fires). Soft flag: value kept, note lists the missing
sections in Russian. Companion pin: rule 10 (no advantages block,
the plain-card template) never fires for compose snapshots.
Non-compose DETAIL_TEXT is untouched by rule 14.

Acceptance: docker compose run --rm bridge python -m pytest
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validator import (  # noqa: E402
    COMPOSE_SECTIONS_REVIEW_NOTE,
    _compose_missing_sections,
    exemplar_section_titles,
    is_compose_snapshot,
    validate_fill_plan,
)

FIELDS = [
    {"label": "Полное описание", "field_id": "DETAIL_TEXT",
     "type": "textarea", "options": None, "value": "",
     "locked": False},
]

PROFILE = {
    "fields": [
        {"name": "Полное описание", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
    ],
}

SOURCE = ["https://maker.example/spec"]


def make_snapshot(compose=True):
    snap = {"card_id": "900099",
            "fields": [dict(field) for field in FIELDS]}
    if compose:
        snap["owner_compose_parent"] = True
    return snap


def detail_item(value):
    return {"field_id": "DETAIL_TEXT", "label": "Полное описание",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}


def full_compose_value():
    return (
        '<p style="text-align: justify;">Державка расточная.</p>'
        '<h2 style="text-align: justify;">Расшифровка обозначения</h2>'
        '<p style="text-align: justify;">S — тип державки.</p>'
        '<h2 style="text-align: justify;">Преимущества</h2>'
        '<ul style="text-align: justify;">'
        "<li>Прочный корпус.</li></ul>"
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        '<ul style="text-align: justify;">'
        "<li>Внутреннее растачивание.</li></ul>"
        '<h2 style="text-align: justify;">Размеры</h2>'
        '<table border="1" cellpadding="1" cellspacing="1" '
        'style="width: 100%;"><tr><td>Диаметр, мм</td><td>8</td></tr>'
        "</table>"
    )


def intro_sizes_value():
    """The 334366 failure shape: intro + Размеры + table, no sections."""
    return (
        '<p style="text-align: justify;">Державка расточная — '
        "инструмент для растачивания.</p>"
        '<h2 style="text-align: justify;">Размеры</h2>'
        '<p style="text-align: center;"></p>'
        '<table border="1" cellpadding="1" cellspacing="1" '
        'style="width: 100%;"><tr><td>Диаметр, мм</td><td>8</td></tr>'
        "</table>"
    )


def test_both_sections_missing_flagged_for_review():
    """Compose DETAIL_TEXT without both headings -> soft flag, kept."""
    result = validate_fill_plan(
        {"items": [detail_item(intro_sizes_value())]},
        make_snapshot(compose=True), PROFILE)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert (COMPOSE_SECTIONS_REVIEW_NOTE
            % "Преимущества, Сферы применения") in item["note"]
    forced = result["forced_review"]
    assert len(forced) == 1
    assert forced[0]["reasons"] == ["compose_missing_sections"]


def test_missing_advantages_only():
    """Only the applications heading present -> names advantages."""
    value = (
        '<p style="text-align: justify;">Державка расточная.</p>'
        '<h2 style="text-align: justify;">Сферы применения</h2>'
        '<ul style="text-align: justify;">'
        "<li>Внутреннее растачивание.</li></ul>"
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                make_snapshot(compose=True), PROFILE)
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert item["note"] == COMPOSE_SECTIONS_REVIEW_NOTE % "Преимущества"
    assert result["forced_review"][0]["reasons"] == [
        "compose_missing_sections"]


def test_missing_spheres_only():
    """Only the advantages heading present -> names applications."""
    value = (
        '<p style="text-align: justify;">Державка расточная.</p>'
        '<h2 style="text-align: justify;">Преимущества</h2>'
        '<ul style="text-align: justify;">'
        "<li>Прочный корпус.</li></ul>"
    )
    result = validate_fill_plan({"items": [detail_item(value)]},
                                make_snapshot(compose=True), PROFILE)
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert (COMPOSE_SECTIONS_REVIEW_NOTE
            % "Сферы применения") in item["note"]
    assert result["forced_review"][0]["reasons"] == [
        "compose_missing_sections"]


def test_all_sections_present_stays_clean():
    """Full compose shape -> clean (also pins the rule-10 exemption)."""
    result = validate_fill_plan(
        {"items": [detail_item(full_compose_value())]},
        make_snapshot(compose=True), PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_designation_key_heading_is_optional():
    """No designation-key heading, both required present -> clean."""
    value = full_compose_value().replace(
        '<h2 style="text-align: justify;">Расшифровка обозначения</h2>'
        '<p style="text-align: justify;">S — тип державки.</p>', "")
    assert "Расшифровка" not in value
    result = validate_fill_plan({"items": [detail_item(value)]},
                                make_snapshot(compose=True), PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_non_compose_detail_text_untouched():
    """Same section-less value, plain snapshot -> rule 14 never fires."""
    result = validate_fill_plan(
        {"items": [detail_item(intro_sizes_value())]},
        make_snapshot(compose=False), PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []
    for forced in result["forced_review"]:
        assert "compose_missing_sections" not in forced["reasons"]


def test_is_compose_snapshot():
    assert is_compose_snapshot({"owner_compose_parent": True}) is True
    assert is_compose_snapshot({"owner_compose_parent": False}) is False
    assert is_compose_snapshot({"owner_compose_parent": 0}) is False
    assert is_compose_snapshot({}) is False
    assert is_compose_snapshot(None) is False
    assert is_compose_snapshot("payload") is False


# ---- exemplar-driven rule 14 (generalized) ----

CUSTOM_EXEMPLAR = (
    '<p style="text-align: justify;">Intro paragraph.</p>'
    '<h2 style="text-align: justify;">Характеристики</h2>'
    '<ul style="text-align: justify;"><li>Прочность.</li></ul>'
    '<h2 style="text-align: justify;">Комплектация</h2>'
    '<ul style="text-align: justify;"><li>Кейс.</li></ul>'
    '<h2 style="text-align: justify;">Размеры</h2>'
    '<table border="1"><tr><td>8</td></tr></table>'
)


def custom_value(*sections):
    """DETAIL_TEXT carrying exactly the named h2 sections + a table."""
    parts = ['<p style="text-align: justify;">Intro.</p>']
    for section in sections:
        parts.append('<h2 style="text-align: justify;">%s</h2>' % section)
        parts.append('<ul style="text-align: justify;">'
                     "<li>Item.</li></ul>")
    parts.append('<table border="1"><tr><td>8</td></tr></table>')
    return "".join(parts)


def test_exemplar_section_titles_in_order_deduped():
    assert exemplar_section_titles(CUSTOM_EXEMPLAR) == [
        "Характеристики", "Комплектация", "Размеры"]
    doubled = CUSTOM_EXEMPLAR + \
        '<h2 style="text-align: justify;">характеристики</h2>'
    assert exemplar_section_titles(doubled) == [
        "Характеристики", "Комплектация", "Размеры"]
    assert exemplar_section_titles("") == []
    assert exemplar_section_titles(None) == []
    assert exemplar_section_titles("<p>No headings.</p>") == []


def test_exemplar_missing_names_derived_from_exemplar():
    """Missing set = exemplar h2s absent from the composed value."""
    assert _compose_missing_sections(
        custom_value("Характеристики", "Размеры"),
        CUSTOM_EXEMPLAR) == ["Комплектация"]
    assert _compose_missing_sections(
        custom_value("Размеры"), CUSTOM_EXEMPLAR) == [
        "Характеристики", "Комплектация"]


def test_exemplar_all_present_is_clean_order_insensitive():
    """Extra composed sections ignored, order does not matter."""
    value = custom_value("Размеры", "Комплектация", "Характеристики",
                         "Преимущества")
    assert _compose_missing_sections(value, CUSTOM_EXEMPLAR) == []


def test_exemplar_compare_is_name_normalized():
    """Case/style-attribute/whitespace variations still match."""
    value = ('<p>Intro.</p>'
             '<H2>  характеристики </H2><ul><li>x.</li></ul>'
             '<h2 style="text-align: justify;">КОМПЛЕКТАЦИЯ</h2>'
             '<ul><li>y.</li></ul>'
             '<h2>Размеры</h2><table><tr><td>8</td></tr></table>')
    assert _compose_missing_sections(value, CUSTOM_EXEMPLAR) == []


def test_exemplar_without_h2_requires_nothing():
    assert _compose_missing_sections("<p>Intro.</p>",
                                     "<p>No headings.</p>") == []


def test_no_exemplar_keeps_legacy_pair():
    """None/empty exemplar -> the fixed Преимущества/Сферы pair."""
    assert _compose_missing_sections(intro_sizes_value()) == [
        "Преимущества", "Сферы применения"]
    assert _compose_missing_sections(intro_sizes_value(), "") == [
        "Преимущества", "Сферы применения"]
    assert _compose_missing_sections(intro_sizes_value(), None) == [
        "Преимущества", "Сферы применения"]


def test_validate_with_exemplar_flags_derived_names():
    """Rule 14 through validate_fill_plan: note names the derived block."""
    value = custom_value("Характеристики", "Размеры")
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True), PROFILE,
        exemplar_html=CUSTOM_EXEMPLAR)
    assert len(result["items"]) == 1  # kept, not stripped/dropped
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert (COMPOSE_SECTIONS_REVIEW_NOTE % "Комплектация") in item["note"]
    assert result["forced_review"][0]["reasons"] == [
        "compose_missing_sections"]


def test_validate_with_exemplar_all_present_stays_clean():
    value = custom_value("Характеристики", "Комплектация", "Размеры")
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True), PROFILE,
        exemplar_html=CUSTOM_EXEMPLAR)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_validate_legacy_pair_still_applies_without_exemplar():
    """No exemplar_html kwarg -> old fixed-pair behavior byte-identical."""
    result = validate_fill_plan(
        {"items": [detail_item(intro_sizes_value())]},
        make_snapshot(compose=True), PROFILE)
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert (COMPOSE_SECTIONS_REVIEW_NOTE
            % "Преимущества, Сферы применения") in item["note"]
