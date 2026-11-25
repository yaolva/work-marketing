"""Reamers + hinges-furniture category tests: registry resolution + profiles.

Owner wave 2026-11-21/26: two new sections fell back to the wrong profile
(reamer parent 334614/mod 265161, section 784, -> drills fallback;
hinges card 334561, section 689, -> fasteners via keyword 'крепеж').
These tests pin the two new categories: section-id resolution (str and
int forms), keyword fallback, the fasteners-keyword tie on the hinges
section text (registry order keeps hinges-furniture ahead of fasteners),
no keyword collisions with the other slugs, the committed profile
schemas, and batch field selection on synthetic fixtures.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests -q -p no:cacheprovider
No network.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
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


_FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "fixtures")
_REAMERS_FIXTURE = os.path.join(_FIXTURE_DIR,
                               "reamers-synthetic-snapshot.json")
_HINGES_FIXTURE = os.path.join(_FIXTURE_DIR,
                              "hinges-synthetic-snapshot.json")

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


def load_profile(slug):
    with open(os.path.join(real_categories(), slug + ".json"),
              encoding="utf-8") as f:
        return json.load(f)


def payload_with(breadcrumb=None, sections=None):
    return {"card_id": "900502",
            "category_hint": {"breadcrumb": breadcrumb or [],
                              "sections": sections or []},
            "fields": []}


def hint_784(value="784"):
    return payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": value, "text": ".  .  . Развертки"}])


def hint_689(value="689"):
    return payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": value, "text": ".  . Мебельный крепеж"}])


# ---- registry entries ----

def test_registry_reamers_entry_shape():
    registry = load_registry()
    entry = registry["reamers"]
    assert entry["category"] == "Развертки"
    assert entry["section_ids"] == ["784"]
    for keyword in ("развертк", "коническ", "конусност"):
        assert keyword in entry["breadcrumb_keywords"]


def test_registry_hinges_entry_shape():
    registry = load_registry()
    entry = registry["hinges-furniture"]
    assert entry["category"] == "Мебельный крепеж"
    assert entry["section_ids"] == ["689"]
    for keyword in ("навес", "мебельн"):
        assert keyword in entry["breadcrumb_keywords"]


# ---- reamers resolution ----

def test_resolve_section_784_string():
    assert hx.resolve_category(hint_784("784"), load_registry(),
                               "drills") == "reamers"


def test_resolve_section_784_int_form():
    assert hx.resolve_category(hint_784(784), load_registry(),
                               "drills") == "reamers"


def test_resolve_reamers_keyword_without_section_id():
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "999", "text": ".  .  . Развертки"}])
    assert hx.resolve_category(payload, load_registry(),
                               "drills") == "reamers"


def test_resolve_reamers_breadcrumb_only():
    payload = payload_with(breadcrumb=["Каталог", "Развертки конические"])
    assert hx.resolve_category(payload, load_registry(),
                               "drills") == "reamers"


# ---- hinges resolution ----

def test_resolve_section_689_string():
    assert hx.resolve_category(hint_689("689"), load_registry(),
                               "drills") == "hinges-furniture"


def test_resolve_section_689_int_form():
    assert hx.resolve_category(hint_689(689), load_registry(),
                               "drills") == "hinges-furniture"


def test_resolve_689_section_id_beats_fasteners_keyword():
    # ". . Мебельный крепеж" also contains the fasteners keyword
    # 'крепеж' — the section-id match must win over any keyword hit.
    payload = hint_689("689")
    registry = load_registry()
    assert hx.resolve_category(payload, registry, "drills") \
        == "hinges-furniture"


def test_resolve_hinges_keyword_without_section_id():
    # Same-source-text tie (fasteners 'крепеж' vs hinges 'мебельн'):
    # registry order keeps the more specific hinges-furniture first.
    payload = payload_with(
        breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
        sections=[{"value": "999", "text": ".  . Мебельный крепеж"}])
    assert hx.resolve_category(payload, load_registry(),
                               "drills") == "hinges-furniture"


def test_resolve_hinges_breadcrumb_only():
    payload = payload_with(breadcrumb=["Каталог", "Мебельный крепеж"])
    assert hx.resolve_category(payload, load_registry(),
                               "drills") == "hinges-furniture"


# ---- regressions + collision loop ----

def test_old_sections_still_resolve():
    registry = load_registry()
    assert hx.resolve_category(
        payload_with(
            breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
            sections=[{"value": "786",
                       "text": ".  .  .  . Державки для резцов"}]),
        registry, "drills") == "turning-tools"
    assert hx.resolve_category(
        payload_with(
            breadcrumb=["Рабочий стол", "Контент", "Каталоги", "Продукция"],
            sections=[{"value": "254",
                       "text": ".  .  . Стропы канатные"}]),
        registry, "drills") == "slings-rope"


def test_new_keywords_collide_with_no_other_category():
    """Every slug's representative hint still resolves to itself."""
    registry = load_registry()
    cases = [
        (payload_with(breadcrumb=["Развертки конические"]), "reamers"),
        (hint_689("689"), "hinges-furniture"),
        (payload_with(breadcrumb=["Каталог", "Мебельный крепеж"]),
         "hinges-furniture"),
        (payload_with(breadcrumb=["Резцы токарные"]), "turning-tools"),
        (payload_with(breadcrumb=["Стропы канатные (СКП, УСК1)"]),
         "slings-rope"),
        (payload_with(breadcrumb=["Свёрла и наборы свёрл"]), "drills"),
        (payload_with(breadcrumb=["Крепёж (болты)"]), "fasteners"),
        (payload_with(breadcrumb=["Каталог", "Хомуты и зажимы"]), "clamps"),
    ]
    for payload, expected in cases:
        assert hx.resolve_category(payload, registry, "drills") \
            == expected, expected


