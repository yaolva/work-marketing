"""Compose exemplar tests: durable parent-description exemplar attach.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: `opencode run` is replaced by stub runners.

Pin: compose_parent cards attach knowledge/compose_exemplars/<slug>.html
as a separate --file (style/structure reference, never a manifest page);
batch entries gain `exemplar_file` only when the file exists; a missing
exemplar dir means no attach and no crash.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402


PROFILE = {
    "fields": [
        {"name": "Diameter (mm)", "code": "PROP[31]",
         "value_type": "number", "examples": ["13,8"]},
        {"name": "Polnoe opisanie", "code": "DETAIL_TEXT",
         "value_type": "html_text", "examples": []},
    ],
}


def compose_payload():
    return {"card_id": "900300",
            "fields": [
                {"label": "Diameter (mm):", "field_id": "PROP[31][n0]",
                 "type": "text", "options": None, "value": "",
                 "locked": False},
            ],
            "owner_source_urls": ["https://maker.example/p1"],
            "owner_compose_parent": True}


def _write_exemplar(path, body="<p>exemplar</p>"):
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)


# ---- compose_exemplar_path selection ----

def test_exemplar_slug_match_wins(tmp_path, monkeypatch):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_exemplar(os.path.join(exdir, "other.html"))
    _write_exemplar(os.path.join(exdir, "turning-tools.html"))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("turning-tools") == \
        os.path.join(exdir, "turning-tools.html")


def test_exemplar_fallback_is_newest_html(tmp_path, monkeypatch):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    old = os.path.join(exdir, "a.html")
    new = os.path.join(exdir, "b.html")
    _write_exemplar(old)
    _write_exemplar(new)
    os.utime(old, (1700000000, 1700000000))
    os.utime(new, (1700000001, 1700000001))
    with open(os.path.join(exdir, "notes.txt"), "w") as f:
        f.write("ignored")
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("no-such-slug") == new


def test_exemplar_missing_dir_means_none(tmp_path, monkeypatch):
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR",
                        str(tmp_path / "no-such-dir"))
    assert hx.compose_exemplar_path("turning-tools") is None


def test_exemplar_empty_dir_means_none(tmp_path, monkeypatch):
    exdir = str(tmp_path / "empty")
    os.makedirs(exdir)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("turning-tools") is None


# ---- batch entry + --file attach ----

def test_compose_entry_gains_exemplar_file(tmp_path, monkeypatch):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_exemplar(os.path.join(exdir, "turning-tools.html"))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-ex", "payload": compose_payload()}],
        PROFILE, dest, category="turning-tools")
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    entry = doc["batch"][0]
    assert entry["compose_parent"] is True
    assert entry["exemplar_file"] == \
        os.path.join(exdir, "turning-tools.html")
    assert "exemplar_file" not in \
        entry.get("attached_files", {}).get("pages", [])
    # task prompt notes the attached exemplar
    assert "EXEMPLAR parent description is attached" in \
        doc["parent_composer_instruction"]
    # the exemplar rides the agent invocation as a --file
    assert os.path.join(exdir, "turning-tools.html") in \
        hx.compose_attachment_files(doc)


def test_missing_exemplar_dir_no_attach_no_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR",
                        str(tmp_path / "no-such-dir"))
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-noex", "payload": compose_payload()}],
        PROFILE, dest, category="turning-tools")
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    entry = doc["batch"][0]
    assert entry["compose_parent"] is True
    assert "exemplar_file" not in entry
    assert "EXEMPLAR parent description is attached" in \
        doc["parent_composer_instruction"]
    assert hx.compose_attachment_files(doc) == []


def test_plain_card_never_gains_exemplar_file(tmp_path, monkeypatch):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_exemplar(os.path.join(exdir, "turning-tools.html"))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    snap = compose_payload()
    del snap["owner_compose_parent"]
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file([{"request_id": "rid-plain", "payload": snap}],
                        PROFILE, dest, category="turning-tools")
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    assert "exemplar_file" not in doc["batch"][0]
    assert "parent_composer_instruction" not in doc


def test_default_runner_passes_exemplar_file(monkeypatch, tmp_path):
    exemplar = str(tmp_path / "turning-tools.html")
    _write_exemplar(exemplar)
    doc = {"category": "turning-tools", "profile_contract": [],
           "locked_note": "", "batch": [
               {"request_id": "rid-x", "card_id": "900300",
                "identity": {"name": "n"}, "fields": [],
                 "compose_parent": True, "exemplar_file": exemplar}]}
    dest = str(tmp_path / "batch.json")
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(doc, f)

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd

        class Proc:
            returncode = 0
            stdout = "{}"
            stderr = ""
        return Proc()

    monkeypatch.setattr("subprocess.run", fake_run)
    ok, _out, _err = hx.default_runner(dest)
    assert ok is True
    files = [captured["cmd"][i + 1]
             for i, token in enumerate(captured["cmd"][:-1])
             if token == "--file"]
    assert exemplar in files


# ---- execution-based (R/L) exemplar selection ----

def _write_turning_set(exdir, with_l=True, with_r=True, with_base=True):
    if with_base:
        _write_exemplar(os.path.join(exdir, "turning-tools.html"),
                        "<p>base exemplar</p>")
    if with_r:
        _write_exemplar(os.path.join(exdir, "turning-tools-R.html"),
                        "<p>right exemplar</p>")
    if with_l:
        _write_exemplar(os.path.join(exdir, "turning-tools-L.html"),
                        "<p>left exemplar</p>")


def _exdir_with_set(monkeypatch, tmp_path, **kwargs):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_turning_set(exdir, **kwargs)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    return exdir


def test_exemplar_left_name_picks_L(monkeypatch, tmp_path):
    exdir = _exdir_with_set(monkeypatch, tmp_path)
    for name in ("Резец расточной SVJCL левый",
                 "Резец ЛЕВЫЙ SVJCL",
                 "державка левое исполнение",
                 "SVJCL левого исполнения"):
        assert hx.compose_exemplar_path("turning-tools", name) == \
            os.path.join(exdir, "turning-tools-L.html")


def test_exemplar_right_or_plain_name_picks_R(monkeypatch, tmp_path):
    exdir = _exdir_with_set(monkeypatch, tmp_path)
    for name in ("Резец расточной SVJCR правый",
                 "Резец расточной SVJCR",
                 "державка SCLCR",
                 None, "", "  "):
        assert hx.compose_exemplar_path("turning-tools", name) == \
            os.path.join(exdir, "turning-tools-R.html")


def test_exemplar_missing_L_falls_back_to_base(monkeypatch, tmp_path):
    exdir = _exdir_with_set(monkeypatch, tmp_path, with_l=False)
    assert hx.compose_exemplar_path("turning-tools", "SVJCL левый") == \
        os.path.join(exdir, "turning-tools.html")


def test_exemplar_missing_execution_files_falls_back_to_newest(
        monkeypatch, tmp_path):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    old = os.path.join(exdir, "other.html")
    _write_exemplar(old)
    os.utime(old, (1700000000, 1700000000))
    new = os.path.join(exdir, "turning-tools.html")
    _write_exemplar(new)
    os.utime(new, (1700000001, 1700000001))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    # лев name but no L file: base slug file wins over newest logic
    assert hx.compose_exemplar_path("turning-tools", "SVJCL левый") == new


def test_exemplar_no_base_falls_back_to_newest(monkeypatch, tmp_path):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    old = os.path.join(exdir, "aaa.html")
    _write_exemplar(old)
    os.utime(old, (1700000000, 1700000000))
    new = os.path.join(exdir, "zzz.html")
    _write_exemplar(new)
    os.utime(new, (1700000001, 1700000001))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("turning-tools", "SVJCL левый") == new
    assert hx.compose_exemplar_path("turning-tools", "SVJCR правый") == new


def test_exemplar_missing_everything_means_none_never_raises(
        monkeypatch, tmp_path):
    """Absent dir: None for any parent name (never raises, even for
    non-string names)."""
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR",
                        str(tmp_path / "no-such-dir"))
    assert hx.compose_exemplar_path("turning-tools", "SVJCL левый") is None
    assert hx.compose_exemplar_path("turning-tools", None) is None
    assert hx.compose_exemplar_path("turning-tools", 12345) is None
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_exemplar(os.path.join(exdir, "turning-tools-R.html"))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("turning-tools", 12345) == \
        os.path.join(exdir, "turning-tools-R.html")


def test_exemplar_non_turning_category_ignores_parent_name(
        monkeypatch, tmp_path):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    drills = os.path.join(exdir, "drills.html")
    _write_exemplar(drills)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("drills", "Сверло левое") == drills


def _compose_payload_with_name(name):
    payload = compose_payload()
    payload["fields"] = list(payload["fields"]) + [
        {"label": "Название:", "field_id": "NAME", "type": "text",
         "options": None, "value": name, "locked": True},
    ]
    return payload


def test_batch_entry_left_name_gets_L_file(monkeypatch, tmp_path):
    exdir = _exdir_with_set(monkeypatch, tmp_path)
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-left",
          "payload": _compose_payload_with_name(
              "Резец расточной SVJCL левый")}],
        PROFILE, dest, category="turning-tools")
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    assert doc["batch"][0]["exemplar_file"] == \
        os.path.join(exdir, "turning-tools-L.html")


def test_batch_entry_right_name_gets_R_file(monkeypatch, tmp_path):
    exdir = _exdir_with_set(monkeypatch, tmp_path)
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-right",
          "payload": _compose_payload_with_name(
              "Резец расточной SVJCR правый")}],
        PROFILE, dest, category="turning-tools")
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    assert doc["batch"][0]["exemplar_file"] == \
        os.path.join(exdir, "turning-tools-R.html")


def test_required_marked_note_is_execution_aware(monkeypatch, tmp_path):
    """Post-process chain threads parent_name: the L exemplar's own
    plate marked block wins for a лев parent name."""
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_exemplar(
        os.path.join(exdir, "turning-tools-R.html"),
        '<p style="text-align: justify;">Серия SCLCR.</p>'
        '<p style="text-align: justify;" class="marked">Данная линейка '
        'представлена строго в правом исполнении (R).</p>'
        '<h2 style="text-align: justify;">Размеры</h2>')
    left_plate = ('<p style="text-align: justify;" class="marked">Пластины '
                  'в комплект поставки не входят, подбираются отдельно '
                  'под материал.</p>')
    _write_exemplar(
        os.path.join(exdir, "turning-tools-L.html"),
        '<p style="text-align: justify;">Серия SVJCL.</p>' + left_plate +
        '<h2 style="text-align: justify;">Размеры</h2>')
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.required_marked_note("turning-tools",
                                   "Резец SVJCL левый") == left_plate
    # no name (or a right name): R exemplar has no plate block, so the
    # house-standard plate sentence is ensured instead
    assert hx.required_marked_note("turning-tools") == \
        hx.MARKED_PLATE_NOTE_HTML
    assert hx.required_marked_note("turning-tools",
                                   "Резец SVJCR правый") == \
        hx.MARKED_PLATE_NOTE_HTML


# ---- generic category resolution (any slug, not just turning-tools) ----

def _write_pair_files(exdir, slug, with_r=True, with_l=True,
                      with_base=False):
    if with_r:
        with open(os.path.join(exdir, slug + "-R.html"), "w",
                  encoding="utf-8") as f:
            f.write("<p>right %s</p>" % slug)
    if with_l:
        with open(os.path.join(exdir, slug + "-L.html"), "w",
                  encoding="utf-8") as f:
            f.write("<p>left %s</p>" % slug)
    if with_base:
        with open(os.path.join(exdir, slug + ".html"), "w",
                  encoding="utf-8") as f:
            f.write("<p>base %s</p>" % slug)


def _exdir_generic(monkeypatch, tmp_path, slug, **kwargs):
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_pair_files(exdir, slug, **kwargs)
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    return exdir


def test_generic_pair_split_by_parent_name(monkeypatch, tmp_path):
    """Any category's -R/-L pair splits on «лев» exactly like turning."""
    exdir = _exdir_generic(monkeypatch, tmp_path, "drills")
    assert hx.compose_exemplar_path("drills", "Сверло левое исполнение") == \
        os.path.join(exdir, "drills-L.html")
    assert hx.compose_exemplar_path("drills", "Сверло правое") == \
        os.path.join(exdir, "drills-R.html")
    assert hx.compose_exemplar_path("drills", None) == \
        os.path.join(exdir, "drills-R.html")


