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
