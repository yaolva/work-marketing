"""Validator rule 14: fixed owner-spec compose blocks.

Rule 14 fires only when the SNAPSHOT carries owner_compose_parent
(or owner_compose_plain) truthy and the item is a non-empty
DETAIL_TEXT value. Owner decision 2026-11-17: the required structure
is FIXED for every compose card (the category exemplar is the
style/wording reference only, never the block source). The six
blocks, in order: intro <p> naming the product, <p class="marked">
note, advantages <h2> with <ul>, applications <h2> with <ul>,
sizes/tech <h2>, sizes/tech <table> (parents only; plain-compose
cards pass require_table_block=False and skip the last two).
Missing blocks are reported with the COMPOSE_*_MISSING constants.

Soft flags: value kept, note lists the missing blocks in Russian,
single reason "compose_missing_sections". Companion pin: rule 10
(no advantages block, the plain-card template) never fires for
compose snapshots.

Acceptance: docker compose run --rm bridge python -m pytest
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validator import (  # noqa: E402
    COMPOSE_INTRO_NAME_MISSING,
    COMPOSE_MARKED_NOTE_MISSING,
    COMPOSE_SECTIONS_REVIEW_NOTE,
    _compose_missing_sections,
    _compose_name_tokens,
    compose_card_name,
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

CARD_NAME = "Резец расточной SVJCR 16х16 правый"


def make_snapshot(compose=True, name=None):
    fields = [dict(field) for field in FIELDS]
    if name is not None:
        fields.append({"label": "Наименование", "field_id": "NAME",
                       "type": "text", "options": None, "value": name,
                       "locked": True})
    snap = {"card_id": "900099", "fields": fields}
    if compose:
        snap["owner_compose_parent"] = True
    return snap


def detail_item(value):
    return {"field_id": "DETAIL_TEXT", "label": "Полное описание",
            "value": value, "source_url": list(SOURCE),
            "confidence": 0.9, "needs_manual_review": False}


INTRO_NAMED = ('<p style="text-align: justify;">Резец расточной SVJCR '
               '16х16 правый для внутреннего растачивания.</p>')
INTRO_PLAIN = ('<p style="text-align: justify;">Державка расточная — '
               'инструмент для растачивания.</p>')
MARKED = ('<p style="text-align: justify;" class="marked">Обратите '
          'внимание: соблюдайте режимы резания.</p>')
ADV = ('<h2 style="text-align: justify;">Преимущества</h2>'
       '<ul style="text-align: justify;">'
       '<li>Прочный корпус.</li></ul>')
SPHERES = ('<h2 style="text-align: justify;">Сферы применения</h2>'
           '<ul style="text-align: justify;">'
           '<li>Внутреннее растачивание.</li></ul>')
SIZES = ('<h2 style="text-align: justify;">Размеры</h2>'
         '<table border="1" cellpadding="1" cellspacing="1" '
         'style="width: 100%;"><tr><td>Диаметр, мм</td><td>8</td></tr>'
         '</table>')
SPECS = ('<h2 style="text-align: justify;">Технические характеристики</h2>'
         '<table border="1" cellpadding="1" cellspacing="1" '
         'style="width: 100%;"><tr><td>Материал</td><td>Сталь</td></tr>'
         '</table>')


def full_compose_value(intro=INTRO_NAMED, sizes=SIZES):
    return intro + MARKED + ADV + SPHERES + sizes


def test_full_fixed_shape_stays_clean():
    """All six blocks, NAME matching the intro: clean."""
    result = validate_fill_plan(
        {"items": [detail_item(full_compose_value())]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_intro_without_name_tokens_flagged():
    """NAME present but its designations missing from intro: soft flag."""
    value = INTRO_PLAIN + MARKED + ADV + SPHERES + SIZES
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert COMPOSE_INTRO_NAME_MISSING in item["note"]
    assert result["forced_review"][0]["reasons"] == [
        "compose_missing_sections"]


def test_intro_name_skipped_without_snapshot_name():
    """No NAME field: token check skipped, intro <p> alone is enough."""
    result = validate_fill_plan(
        {"items": [detail_item(full_compose_value(INTRO_PLAIN))]},
        make_snapshot(compose=True), PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_missing_intro_paragraph_flagged():
    """Value starting with <h2> (no intro <p>): intro flag fires."""
    value = ADV + SPHERES + SIZES
    assert _compose_missing_sections(value) == [
        COMPOSE_INTRO_NAME_MISSING, COMPOSE_MARKED_NOTE_MISSING]
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True), PROFILE)
    assert COMPOSE_INTRO_NAME_MISSING in result["items"][0]["note"]


def test_marked_note_missing_flagged():
    """No <p class=marked>: soft flag naming the note."""
    value = INTRO_NAMED + ADV + SPHERES + SIZES
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert COMPOSE_MARKED_NOTE_MISSING in item["note"]


def test_missing_advantages_only():
    """Only the applications heading present: names advantages."""
    value = INTRO_NAMED + MARKED + SPHERES + SIZES
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert (COMPOSE_SECTIONS_REVIEW_NOTE
            % "Преимущества") in item["note"]
    assert result["forced_review"][0]["reasons"] == [
        "compose_missing_sections"]


def test_missing_spheres_only():
    """Only the advantages heading present: names applications."""
    value = INTRO_NAMED + MARKED + ADV + SIZES
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    item = result["items"][0]
    assert item["needs_manual_review"] is True
    assert "Сферы применения" in item["note"]


def test_section_without_list_flagged():
    """h2 present but no <ul> after it: the block counts as missing."""
    value = (INTRO_NAMED + MARKED
             + '<h2 style="text-align: justify;">Преимущества</h2>'
             "<p>Прочный корпус.</p>"
             + SPHERES + SIZES)
    assert _compose_missing_sections(
        value, True, CARD_NAME) == ["Преимущества"]


def test_tech_specs_title_accepted():
    """Tekhnicheskie kharakteristiki accepted as the sizes heading."""
    value = full_compose_value(sizes=SPECS)
    assert _compose_missing_sections(value, True, CARD_NAME) == []
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    assert result["items"][0]["needs_manual_review"] is False


def test_sizes_heading_case_and_nbsp_tolerant():
    """Case/style/nbsp variations of the sizes title still match."""
    value = (INTRO_NAMED + MARKED + ADV + SPHERES
             + '<H2>&nbsp;РАЗМЕРЫ&nbsp;</H2>'
             '<table border="1"><tr><td>8</td></tr></table>')
    assert _compose_missing_sections(value, True, CARD_NAME) == []


def test_sizes_block_required_for_parents():
    """Parent compose without any sizes h2/table: both flagged."""
    value = INTRO_NAMED + MARKED + ADV + SPHERES
    assert _compose_missing_sections(value, True, CARD_NAME) == [
        "Размеры/Технические характеристики"]
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    assert "Размеры/Технические характеристики" in \
        result["items"][0]["note"]


def test_sizes_heading_without_table_flagged():
    """Sizes h2 present but no table after it: table flagged (parent)."""
    value = (INTRO_NAMED + MARKED + ADV + SPHERES
             + '<h2 style="text-align: justify;">Размеры</h2>'
             '<p style="text-align: center;"></p>')
    assert _compose_missing_sections(value, True, CARD_NAME) == [
        "таблица размеров"]
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name=CARD_NAME), PROFILE)
    assert "таблица размеров" in result["items"][0]["note"]


def test_plain_compose_sizes_block_optional():
    """Plain compose: sizes h2 + table both omissible, rest required."""
    value = INTRO_NAMED + MARKED + ADV + SPHERES
    assert _compose_missing_sections(value, False, CARD_NAME) == []
    plain = make_snapshot(compose=True, name=CARD_NAME)
    plain["owner_compose_plain"] = True
    result = validate_fill_plan(
        {"items": [detail_item(value)]}, plain, PROFILE,
        require_table_block=False)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []


def test_plain_compose_other_blocks_still_required():
    """Plain compose still needs intro/marked/two ul sections."""
    value = INTRO_NAMED + ADV + SPHERES
    missing = _compose_missing_sections(value, False, CARD_NAME)
    assert COMPOSE_MARKED_NOTE_MISSING in missing
    assert "Преимущества" not in missing  # h2+ul present
    assert "Размеры/Технические характеристики" not in missing


def test_explicit_card_name_kwarg_overrides_snapshot():
    """card_name kwarg wins over the snapshot NAME field."""
    value = full_compose_value()
    assert _compose_missing_sections(value, True, "Державка SCLCR") != []
    assert _compose_missing_sections(value, True, CARD_NAME) == []
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=True, name="Державка SCLCR"), PROFILE,
        card_name=CARD_NAME)
    assert result["items"][0]["needs_manual_review"] is False


def test_legacy_positional_style_still_works():
    """Direct call without a name behaves like the old pair check."""
    assert _compose_missing_sections(INTRO_PLAIN + SIZES) == [
        COMPOSE_MARKED_NOTE_MISSING, "Преимущества",
        "Сферы применения"]


def test_non_string_value_counts_as_fully_missing():
    assert _compose_missing_sections(None, True, CARD_NAME) == [
        COMPOSE_INTRO_NAME_MISSING, COMPOSE_MARKED_NOTE_MISSING,
        "Преимущества", "Сферы применения",
        "Размеры/Технические характеристики"]


def test_non_compose_detail_text_untouched():
    """Same section-less value, plain snapshot: rule 14 never fires."""
    value = INTRO_PLAIN + SIZES
    result = validate_fill_plan(
        {"items": [detail_item(value)]},
        make_snapshot(compose=False), PROFILE)
    assert result["items"][0]["needs_manual_review"] is False
    assert result["forced_review"] == []
    for forced in result["forced_review"]:
        assert "compose_missing_sections" not in forced["reasons"]


def test_is_compose_snapshot():
    assert is_compose_snapshot({"owner_compose_parent": True}) is True
    assert is_compose_snapshot({"owner_compose_plain": True}) is True
    assert is_compose_snapshot({"owner_compose_parent": False}) is False
    assert is_compose_snapshot({"owner_compose_parent": 0}) is False
    assert is_compose_snapshot({}) is False
    assert is_compose_snapshot(None) is False
    assert is_compose_snapshot("payload") is False


# ---- card-name token extraction ----

def test_compose_card_name_reads_name_field():
    snap = make_snapshot(compose=True, name=CARD_NAME)
    assert compose_card_name(snap) == CARD_NAME
    assert compose_card_name(make_snapshot(compose=True)) is None
    assert compose_card_name({}) is None
    assert compose_card_name(None) is None


def test_name_tokens_keep_designations_and_brands():
    assert _compose_name_tokens(CARD_NAME) == ["svjcr", "16х16"]
    assert _compose_name_tokens("Сверло ЗУБР 8мм") == ["зубр", "8мм"]
    assert _compose_name_tokens("резец проходной") == []
    assert _compose_name_tokens("") == []
    assert _compose_name_tokens(None) == []
