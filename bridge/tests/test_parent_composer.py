"""Parent composer tests: turning-tools profile + compose_parent plumbing.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
_REAL_CATEGORIES = os.path.join(_REPO_ROOT, "knowledge", "categories")

PROFILE = {
    "fields": [
        {"name": "Diameter (mm)", "code": "PROP[31]",
         "value_type": "number", "examples": ["13,8"]},
    ],
}

COMPOSE_CONTRACT_CODES = {
    "DETAIL_TEXT",
    "PROP[468]",
    "PROP[506]",
    "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]",
    "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
    "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]",
}

COMPOSE_EXTRA_CODES = {
    "PROP[104]", "PROP[555]", "PROP[340]", "PROP[644]", "PROP[359]",
}


def compose_snapshot(flag="ABSENT"):
    snap = {"card_id": "900020", "fields": [
        {"label": "Diameter (mm):", "field_id": "PROP[31][n0]",
         "type": "text", "options": None, "value": "",
         "locked": False},
    ],
        "owner_source_urls": ["https://maker.example/p1",
                              "https://maker.example/p2"]}
    if flag != "ABSENT":
        snap["owner_compose_parent"] = flag
    return snap


def healthy_compose_items():
    """Gate-passing compose stub output (4 items, long DETAIL_TEXT with
    fixed six blocks): the sanity gate must NOT retry these."""
    body = ("<p>Intro paragraph. " + "Текст. " * 400 + "</p>"
            '<p class="marked">Обратите внимание: соблюдайте режимы.</p>'
            "<h2>Преимущества</h2><ul><li>Прочность.</li></ul>"
            "<h2>Сферы применения</h2><ul><li>Машиностроение.</li></ul>"
            "<h2>Размеры</h2>"
            "<table><tr><th>Обозначение</th></tr>"
            "<tr><td>A1</td></tr><tr><td>A2</td></tr>"
            "<tr><td>A3</td></tr></table>")
    assert len(body) > 1500

    def item(field_id, value):
        return {"field_id": field_id, "label": field_id, "value": value,
                "source_url": ["https://maker.example/p1"],
                "confidence": 0.9, "needs_manual_review": False}

    return [item("DETAIL_TEXT", body),
            item("PROP[468][n0]",
                 "<ul><li>Применяется для работ</li></ul>"),
            item("PROP[31][n0]", "13,8"),
            item("PROP[506][n0]", "a, b, c, d, e")]


def use_dirs(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(hx, "REQUEST_DIR", os.path.join(root, "requests"))
    monkeypatch.setattr(hx, "RESULT_DIR", os.path.join(root, "results"))
    monkeypatch.setattr(hx, "STATUS_DIR", os.path.join(root, "status"))
    monkeypatch.setattr(hx, "SERIES_DIR", os.path.join(root, "series"))
    monkeypatch.setattr(hx, "CATEGORIES_DIR", root)
    # No-exemplar legacy path: an empty exemplar dir (the real repo
    # exemplars would otherwise resolve here for the prompt attach).
    empty_exemplars = os.path.join(root, "exemplars-empty")
    os.makedirs(empty_exemplars, exist_ok=True)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", empty_exemplars)
    monkeypatch.setattr(hx, "REGISTRY_PATH",
                        os.path.join(root, "registry.json"))
    # Fallback profile: run_once() needs profiles.get(CATEGORY) to hit,
    # else it touches the real PROFILE_PATH (broken inside the flat
    # /app container layout — same reason test_stage6 stubs drills).
    for slug in ("drills", "turning-tools"):
        with open(os.path.join(root, slug + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump({"fields": []}, f)
    with open(os.path.join(root, "registry.json"), "w",
              encoding="utf-8") as f:
        json.dump({"turning-tools": {
            "category": "Резцы токарные",
            "breadcrumb_keywords": ["резец", "резцы",
                                   "резцы токарные"],
            "section_ids": []}}, f, ensure_ascii=False)
    # Compose fetch stage (host-side page/image download): offline stub —
    # these tests pin batch/cache behavior, not the network stage
    # (covered in test_compose_attachments.py).
    monkeypatch.setattr(hx, "fetch_compose_attachments",
                        lambda urls, request_id, work_parent=None: {
                            "request_id": request_id, "pages": [],
                            "manifest": None, "work_dir": None})
    hx.ensure_dirs()
    return root


# ---- real committed files ----

def test_real_profile_loads_and_declares_compose_contract():
    profiles = hx.load_profiles(_REAL_CATEGORIES)
    assert "turning-tools" in profiles
    profile = profiles["turning-tools"]
    codes, _ = hx._contract_sets(profile)
    assert COMPOSE_CONTRACT_CODES <= codes
    extra = {entry.get("code") for entry in profile.get("extra_fields", [])
             if isinstance(entry, dict)}
    assert COMPOSE_EXTRA_CODES <= extra


def test_real_registry_resolves_turning_tools():
    registry = hx.load_registry(
        os.path.join(_REAL_CATEGORIES, "registry.json"))
    assert registry["turning-tools"]["category"] == "Резцы токарные"
    payload = {"card_id": "334214",
               "category_hint": {
                   "breadcrumb": ["Рабочий стол", "Контент", "Каталоги",
                                  "Продукция"],
                   "sections": [{"value": "796",
                                 "text": ".  .  . Резцы токарные"}]},
               "fields": []}
    assert hx.resolve_category(payload, registry, "drills") == \
        "turning-tools"


def test_max_owner_urls_default_is_12():
    assert hx.MAX_OWNER_URLS == 12


# ---- compose_parent flag plumbing ----

def test_compose_entry_carries_flag_and_instruction(tmp_path):
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-compose",
          "payload": compose_snapshot(True)}],
        PROFILE, dest)
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    entry = doc["batch"][0]
    assert entry["compose_parent"] is True
    assert entry["owner_source_urls"] == ["https://maker.example/p1",
                                         "https://maker.example/p2"]
    block = doc["parent_composer_instruction"]
    assert "PARENT-COMPOSER MODE" in block
    assert "ONE row of the size table" in block
    # Data-driven series table (owner decision 2026-11-19): the family
    # columns come from the fetched sources, never a fixed set.
    for sentence in ("never a fixed column set",
                    "FORMATTING hint only",
                    "never invent rows",
                    "principal dimension value(s) verbatim"):
        assert sentence in block, sentence
    for marker in ("Обозначение по каталогу", "Ød, мм", "H, мм",
                   "Применяемая пластина (СМП)", "ALL 9 table",
                   "first table row's WxL"):
        assert marker not in block, marker


def test_compose_false_and_absent_are_byte_identical(tmp_path):
    """compose_parent=false (or absent) pins today's batch shape exactly."""
    docs = []
    for flag in ("ABSENT", False):
        dest = str(tmp_path / ("batch-%s.json" % str(flag)))
        hx.build_batch_file(
            [{"request_id": "rid-plain",
              "payload": compose_snapshot(flag)}],
            PROFILE, dest)
        with open(dest, encoding="utf-8") as f:
            docs.append(json.load(f))
    for doc in docs:
        entry = doc["batch"][0]
        assert set(entry.keys()) == {"request_id", "card_id",
                                     "identity", "fields",
                                     "owner_source_urls",
                                     "owner_reference"}
        assert "parent_composer_instruction" not in doc
    assert docs[0]["batch"][0] == docs[1]["batch"][0]


