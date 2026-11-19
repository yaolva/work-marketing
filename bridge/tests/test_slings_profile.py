"""Slings-rope category tests: registry resolution + profile field selection.

Owner wave 2026-11-19: wire rope slings (section 254, parent card 334482
СКП/УСК1) fell back to the drills profile (wrong fields). These tests
pin the new slings-rope category: section-id resolution (str and int
forms), keyword fallback, no keyword collision with other categories,
the committed profile schema, and batch field selection on a synthetic
sling snapshot fixture (bridge/tests/fixtures/).

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
# Real committed files: the two-dirname form resolves in the container
# (/app/tests -> /app, like test_parent_composer.py); the three-dirname
# form resolves on the host (bridge/tests -> repo root). First existing
# dir wins, so these tests pass in both layouts.
_CANDIDATE_CATEGORIES = (
    os.path.join(_REPO_ROOT, "knowledge", "categories"),
    os.path.join(os.path.dirname(_REPO_ROOT), "knowledge", "categories"),
    "/app/knowledge/categories",
)


def real_categories():
    for path in _CANDIDATE_CATEGORIES:
        if os.path.isdir(path):
            return path
    raise AssertionError("no knowledge/categories dir in %r"
                         % (_CANDIDATE_CATEGORIES,))
_FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "fixtures", "slings-synthetic-snapshot.json")

# The 16 owner-managed slots every category profile carries.
OWNER_SLOT_NAMES = {
    "Бренд", "Длина (мм)", "Рабочая длина (мм)", "Диаметр (мм)", "DIN",
    "ГОСТ", "ISO", "Шаг резьбы (мм)", "Форма головки",
    "Единицы измерения", "Вес (г)", "Материал", "Полное описание",
    "Особенности товара", "Шаблон META KEYWORDS", "Ключевики для поиска",
}


def load_registry():
    return hx.load_registry(
        os.path.join(real_categories(), "registry.json"))


def load_profile():
    with open(os.path.join(real_categories(), "slings-rope.json"),
              encoding="utf-8") as f:
        return json.load(f)


def payload_with(breadcrumb=None, sections=None):
    return {"card_id": "900501",
            "category_hint": {"breadcrumb": breadcrumb or [],
                              "sections": sections or []},
            "fields": []}


def hint_254(value="254"):
    return payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": value, "text": ".  .  . Стропы канатные"}])


# ---- registry entry ----

def test_registry_slings_rope_entry_shape():
    registry = load_registry()
    entry = registry["slings-rope"]
    assert entry["category"] == "Стропы канатные"
    assert entry["section_ids"] == ["254"]
    for keyword in ("строп", "канатн", "СКП", "УСК"):
        assert keyword in entry["breadcrumb_keywords"]


def test_resolve_section_254_string():
    assert hx.resolve_category(hint_254("254"), load_registry(),
                               "drills") == "slings-rope"


def test_resolve_section_254_int_form():
    # Snapshots may carry the section value as a number; the
    # normalizer must still hit the string registry id.
    assert hx.resolve_category(hint_254(254), load_registry(),
                               "drills") == "slings-rope"


def test_resolve_slings_keyword_without_section_id():
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "999", "text": ".  .  . Стропы канатные"}])
    assert hx.resolve_category(payload, load_registry(),
                               "drills") == "slings-rope"


def test_resolve_slings_breadcrumb_only():
    payload = payload_with(breadcrumb=["Каталог", "Стропы канатные"])
    assert hx.resolve_category(payload, load_registry(),
                               "drills") == "slings-rope"


def test_turning_tools_section_still_resolves():
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "786",
                   "text": ".  .  .  . Державки для резцов"}])
    assert hx.resolve_category(payload, load_registry(),
                               "drills") == "turning-tools"


def test_sling_keywords_collide_with_no_other_category():
    """No other registry keyword fires on a sling hint (and vice versa)."""
    registry = load_registry()
    assert hx.resolve_category(
        payload_with(breadcrumb=["Стропы канатные (СКП, УСК1)"]),
        registry, "drills") == "slings-rope"
    assert hx.resolve_category(
        payload_with(breadcrumb=["Резцы токарные"]),
        registry, "drills") == "turning-tools"
    assert hx.resolve_category(
        payload_with(breadcrumb=["Свёрла и наборы свёрл"]),
        registry, "fasteners") == "drills"


# ---- profile schema ----

def test_profile_schema_mirrors_category_shape():
    profile = load_profile()
    assert profile["slug"] == "slings-rope"
    assert profile["category"] == "Стропы канатные"
    assert profile["card_count"] == 1 and len(profile["cards"]) == 1
    assert profile["iblock"] == {"id": "3", "type": "catalog"}
    # Code-only entries (META TITLE/DESCRIPTION, as in drills/fasteners)
    # carry no name — only named slots join the owner-slot set.
    assert {entry.get("name") or entry.get("label", "")
               for entry in profile["fields"]
               if entry.get("name") or entry.get("label")} == \
        OWNER_SLOT_NAMES
    assert set(profile["source_hints"]) >= {"discovery", "note"}
    for entry in profile["fields"] + profile["extra_fields"]:
        assert "code" in entry and "value_type" in entry
        assert isinstance(entry.get("examples", []), list)


def test_profile_shape_field_selection_example():
    """Sling specifics live in extra_fields with verbatim examples."""
    profile = load_profile()
    by_code = {entry.get("code"): entry
               for entry in profile.get("extra_fields", [])
               if isinstance(entry, dict)}
    assert by_code["PROP[253]"]["examples"] == ["Петлевые (УСК1)"]
    by_name = {entry.get("name"): entry
               for entry in profile.get("fields", [])
               if isinstance(entry, dict)}
    assert by_name["Материал"]["examples"] == ["Сталь"]
    assert by_name["Единицы измерения"]["examples"] == ["шт"]


# ---- profile field selection on the synthetic fixture ----

def load_fixture_snapshot():
    with open(_FIXTURE, encoding="utf-8") as f:
        return json.load(f)


def test_fixture_snapshot_shape():
    snapshot = load_fixture_snapshot()
    assert snapshot["card_id"] == "900501"
    assert hx.resolve_category(snapshot, load_registry(),
                               "drills") == "slings-rope"


def test_batch_fields_keep_owner_filled_drop_system_and_links():
    """Contract selects what she fills; locked/system/link-farm excluded."""
    snapshot = load_fixture_snapshot()
    kept = hx.batch_fields(snapshot, load_profile(),
                           category="slings-rope")
    kept_ids = [entry["field_id"] for entry in kept]
    assert "DETAIL_TEXT" in kept_ids
    assert "PROP_468__900501_468__VALUE__TEXT_" in kept_ids
    assert "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]" in kept_ids
    assert "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]" in kept_ids
    assert ("IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]"
            in kept_ids)
    assert "PROP_506__900501_506__VALUE__TEXT_" in kept_ids
    assert "PROP[33][]" in kept_ids
    assert "PROP[47][900501:47]" in kept_ids
    assert "PROP[253][]" in kept_ids
    # Empty-but-contracted owner slots still ride (the agent drafts them).
    assert "PROP[32][900501:32]" in kept_ids
    assert "PROP[29][n0]" in kept_ids
    # Locked fields never leave the batch (validator strips them anyway).
    for locked in ("NAME", "PROP[104][n0]", "PROP[555][900501:555]",
                   "PROP[359][n0]", "XML_ID", "CAT_BASE_QUANTITY"):
        assert locked not in kept_ids, locked
    # System/catalog fields (modm denylist: CML2_/CAT_ prefixes, цены).
    assert "CAT_BASE_PRICE" not in kept_ids
    # Link-farm / series / service fields (modm denylist: аналоги,
    # сопутствующие; series machinery reads PROP[256] from raw).
    for dropped in ("PROP[256][n0]", "PROP[310][n0]", "PROP[4][n0]",
                    "PROP[548][n0]", "DETAIL_PICTURE",
                    "PROP[802][n0]", "PROP[644][n0]"):
        assert dropped not in kept_ids, dropped
