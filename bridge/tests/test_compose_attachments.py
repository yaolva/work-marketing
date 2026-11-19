"""Compose image-reading path tests: host-side fetch+download stage,
manifest building, batch wiring, agent invocation, timeout, cleanup.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: fetch_url_bytes is monkeypatched everywhere.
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

PAGES = ["https://maker.example/p1", "https://maker.example/p2"]

FIXTURE_HTML = """<html><body>
<img src="/static/logo.svg">
<img data-src="/upload/medialibrary/catalog/s20r.png">
<img src="/upload/medialibrary/catalog/s20r_2.png">
<img src="/icons/icon-small.png">
</body></html>"""

FALLBACK_HTML = """<html><body>
<img src="/static/logo.svg">
<img src="/photos/cutter.jpg">
</body></html>"""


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
    monkeypatch.setattr(hx, "COMPOSE_WORK_PARENT",
                        os.path.join(root, "tmp"))
    os.makedirs(os.path.join(root, "tmp"))
    with open(os.path.join(root, "drills.json"), "w",
              encoding="utf-8") as f:
        json.dump({"fields": []}, f)
    with open(os.path.join(root, "registry.json"), "w",
              encoding="utf-8") as f:
        json.dump({}, f)
    hx.ensure_dirs()
    return root


def stub_fetch(monkeypatch, html_by_url=None, image_bytes=b"PNGDATA",
               fail_urls=()):
    """Stub hx.fetch_url_bytes: canned HTML per page URL, bytes per image."""
    html_by_url = html_by_url or {}

    def fake(url, max_bytes):
        if url in fail_urls:
            return None, "", "stubbed fetch failure"
        if url in html_by_url:
            return html_by_url[url].encode("utf-8"), "text/html", None
        return image_bytes, "image/png", None

    monkeypatch.setattr(hx, "fetch_url_bytes", fake)


def compose_payload(urls):
    return {"card_id": "900200",
            "fields": [
                {"label": "Diameter (mm):", "field_id": "PROP[31][n0]",
                 "type": "text", "options": None, "value": "",
                 "locked": False},
            ],
            "owner_source_urls": list(urls),
            "owner_compose_parent": True}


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


# ---- image dedupe by content hash ----

def test_dedupe_identical_bytes_saved_once(monkeypatch, tmp_path):
    """Two pages embedding the SAME catalog screenshot (identical bytes):
    one file saved, both pages reference the shared path, unique_images
    has 1 entry covering both pages (also persisted in manifest.json)."""
    stub_fetch(monkeypatch,
               html_by_url={url: FIXTURE_HTML for url in PAGES},
               image_bytes=b"SAME" * 1000)
    manifest = hx.fetch_compose_attachments(
        PAGES, "900203-dedupe", work_parent=str(tmp_path))
    first_files = manifest["pages"][0]["image_files"]
    second_files = manifest["pages"][1]["image_files"]
    assert len(first_files) == 2 and len(second_files) == 2
    assert len(set(first_files + second_files)) == 1
    assert manifest["unique_images"] == [
        {"file": first_files[0], "pages": [0, 1]}]
    saved = [name for name in os.listdir(
        hx.compose_work_dir("900203-dedupe", str(tmp_path)))
        if name.startswith("img_")]
    assert len(saved) == 1
    with open(manifest["manifest"], encoding="utf-8") as f:
        persisted = json.load(f)
    assert persisted["unique_images"] == manifest["unique_images"]


def test_distinct_bytes_saved_separately(monkeypatch, tmp_path):
    """Different image bytes per page: two files, two unique entries."""
    pages = ["https://maker.example/p1", "https://maker.example/p2"]
    html_by_url = {
        pages[0]: ('<html><body>'
                   '<img src="/upload/medialibrary/a.png"></body></html>'),
        pages[1]: ('<html><body>'
                   '<img src="/upload/medialibrary/b.png"></body></html>'),
    }

    def fake(url, max_bytes):
        if url in html_by_url:
            return html_by_url[url].encode("utf-8"), "text/html", None
        if url.endswith("a.png"):
            return b"IMAGE-A" * 500, "image/png", None
        return b"IMAGE-B" * 500, "image/png", None

    monkeypatch.setattr(hx, "fetch_url_bytes", fake)
    manifest = hx.fetch_compose_attachments(
        pages, "900204-nodedupe", work_parent=str(tmp_path))
    assert len(manifest["pages"][0]["image_files"]) == 1
    assert len(manifest["pages"][1]["image_files"]) == 1
    assert (manifest["pages"][0]["image_files"]
            != manifest["pages"][1]["image_files"])
    assert len(manifest["unique_images"]) == 2
    assert manifest["unique_images"][0]["pages"] == [0]
    assert manifest["unique_images"][1]["pages"] == [1]


def test_batch_entry_carries_unique_images_and_dedupe_line(monkeypatch,
                                                           tmp_path):
    """Agent-visible batch entry gains the unique list; the composer
    instruction carries the read-each-unique-image-once line."""
    use_dirs(monkeypatch, tmp_path)
    stub_fetch(monkeypatch,
               html_by_url={url: FIXTURE_HTML for url in PAGES},
               image_bytes=b"SAME" * 1000)
    rid = _drop_request(compose_payload(PAGES))
    seen = {}

    def runner(prompt_file):
        with open(prompt_file, encoding="utf-8") as f:
            seen["doc"] = json.load(f)
        return True, json.dumps({rid: healthy_compose_items()}), ""

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    entry = seen["doc"]["batch"][0]
    unique = entry["attached_files"]["unique_images"]
    assert len(unique) == 1
    assert unique[0]["pages"] == [0, 1]
    assert "read each unique image ONCE" in \
        seen["doc"]["parent_composer_instruction"]


def test_compose_attachment_files_attaches_unique_once(tmp_path):
    """One --file per UNIQUE image even when pages share the path."""
    shared = str(tmp_path / "img_0_0.png")
    digest = str(tmp_path / "page_0.txt")
    manifest = str(tmp_path / "manifest.json")
    for path in (shared, digest, manifest):
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
    doc = {"batch": [{"request_id": "r", "compose_parent": True,
                       "attached_files": {
                           "manifest": manifest,
                           "pages": [
                               {"url": PAGES[0], "digest_file": digest,
                                "image_files": [shared, shared]},
                               {"url": PAGES[1], "digest_file": digest,
                                "image_files": [shared]}],
                           "unique_images": [
                               {"file": shared, "pages": [0, 1]}]}}]}
    files = hx.compose_attachment_files(doc)
    assert files.count(shared) == 1
    assert manifest in files and digest in files


# ---- image-URL extraction ----

def test_extract_prefers_medialibrary_pattern():
    urls = hx.extract_content_image_urls(FIXTURE_HTML,
                                         "https://maker.example/p1")
    assert urls == ["https://maker.example/upload/medialibrary/catalog/"
                    "s20r.png",
                    "https://maker.example/upload/medialibrary/catalog/"
                    "s20r_2.png"]


def test_extract_fallback_excludes_chrome():
    urls = hx.extract_content_image_urls(FALLBACK_HTML,
                                         "https://maker.example/p1")
    assert urls == ["https://maker.example/photos/cutter.jpg"]


def test_extract_no_images_means_empty():
    assert hx.extract_content_image_urls("<html><body>no imgs</body></html>",
                                         "https://maker.example/p1") == []


# ---- manifest building ----

def test_fetch_stage_builds_manifest(monkeypatch, tmp_path):
    stub_fetch(monkeypatch,
               html_by_url={url: FIXTURE_HTML for url in PAGES})
    manifest = hx.fetch_compose_attachments(
        PAGES, "900200-abc", work_parent=str(tmp_path))
    assert manifest["request_id"] == "900200-abc"
    assert len(manifest["pages"]) == 2
    first = manifest["pages"][0]
    assert first["url"] == PAGES[0]
    assert first["fetch_errors"] == []
    assert first["html_file"].endswith("page_0.html")
    assert os.path.isfile(first["html_file"])
    assert first["digest_file"].endswith("page_0.txt")
    assert os.path.isfile(first["digest_file"])
    assert len(first["image_files"]) == 2
    assert first["image_files"][0].endswith("img_0_0.png")
    assert all(os.path.isfile(path) for path in first["image_files"])
    assert os.path.isfile(manifest["manifest"])
    with open(manifest["manifest"], encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["request_id"] == "900200-abc"
    assert len(saved["pages"]) == 2
    assert saved["pages"][0]["digest_file"].endswith("page_0.txt")


def test_page_failure_recorded_run_continues(monkeypatch, tmp_path):
    stub_fetch(monkeypatch, html_by_url={PAGES[0]: FIXTURE_HTML},
               fail_urls=(PAGES[1],))
    manifest = hx.fetch_compose_attachments(
        PAGES, "900201-def", work_parent=str(tmp_path))
    assert manifest["pages"][0]["html_file"] is not None
    assert manifest["pages"][0]["digest_file"] is not None
    assert manifest["pages"][0]["fetch_errors"] == []
    failed = manifest["pages"][1]
    assert failed["html_file"] is None
    assert failed["digest_file"] is None
    assert failed["image_files"] == []
    assert failed["fetch_errors"] != []


def test_images_capped_per_page(monkeypatch, tmp_path):
    monkeypatch.setattr(hx, "COMPOSE_MAX_IMAGES_PER_PAGE", 2)
    many = "".join(
        '<img src="/upload/medialibrary/x%d.png">' % i for i in range(5))
    stub_fetch(monkeypatch, html_by_url={PAGES[0]: many})
    manifest = hx.fetch_compose_attachments(
        [PAGES[0]], "900202-ghi", work_parent=str(tmp_path))
    assert len(manifest["pages"][0]["image_files"]) == 2


# ---- compose integration ----

def _drop_request(payload, request_id="900200-rid"):
    hx.ensure_dirs()
    envelope = {"request_id": request_id,
                "received_at": "2026-01-01T00:00:00",
                "payload": payload}
    path = os.path.join(hx.REQUEST_DIR, request_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    return request_id


def test_compose_batch_wiring_and_single_invocation(monkeypatch, tmp_path):
    """Compose card with 2 URLs: attached files in batch, prompt carries
    the READ-the-attached-files line, agent invoked exactly once."""
    use_dirs(monkeypatch, tmp_path)
    stub_fetch(monkeypatch,
               html_by_url={url: FIXTURE_HTML for url in PAGES})
    rid = _drop_request(compose_payload(PAGES))
    calls = []
    seen = {}

    def runner(prompt_file):
        calls.append(prompt_file)
        with open(prompt_file, encoding="utf-8") as f:
            seen["doc"] = json.load(f)
        return True, json.dumps({rid: healthy_compose_items()}), ""

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    assert len(calls) == 1  # one agent invocation for the batch
    entry = seen["doc"]["batch"][0]
    assert entry["compose_parent"] is True
    attached = entry["attached_files"]
    assert attached["manifest"].endswith("manifest.json")
    assert len(attached["pages"]) == 2
    assert attached["pages"][0]["digest_file"].endswith("page_0.txt")
    assert "html_file" not in attached["pages"][0]
    assert len(attached["pages"][0]["image_files"]) == 2
    assert "READ the attached files" in \
        seen["doc"]["parent_composer_instruction"]
    assert "PAGE DIGEST" in seen["doc"]["parent_composer_instruction"]
    assert "page HTMLs" not in seen["doc"]["parent_composer_instruction"]
    # success cleans the work dir (manifest path's parent is gone)
    assert not os.path.exists(os.path.dirname(attached["manifest"]))


def test_page_fetch_failure_still_runs_agent(monkeypatch, tmp_path):
    """Total page failure: manifest records errors, run continues."""
    use_dirs(monkeypatch, tmp_path)
    stub_fetch(monkeypatch, fail_urls=tuple(PAGES))
    rid = _drop_request(compose_payload(PAGES))
    seen = {}

    def runner(prompt_file):
        with open(prompt_file, encoding="utf-8") as f:
            seen["doc"] = json.load(f)
        # read the manifest NOW: a successful run cleans the work dir
        with open(seen["doc"]["batch"][0]["attached_files"]["manifest"],
                  encoding="utf-8") as f:
            seen["manifest"] = json.load(f)
        return True, json.dumps({rid: healthy_compose_items()}), ""

    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["errors"] == 0
    entry = seen["doc"]["batch"][0]
    assert "attached_files" in entry  # manifest (with errors) attached
    assert seen["manifest"]["pages"][0]["fetch_errors"] != []
    assert seen["manifest"]["pages"][0]["html_file"] is None
    assert seen["manifest"]["pages"][0]["digest_file"] is None


def test_cleanup_keeps_dir_on_failure(monkeypatch, tmp_path):
    """Failed agent run: compose work dir kept for diagnosis."""
    use_dirs(monkeypatch, tmp_path)
    stub_fetch(monkeypatch,
               html_by_url={url: FIXTURE_HTML for url in PAGES[:1]})
    rid = _drop_request(compose_payload(PAGES[:1]))

    def failing(_prompt_file):
        return False, "", "boom"

    outcomes = hx.process_batch([{"request_id": rid,
                                  "payload": compose_payload(PAGES[:1])}],
                                PROFILE, runner=failing)
    assert outcomes[rid]["ok"] is False
    leftovers = [name for name in os.listdir(os.path.join(str(tmp_path),
                                                          "tmp"))
                 if name.startswith("compose-")]
    assert leftovers != []


# ---- timeout constant pin ----

def test_compose_timeout_default_is_1200():
    assert hx.OPENCODE_COMPOSE_TIMEOUT_S == 1200
    assert hx.OPENCODE_TIMEOUT_S == 600


# ---- default_runner: --file flags + timeout selection ----

def _batch_with_attachments(tmp_path, compose):
    manifest = str(tmp_path / "manifest.json")
    digest = str(tmp_path / "page_0.txt")
    img_a = str(tmp_path / "img_0_0.png")
    img_b = str(tmp_path / "img_0_1.png")
    for path in (manifest, digest, img_a, img_b):
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
    entry = {"request_id": "rid-x", "card_id": "900200",
             "identity": {"name": "n"}, "fields": []}
    if compose:
        entry["compose_parent"] = True
        entry["attached_files"] = {
            "manifest": manifest,
            "pages": [{"url": PAGES[0], "digest_file": digest,
                       "image_files": [img_a, img_b]}]}
    doc = {"category": "drills", "profile_contract": [],
           "locked_note": "", "batch": [entry]}
    dest = str(tmp_path / "batch.json")
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    return dest, [manifest, digest, img_a, img_b]


def _capture_run(monkeypatch, prompt_file):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["timeout"] = kwargs.get("timeout")

        class Proc:
            returncode = 0
            stdout = "{}"
            stderr = ""
        return Proc()

    monkeypatch.setattr("subprocess.run", fake_run)
    ok, _out, _err = hx.default_runner(prompt_file)
    assert ok is True
    return captured


def test_default_runner_passes_files_and_compose_timeout(monkeypatch,
                                                         tmp_path):
    dest, expected = _batch_with_attachments(tmp_path, compose=True)
    captured = _capture_run(monkeypatch, dest)
    files = [captured["cmd"][i + 1]
             for i, token in enumerate(captured["cmd"][:-1])
             if token == "--file"]
    for path in expected + [dest]:
        assert path in files
    assert captured["timeout"] == 1200


def test_default_runner_plain_batch_keeps_normal_timeout(monkeypatch,
                                                         tmp_path):
    dest, _ = _batch_with_attachments(tmp_path, compose=False)
    captured = _capture_run(monkeypatch, dest)
    files = [captured["cmd"][i + 1]
             for i, token in enumerate(captured["cmd"][:-1])
             if token == "--file"]
    assert files == [dest]
    assert captured["timeout"] == 600


def test_default_runner_attaches_digests_never_html(monkeypatch, tmp_path):
    """Pin: full page HTMLs are never attached (input-limit fix).

    Even when the batch entry still carries a legacy html_file path
    pointing at an existing file, only the digest travels.
    """
    dest, expected = _batch_with_attachments(tmp_path, compose=True)
    legacy_html = str(tmp_path / "page_0.html")
    with open(legacy_html, "w", encoding="utf-8") as f:
        f.write("<html>full page, never attached</html>")
    with open(dest, encoding="utf-8") as f:
        doc = json.load(f)
    doc["batch"][0]["attached_files"]["pages"][0]["html_file"] = legacy_html
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    captured = _capture_run(monkeypatch, dest)
    files = [captured["cmd"][i + 1]
             for i, token in enumerate(captured["cmd"][:-1])
             if token == "--file"]
    for path in expected + [dest]:
        assert path in files
    assert legacy_html not in files
    assert not any(path.endswith(".html") for path in files)