def test_compose_without_owner_urls_still_marks_entry(tmp_path):
    snap = compose_snapshot(True)
    del snap["owner_source_urls"]
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file([{"request_id": "rid-nourl", "payload": snap}],
                        PROFILE, dest)
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    entry = doc["batch"][0]
    assert entry["compose_parent"] is True
    assert "owner_source_urls" not in entry
    assert "PARENT-COMPOSER MODE" in doc["parent_composer_instruction"]


# ---- catalog PDF hint ----

def _write_pdf(path):
    with open(path, "wb") as f:
        f.write(b"%PDF-1.7 fake\n")
    # distinct mtimes: newest-by-mtime selection is deterministic
    stamp = 1700000000 + (1 if path.endswith("b.pdf") else 0)
    os.utime(path, (stamp, stamp))


def test_catalog_newest_pdf_appended_for_compose(tmp_path, monkeypatch):
    cat = str(tmp_path / "catalogs")
    os.makedirs(cat)
    _write_pdf(os.path.join(cat, "a.pdf"))
    _write_pdf(os.path.join(cat, "b.pdf"))
    with open(os.path.join(cat, "notes.txt"), "w") as f:
        f.write("ignored")
    monkeypatch.setattr(hx, "CATALOG_DIR", cat)
    assert hx.catalog_pdf_path().endswith("b.pdf")
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-cat", "payload": compose_snapshot(True)}],
        PROFILE, dest)
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    block = doc["parent_composer_instruction"]
    assert "Manufacturer catalog PDF (authoritative for sizes): " in block
    assert block.index("b.pdf") > block.index("authoritative for sizes")