def test_generic_pair_missing_wanted_falls_to_base(monkeypatch, tmp_path):
    """Wanted execution file absent -> single <slug>.html (legacy)."""
    exdir = _exdir_generic(monkeypatch, tmp_path, "clamps",
                           with_l=False, with_base=True)
    assert hx.compose_exemplar_path("clamps", "Хомут левый") == \
        os.path.join(exdir, "clamps.html")


def test_generic_single_file_category(monkeypatch, tmp_path):
    """No pair files -> single <slug>.html, parent name ignored."""
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    _write_exemplar(os.path.join(exdir, "chemistry.html"))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("chemistry", "Кислота левая") == \
        os.path.join(exdir, "chemistry.html")


def test_generic_lone_variant_still_splits(monkeypatch, tmp_path):
    """Only <slug>-L exists: лев names resolve, others fall through."""
    exdir = _exdir_generic(monkeypatch, tmp_path, "cutting",
                           with_r=False)
    assert hx.compose_exemplar_path("cutting", "Фреза левая") == \
        os.path.join(exdir, "cutting-L.html")
    # No R file and no base file: newest fallback (chain preserved).
    assert hx.compose_exemplar_path("cutting", "Фреза правая") == \
        os.path.join(exdir, "cutting-L.html")


def test_unknown_slug_keeps_newest_fallback(monkeypatch, tmp_path):
    """Unknown category with unrelated files: newest .html (preserved)."""
    exdir = str(tmp_path / "exemplars")
    os.makedirs(exdir)
    old = os.path.join(exdir, "aaa.html")
    new = os.path.join(exdir, "zzz.html")
    _write_exemplar(old)
    _write_exemplar(new)
    os.utime(old, (1700000000, 1700000000))
    os.utime(new, (1700000001, 1700000001))
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR", exdir)
    assert hx.compose_exemplar_path("no-such-category") == new