# ---- profile schemas ----

def check_owner_slots(profile, card_count):
    assert profile["card_count"] == card_count
    assert len(profile["cards"]) == card_count
    assert profile["iblock"] == {"id": "3", "type": "catalog"}
    assert {entry.get("name") or entry.get("label", "")
               for entry in profile["fields"]
               if entry.get("name") or entry.get("label")} == \
        OWNER_SLOT_NAMES
    assert set(profile["source_hints"]) >= {"discovery", "note"}
    for entry in profile["fields"] + profile["extra_fields"]:
        assert "code" in entry and "value_type" in entry
        assert isinstance(entry.get("examples", []), list)


def test_reamers_profile_schema():
    profile = load_profile("reamers")
    assert profile["slug"] == "reamers"
    assert profile["category"] == "Развертки"
    check_owner_slots(profile, 2)


def test_hinges_profile_schema():
    profile = load_profile("hinges-furniture")
    assert profile["slug"] == "hinges-furniture"
    assert profile["category"] == "Мебельный крепеж"
    check_owner_slots(profile, 1)


def test_reamers_profile_field_values():
    profile = load_profile("reamers")
    by_name = {entry.get("name"): entry
               for entry in profile.get("fields", [])
               if isinstance(entry, dict)}
    assert by_name["Бренд"]["examples"] == ["РИ"]
    assert by_name["Бренд"]["filled_in"] == "2/2"
    assert by_name["Диаметр (мм)"]["examples"] == ["55"]
    assert by_name["Диаметр (мм)"]["filled_in"] == "1/2"
    assert by_name["Единицы измерения"]["examples"] == ["шт"]
    by_code = {entry.get("code"): entry
               for entry in profile.get("extra_fields", [])
               if isinstance(entry, dict)}
    assert by_code["PROP[481]"]["examples"] == ["Коническая"]
    assert by_code["PROP[727]"]["examples"] == ["Ручная"]
    assert by_code["PROP[104]"]["examples"] == ["ri.141.29"]


def test_hinges_profile_field_values():
    profile = load_profile("hinges-furniture")
    by_name = {entry.get("name"): entry
               for entry in profile.get("fields", [])
               if isinstance(entry, dict)}
    assert by_name["Бренд"]["examples"] == ["Pulse"]
    assert by_name["Материал"]["examples"] == ["Металл"]
    assert by_name["Единицы измерения"]["examples"] == ["шт"]
    assert by_name["Полное описание"]["filled_in"] == "0/1"
    by_code = {entry.get("code"): entry
               for entry in profile.get("extra_fields", [])
               if isinstance(entry, dict)}
    assert by_code["PROP[104]"]["examples"] == ["55031-016"]