def test_catalog_absent_dir_means_no_catalog_line(tmp_path, monkeypatch):
    monkeypatch.setattr(hx, "CATALOG_DIR",
                        str(tmp_path / "no-such-dir"))
    assert hx.catalog_pdf_path() is None
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-nocat", "payload": compose_snapshot(True)}],
        PROFILE, dest)
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    assert "PARENT-COMPOSER MODE" in doc["parent_composer_instruction"]
    assert "Manufacturer catalog PDF" not in \
        doc["parent_composer_instruction"]


def test_catalog_empty_dir_means_no_catalog_line(tmp_path, monkeypatch):
    cat = str(tmp_path / "empty")
    os.makedirs(cat)
    monkeypatch.setattr(hx, "CATALOG_DIR", cat)
    assert hx.catalog_pdf_path() is None


# ---- series/mod-master bypass ----

PARENT_LIKE_FIELDS = [
    {"label": "Linked:", "field_id": "PROP[256][n0]", "type": "text",
     "options": None, "value": "111 222", "locked": False},
    {"label": "Desc:", "field_id": "DETAIL_TEXT", "type": "textarea",
     "options": None,
     "value": ("<table><tr><th>code</th></tr>"
               "<tr><td>A1</td></tr><tr><td>A2</td></tr>"
               "<tr><td>A3</td></tr></table>"),
     "locked": False},
]


def parent_like_payload(card_id, compose):
    snap = {"card_id": card_id,
            "category_hint": {"breadcrumb": ["Резцы токарные"],
                              "sections": []},
            "fields": [dict(field) for field in PARENT_LIKE_FIELDS]}
    if compose:
        snap["owner_compose_parent"] = True
    snap["owner_source_urls"] = ["https://maker.example/p1"]
    return snap


def test_compose_parent_skips_series_store(monkeypatch, tmp_path):
    use_dirs(monkeypatch, tmp_path)
    monkeypatch.setattr(hx, "BATCH_SIZE", 10)
    monkeypatch.setattr(hx, "CATALOG_DIR", str(tmp_path / "no-dir"))
    for rid, card_id, compose in (("900031-compose", "900031", True),
                                  ("900032-plain", "900032", False)):
        envelope = {"request_id": rid,
                    "received_at": "2026-01-01T00:00:00",
                    "payload": parent_like_payload(card_id, compose)}
        with open(os.path.join(hx.REQUEST_DIR, rid + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(envelope, f)
    seen = {}

    def runner(prompt_file):
        with open(prompt_file, encoding="utf-8") as f:
            seen["doc"] = json.load(f)
        return True, json.dumps({"900031-compose": healthy_compose_items(),
                                 "900032-plain": []}), ""

    summary = hx.run_once(runner=runner)
    assert summary["pending"] == 2
    assert summary["done"] == 2 and summary["errors"] == 0
    assert summary["invocations"] == 1
    # plain parent-like card stored its series context; the compose card
    # (same shape + flag) skipped the series path entirely
    assert os.path.isfile(os.path.join(hx.SERIES_DIR, "900032.json"))
    assert not os.path.isfile(os.path.join(hx.SERIES_DIR, "900031.json"))
    by_rid = {entry["request_id"]: entry for entry in seen["doc"]["batch"]}
    assert by_rid["900031-compose"]["compose_parent"] is True
    assert "compose_parent" not in by_rid["900032-plain"]
    assert "PARENT-COMPOSER MODE" in seen["doc"][
        "parent_composer_instruction"]