def test_compose_exemplar_html_content_and_none(monkeypatch, tmp_path):
    """Content string for a resolved file; None when unresolvable."""
    exdir = _exdir_generic(monkeypatch, tmp_path, "drills")
    html = hx.compose_exemplar_html("drills", "Сверло")
    assert isinstance(html, str) and "right drills" in html
    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR",
                        str(tmp_path / "no-such-dir"))
    assert hx.compose_exemplar_html("drills", "Сверло") is None
    assert hx.compose_exemplar_html(None) is None


def test_batch_entry_logs_resolved_exemplar(monkeypatch, tmp_path, capsys):
    """One log line per compose card: resolved path (or no-exemplar)."""
    exdir = _exdir_generic(monkeypatch, tmp_path, "turning-tools",
                           with_base=True)
    dest = str(tmp_path / "batch.json")
    hx.build_batch_file(
        [{"request_id": "rid-log",
          "payload": _compose_payload_with_name(
              "Резец расточной SVJCR правый")}],
        PROFILE, dest, category="turning-tools")
    out = capsys.readouterr().out
    assert "exemplar %s" % os.path.join(exdir,
                                        "turning-tools-R.html") in out

    monkeypatch.setattr(hx, "COMPOSE_EXEMPLAR_DIR",
                        str(tmp_path / "no-such-dir"))
    dest = str(tmp_path / "batch2.json")
    hx.build_batch_file(
        [{"request_id": "rid-log2",
          "payload": _compose_payload_with_name("Резец SVJCR")}],
        PROFILE, dest, category="turning-tools")
    assert "no exemplar" in capsys.readouterr().out