# ---- batch field selection on the synthetic fixtures ----

def load_fixture(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def test_reamers_fixture_shape():
    snapshot = load_fixture(_REAMERS_FIXTURE)
    assert snapshot["card_id"] == "900502"
    assert hx.resolve_category(snapshot, load_registry(),
                               "drills") == "reamers"


def test_hinges_fixture_shape():
    snapshot = load_fixture(_HINGES_FIXTURE)
    assert snapshot["card_id"] == "900503"
    assert hx.resolve_category(snapshot, load_registry(),
                               "drills") == "hinges-furniture"


def test_reamers_batch_fields_keep_owner_filled_drop_system_and_links():
    snapshot = load_fixture(_REAMERS_FIXTURE)
    kept = hx.batch_fields(snapshot, load_profile("reamers"),
                           category="reamers")
    kept_ids = [entry["field_id"] for entry in kept]
    assert "DETAIL_TEXT" in kept_ids
    assert "PROP_468__900502_468__VALUE__TEXT_" in kept_ids
    assert "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]" in kept_ids
    assert "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]" in kept_ids
    assert ("IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]"
            in kept_ids)
    assert "PROP_506__900502_506__VALUE__TEXT_" in kept_ids
    assert "PROP[33][]" in kept_ids
    assert "PROP[47][900502:47]" in kept_ids
    assert "PROP[481][]" in kept_ids
    assert "PROP[727][]" in kept_ids
    # Empty-but-contracted owner slots still ride (the agent drafts them).
    assert "PROP[32][900502:32]" in kept_ids
    assert "PROP[31][n0]" in kept_ids
    assert "PROP[14][n0]" in kept_ids
    assert "PROP[29][n0]" in kept_ids
    # Locked fields never leave the batch (validator strips them anyway).
    for locked in ("NAME", "PROP[104][n0]", "PROP[555][900502:555]",
                   "PROP[359][n0]", "XML_ID", "CAT_BASE_QUANTITY"):
        assert locked not in kept_ids, locked
    # System/catalog fields (modm denylist: CML2_/CAT_ prefixes, цены).
    assert "CAT_BASE_PRICE" not in kept_ids
    # Link-farm / series / service fields (modm denylist: аналоги,
    # сопутствующие; series reads PROP[256] from raw).
    for dropped in ("PROP[256][n0]", "PROP[310][n0]", "PROP[4][n0]",
                    "PROP[548][n0]", "DETAIL_PICTURE",
                    "PROP[802][n0]", "PROP[644][n0]"):
        assert dropped not in kept_ids, dropped


def test_hinges_batch_fields_keep_owner_filled_drop_system_and_links():
    snapshot = load_fixture(_HINGES_FIXTURE)
    kept = hx.batch_fields(snapshot, load_profile("hinges-furniture"),
                           category="hinges-furniture")
    kept_ids = [entry["field_id"] for entry in kept]
    assert "DETAIL_TEXT" in kept_ids
    assert "PROP_468__900503_468__VALUE__TEXT_" in kept_ids
    assert "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]" in kept_ids
    assert "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]" in kept_ids
    assert ("IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]"
            in kept_ids)
    assert "PROP_506__900503_506__VALUE__TEXT_" in kept_ids
    assert "PROP[33][]" in kept_ids
    assert "PROP[47][900503:47]" in kept_ids
    assert "PROP[32][900503:32]" in kept_ids
    # Locked fields never leave the batch (validator strips them anyway).
    for locked in ("NAME", "PROP[104][900503:104]",
                   "PROP[555][900503:555]", "PROP[359][n0]",
                   "XML_ID", "CAT_BASE_QUANTITY"):
        assert locked not in kept_ids, locked
    # System/catalog fields.
    assert "CAT_BASE_PRICE" not in kept_ids
    # Link-farm / empty-label service fields + pictures + stock flags.
    for dropped in ("PROP[4][n0]", "PROP[313][n0]", "DETAIL_PICTURE",
                    "PROP[802][n0]", "PROP[644][n0]"):
        assert dropped not in kept_ids, dropped
