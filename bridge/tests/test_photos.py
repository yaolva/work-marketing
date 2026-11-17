"""PHOTOS post-compose stage tests: trim, rotate, classify, exclude,
fallback, fail-open, idempotence.

Synthetic fixtures only (Pillow-generated white background + dark shape).
The vision runner is always stubbed — no network in tests.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
"""

import hashlib
import io
import json
import os
import sys

import pytest

PIL_Image = pytest.importorskip("PIL.Image")
PIL_Draw = pytest.importorskip("PIL.ImageDraw")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402
import photos  # noqa: E402


# ---- synthetic fixtures ----

def make_image(size, rect=None):
    """White RGB image with an optional dark rect (l, t, r, b)."""
    img = PIL_Image.new("RGB", size, "white")
    if rect is not None:
        PIL_Draw.Draw(img).rectangle(rect, fill=(30, 30, 30))
    return img


def png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def corner_mark(size, corner, side=10):
    """White image with a dark square in one corner."""
    width, height = size
    anchors = {
        "top-left": (0, 0),
        "top-right": (width - side, 0),
        "bottom-left": (0, height - side),
        "bottom-right": (width - side, height - side),
    }
    left, top = anchors[corner]
    return make_image(size, (left, top, left + side - 1, top + side - 1))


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
    monkeypatch.setattr(hx, "DOCS_DIR", os.path.join(root, "docs"))
    monkeypatch.setattr(hx, "COMPOSE_WORK_PARENT",
                        os.path.join(root, "tmp"))
    prompt_path = os.path.join(root, "filldraft.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write("compose prompt v1\n")
    monkeypatch.setattr(hx, "COMPOSE_PROMPT_PATH", prompt_path)
    for slug in ("drills", "turning-tools"):
        with open(os.path.join(root, slug + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump({"fields": []}, f)
    with open(os.path.join(root, "registry.json"), "w",
              encoding="utf-8") as f:
        json.dump({}, f)
    hx.ensure_dirs()
    return root


def write_page(work_dir, idx, img_names, host="https://maker.example"):
    """Saved page HTML embedding <img> tags; returns (html_path, urls)."""
    urls = ["%s/img%d_%d.png" % (host, idx, pos)
            for pos in range(len(img_names))]
    tags = "".join('<img src="%s">' % url for url in urls)
    path = os.path.join(work_dir, "page_%d.html" % idx)
    with open(path, "w", encoding="utf-8") as f:
        f.write("<html><body>%s</body></html>" % tags)
    return path, urls


def stub_env(monkeypatch, url_bytes):
    """Stub hx.fetch_url_bytes with canned bytes per image URL."""
    def fake(url, max_bytes):
        if url in url_bytes:
            return url_bytes[url], "image/png", None
        return None, "", "stubbed: unknown url"
    monkeypatch.setattr(hx, "fetch_url_bytes", fake)
    return fake


def verdict(kind, corner, name, uncertain=False, note=""):
    return {"file": name, "kind": kind, "tip_corner": corner,
            "uncertain": uncertain, "note": note}


# ---- config defaults pin ----

def test_photos_config_defaults():
    assert photos.PHOTOS_IMAGES_PER_PAGE == 8
    assert photos.PHOTOS_JPEG_QUALITY == 88
    assert photos.PHOTOS_WHITE_THRESHOLD == 240
    assert photos.PHOTOS_MARGIN_FRACTION == pytest.approx(0.10)
    assert photos.PHOTOS_VISION_TIMEOUT_S == 600


# ---- trim ----

def test_trim_margin_ten_percent():
    """200x100 object on 400x400 white -> 240x120 crop (~10% margins)."""
    img = make_image((400, 400), (100, 100, 299, 199))
    out, note = photos.trim_with_margin(img)
    assert out.size == (240, 120)
    assert note == ""


def test_trim_margin_clamped_at_image_bounds():
    """Object touching the edge: margins clamp, crop stays in bounds."""
    img = make_image((200, 200), (0, 0, 50, 190))
    out, _note = photos.trim_with_margin(img)
    width, height = out.size
    assert width <= 200 and height <= 200
    assert width > 50 and height > 190  # margins added where possible


def test_trim_all_white_returns_original_with_note():
    img = make_image((120, 90))
    out, note = photos.trim_with_margin(img)
    assert out.size == (120, 90)
    assert "background" in note


# ---- rotation mapping (all four tip corners) ----

@pytest.mark.parametrize("corner", ["top-left", "top-right",
                                    "bottom-left", "bottom-right"])
def test_rotation_tip_reaches_top_left(corner):
    """Dark marker starts at `corner`; after rotation it sits top-left."""
    img = corner_mark((100, 60), corner)
    out, degrees = photos.rotate_tip_to_top_left(img, corner)
    assert degrees == photos.ROTATION_CCW_FOR_TIP[corner]
    box = photos.foreground_bbox(out)
    assert box is not None
    center_x = (box[0] + box[2]) / 2
    center_y = (box[1] + box[3]) / 2
    assert center_x < out.size[0] / 2
    assert center_y < out.size[1] / 2


def test_rotation_degrees_match_spec():
    assert photos.ROTATION_CCW_FOR_TIP == {
        "top-left": 0, "top-right": 90,
        "bottom-right": 180, "bottom-left": 270}


def test_unknown_corner_means_no_rotation():
    img = corner_mark((100, 60), "bottom-right")
    out, degrees = photos.rotate_tip_to_top_left(img, None)
    assert degrees == 0
    assert out.size == (100, 60)


# ---- verdict normalization ----

def test_normalize_verdict_honest_on_garbage():
    bad = photos.normalize_verdict({"file": "a.png", "kind": "photo"})
    assert bad["uncertain"] is True
    bad_corner = photos.normalize_verdict(
        {"file": "a.png", "kind": "product-photo", "tip_corner": "up"})
    assert bad_corner["uncertain"] is True
    assert bad_corner["tip_corner"] is None


def test_classify_images_parses_array_and_maps_basenames():
    def runner(paths, _instruction):
        assert all(os.path.isabs(p) or "/" in p for p in paths)
        return True, ('[{"file": "%s", "kind": "product-photo", '
                      '"tip_corner": "top-left"}]' % os.path.basename(
                          paths[0])), ""
    verdicts = photos.classify_images(["/work/ph_0_0.png"], runner=runner)
    assert verdicts["ph_0_0.png"]["tip_corner"] == "top-left"


def test_classify_images_positional_fallback_without_basenames():
    """Harness hides basenames (descriptive file labels instead): with
    equal counts and zero basename hits, verdicts map index-to-index."""
    def runner(_paths, _instruction):
        return True, ('[{"file": "image 1 of 2: tool R", '
                      '"kind": "product-photo", '
                      '"tip_corner": "bottom-right"}, '
                      '{"file": "image 2 of 2: table", '
                      '"kind": "catalog-screenshot", '
                      '"tip_corner": "none"}]'), ""
    verdicts = photos.classify_images(["/work/ph_0_0.png",
                                       "/work/ph_0_1.png"], runner=runner)
    assert verdicts["ph_0_0.png"]["tip_corner"] == "bottom-right"
    assert verdicts["ph_0_1.png"]["kind"] == "catalog-screenshot"
    assert "attachment order" in verdicts["ph_0_0.png"]["note"]


def test_classify_images_unequal_counts_stay_uncertain():
    """Fewer verdicts than images and no basename hits: no guessing."""
    def runner(_paths, _instruction):
        return True, ('[{"file": "some image", "kind": "product-photo", '
                      '"tip_corner": "top-left"}]'), ""
    verdicts = photos.classify_images(["/work/ph_0_0.png",
                                       "/work/ph_0_1.png"], runner=runner)
    assert verdicts == {}


def test_classify_images_raises_on_garbage():
    def runner(_paths, _instruction):
        return True, "no json here", ""
    with pytest.raises(photos.PhotosVisionError):
        photos.classify_images(["/work/ph_0_0.png"], runner=runner)


# ---- pale-tint trim (min-RGB semantics) ----

def test_trim_pale_yellow_survives_as_foreground():
    """(255,255,220) pale yellow: min-RGB 220 < 240 -> foreground per spec.

    Regression: luminance thresholding read L(~251) as background and
    trimmed light-coloured tool edges away.
    """
    img = PIL_Image.new("RGB", (100, 100), (255, 255, 255))
    PIL_Draw.Draw(img).rectangle([20, 20, 79, 79], fill=(255, 255, 220))
    box = photos.foreground_bbox(img)
    assert box is not None
    assert box[0] <= 20 and box[1] <= 20
    assert box[2] >= 80 and box[3] >= 80
    out, _note = photos.trim_with_margin(img)
    assert out.size[0] < 100 and out.size[1] < 100  # actually trimmed


# ---- multi-run reuse (Bug A / Bug B regression pins) ----

def run_photos_round(tmp_path, monkeypatch, docs, tag, url_bytes,
                     classify_fn, card_id="900400"):
    """One photos stage run with its own work dir but a SHARED docs dir."""
    work_dir = os.path.join(str(tmp_path), "work_%s" % tag)
    os.makedirs(work_dir)
    html_path, _urls = write_page(work_dir, 0, list(url_bytes))
    stub_env(monkeypatch, url_bytes)
    manifest = {"request_id": "rid", "work_dir": work_dir,
                "pages": [{"idx": 0, "url": "https://maker.example/p0",
                           "html_file": html_path, "digest_file": None,
                           "image_files": []}],
                "unique_images": []}
    return photos.process_compose_photos(
        card_id, manifest, docs, "turning-tools",
        fetch_fn=hx.fetch_url_bytes,
        extract_fn=hx.extract_content_image_urls,
        ext_fn=hx.image_extension, classify_fn=classify_fn)


def classify_by_content(photo_digest, shot_digest, corner="top-left"):
    """Vision stub routing by image bytes (stable across re-runs)."""
    def classify(paths):
        out = {}
        for path in paths:
            with open(path, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            base = os.path.basename(path)
            if digest == shot_digest:
                out[base] = verdict("catalog-screenshot", None, base)
            else:
                assert digest == photo_digest, digest
                out[base] = verdict("product-photo", corner, base)
        return out
    return classify


def manifest_by_hash(card_dir):
    with open(os.path.join(card_dir, "photos_manifest.json"),
              encoding="utf-8") as f:
        manifest = json.load(f)
    return {entry["content_hash"]: entry for entry in manifest["images"]}


def test_reused_screenshot_stays_excluded_across_runs(tmp_path,
                                                      monkeypatch):
    """Bug A: a confidently excluded screenshot is NOT re-included when
    a sibling image changes (stays out without re-vision)."""
    product = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    shot = png_bytes(make_image((300, 200), (10, 10, 290, 190)))
    shot_digest = hashlib.sha256(shot).hexdigest()
    photo_digest = hashlib.sha256(product).hexdigest()
    docs = os.path.join(str(tmp_path), "docs")
    seen = []

    def classify(paths):
        seen.append(sorted(os.path.basename(p) for p in paths))
        return classify_by_content(photo_digest, shot_digest)(paths)

    url_a = "https://maker.example/img0_0.png"
    url_b = "https://maker.example/img0_1.png"
    one = run_photos_round(tmp_path, monkeypatch, docs, "r1",
                           {url_a: product, url_b: shot}, classify)
    assert one["status"] == "ok"
    assert one["outputs"] == ["01.jpg"]
    card_dir = os.path.join(docs, "photos", "900400")
    assert not os.path.isfile(os.path.join(card_dir, "02.jpg"))

    changed = png_bytes(make_image((300, 300), (90, 90, 210, 210)))
    changed_digest = hashlib.sha256(changed).hexdigest()

    def classify2(paths):
        seen.append(sorted(os.path.basename(p) for p in paths))
        return classify_by_content(changed_digest, shot_digest)(paths)

    two = run_photos_round(tmp_path, monkeypatch, docs, "r2",
                           {url_a: changed, url_b: shot}, classify2)
    assert two["status"] == "ok"
    assert two["outputs"] == ["01.jpg"]
    assert not os.path.isfile(os.path.join(card_dir, "02.jpg"))
    assert len(seen) == 2 and len(seen[1]) == 1  # screenshot not re-sent
    by_hash = manifest_by_hash(card_dir)
    shot_entry = by_hash[shot_digest]
    assert shot_entry["kind"] == "catalog-screenshot"
    assert shot_entry["output_file"] is None
    assert shot_entry["verdict_status"] == "confident"
    assert "excluded" in shot_entry["note"]


def test_uncertain_fallback_persists_when_vision_still_down(tmp_path,
                                                            monkeypatch):
    """Bug B1: with vision still down, the previous fallback output is
    KEPT (bytes reused), the note stays honest, the file must not vanish."""
    first = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    shot = png_bytes(make_image((300, 200), (10, 10, 290, 190)))
    shot_digest = hashlib.sha256(shot).hexdigest()
    docs = os.path.join(str(tmp_path), "docs")
    card_dir = os.path.join(docs, "photos", "900400")
    url_a = "https://maker.example/img0_0.png"
    url_b = "https://maker.example/img0_1.png"

    def boom(_paths):
        raise RuntimeError("model endpoint down")

    one = run_photos_round(tmp_path, monkeypatch, docs, "r1",
                           {url_a: first, url_b: shot}, boom)
    assert one["status"] == "ok"
    assert one["outputs"] == ["01.jpg", "02.jpg"]
    old_second = open(os.path.join(card_dir, "02.jpg"), "rb").read()

    changed = png_bytes(make_image((300, 300), (90, 90, 210, 210)))
    two = run_photos_round(tmp_path, monkeypatch, docs, "r2",
                           {url_a: shot, url_b: changed}, boom)
    assert two["status"] == "ok"
    assert two["outputs"] == ["01.jpg", "02.jpg"]
    # The kept fallback moved 02.jpg -> 01.jpg with identical bytes.
    assert open(os.path.join(card_dir, "01.jpg"), "rb").read() == old_second
    by_hash = manifest_by_hash(card_dir)
    kept = by_hash[shot_digest]
    assert kept["output_file"] == "01.jpg"
    assert kept["verdict_status"] == "uncertain"
    assert "uncertain" in kept["note"]
    assert "unrotated" in kept["note"]
    assert kept["rotation_deg_ccw"] == 0


def test_uncertain_fallback_removed_with_note_on_recovery(tmp_path,
                                                          monkeypatch):
    """Bug B2: vision recovers and confidently says screenshot -> the
    previously delivered fallback is removed WITH an explicit note."""
    first = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    shot = png_bytes(make_image((300, 200), (10, 10, 290, 190)))
    shot_digest = hashlib.sha256(shot).hexdigest()
    docs = os.path.join(str(tmp_path), "docs")
    card_dir = os.path.join(docs, "photos", "900400")
    url_a = "https://maker.example/img0_0.png"
    url_b = "https://maker.example/img0_1.png"

    def boom(_paths):
        raise RuntimeError("model endpoint down")

    one = run_photos_round(tmp_path, monkeypatch, docs, "r1",
                           {url_a: first, url_b: shot}, boom)
    assert one["outputs"] == ["01.jpg", "02.jpg"]

    changed = png_bytes(make_image((300, 300), (90, 90, 210, 210)))
    healthy = classify_by_content(hashlib.sha256(changed).hexdigest(),
                                  shot_digest)
    two = run_photos_round(tmp_path, monkeypatch, docs, "r2",
                           {url_a: changed, url_b: shot}, healthy)
    assert two["status"] == "ok"
    assert two["outputs"] == ["01.jpg"]
    assert not os.path.isfile(os.path.join(card_dir, "02.jpg"))
    by_hash = manifest_by_hash(card_dir)
    removed = by_hash[shot_digest]
    assert removed["output_file"] is None
    assert removed["verdict_status"] == "confident"
    assert "removed" in removed["note"]
    assert "02.jpg" in removed["note"]
    assert "uncertain fallback" in removed["note"]


def test_uncertain_fallback_promoted_to_confident(tmp_path, monkeypatch):
    """Bug B complement: vision recovers with product-photo -> the old
    fallback is promoted through the normal confident path (rotated)."""
    first = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    tool = png_bytes(make_image((300, 300), (60, 60, 200, 200)))
    tool_digest = hashlib.sha256(tool).hexdigest()
    docs = os.path.join(str(tmp_path), "docs")
    card_dir = os.path.join(docs, "photos", "900400")
    url_a = "https://maker.example/img0_0.png"
    url_b = "https://maker.example/img0_1.png"

    def boom(_paths):
        raise RuntimeError("model endpoint down")

    one = run_photos_round(tmp_path, monkeypatch, docs, "r1",
                           {url_a: first, url_b: tool}, boom)
    assert one["outputs"] == ["01.jpg", "02.jpg"]

    changed = png_bytes(make_image((300, 300), (90, 90, 210, 210)))

    def route(paths):
        out = {}
        for path in paths:
            with open(path, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            base = os.path.basename(path)
            if digest == tool_digest:
                out[base] = verdict("product-photo", "top-right", base)
            else:
                out[base] = verdict("product-photo", "top-left", base)
        return out

    two = run_photos_round(tmp_path, monkeypatch, docs, "r2",
                           {url_a: changed, url_b: tool}, route)
    assert two["status"] == "ok"
    assert two["outputs"] == ["01.jpg", "02.jpg"]
    by_hash = manifest_by_hash(card_dir)
    promoted = by_hash[tool_digest]
    assert promoted["output_file"] is not None
    assert promoted["verdict_status"] == "confident"
    assert promoted["rotation_deg_ccw"] == 90


# ---- full stage: exclusion, fallback, idempotence ----

def run_stage(tmp_path, monkeypatch, url_bytes, classify_fn,
              card_id="900400"):
    work_dir = os.path.join(str(tmp_path), "work")
    os.makedirs(work_dir)
    html_path, _urls = write_page(work_dir, 0, list(url_bytes))
    stub_env(monkeypatch, url_bytes)
    manifest = {"request_id": "rid", "work_dir": work_dir,
                "pages": [{"idx": 0, "url": "https://maker.example/p0",
                           "html_file": html_path, "digest_file": None,
                           "image_files": []}],
                "unique_images": []}
    docs = os.path.join(str(tmp_path), "docs")
    return photos.process_compose_photos(
        card_id, manifest, docs, "turning-tools",
        fetch_fn=hx.fetch_url_bytes,
        extract_fn=hx.extract_content_image_urls,
        ext_fn=hx.image_extension, classify_fn=classify_fn), docs


def test_screenshot_excluded_product_saved_rotated(tmp_path, monkeypatch):
    """product-photo -> 01.jpg rotated; catalog-screenshot excluded."""
    product = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    shot = png_bytes(make_image((300, 200), (10, 10, 290, 190)))
    seen = []

    def classify(paths):
        seen.append(sorted(os.path.basename(p) for p in paths))
        names = sorted(os.path.basename(p) for p in paths)
        return {names[0]: verdict("product-photo", "top-right", names[0]),
                names[1]: verdict("catalog-screenshot", None, names[1])}

    summary, docs = run_stage(tmp_path, monkeypatch,
                              {"https://maker.example/img0_0.png": product,
                               "https://maker.example/img0_1.png": shot},
                              classify)
    assert summary["status"] == "ok"
    card_dir = os.path.join(docs, "photos", "900400")
    assert os.path.isfile(os.path.join(card_dir, "01.jpg"))
    assert not os.path.isfile(os.path.join(card_dir, "02.jpg"))
    assert sorted(os.listdir(os.path.join(card_dir, "originals"))) != []
    with open(os.path.join(card_dir, "photos_manifest.json"),
              encoding="utf-8") as f:
        manifest = json.load(f)
    by_kind = {entry["kind"]: entry for entry in manifest["images"]}
    assert by_kind["product-photo"]["output_file"] == "01.jpg"
    assert by_kind["product-photo"]["rotation_deg_ccw"] == 90
    assert by_kind["catalog-screenshot"]["output_file"] is None
    assert "excluded" in by_kind["catalog-screenshot"]["note"]
    for entry in manifest["images"]:
        assert entry["source_page_url"] == "https://maker.example/p0"
        assert entry["content_hash"]
    # The rotated output is square here; assert orientation via pixels:
    # top-right verdict on a centered rect is symmetric, so check the
    # manifest degree (pixel proof lives in the unit rotation tests).


def test_vision_failure_falls_back_to_unrotated(tmp_path, monkeypatch):
    """Vision error -> trimmed image saved UNROTATED + manifest note."""
    product = png_bytes(make_image((300, 300), (80, 80, 220, 220)))

    def classify(_paths):
        raise RuntimeError("model endpoint down")

    summary, docs = run_stage(tmp_path, monkeypatch,
                              {"https://maker.example/img0_0.png": product},
                              classify)
    assert summary["status"] == "ok"
    card_dir = os.path.join(docs, "photos", "900400")
    assert os.path.isfile(os.path.join(card_dir, "01.jpg"))
    with open(os.path.join(card_dir, "photos_manifest.json"),
              encoding="utf-8") as f:
        manifest = json.load(f)
    entry = manifest["images"][0]
    assert entry["rotation_deg_ccw"] == 0
    assert "vision failed" in entry["note"]
    assert "vision failed" in manifest.get("vision_note", "")


def test_uncertain_single_verdict_falls_back(tmp_path, monkeypatch):
    """Garbage kind for one image -> that image unrotated, other rotated."""
    first = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    second = png_bytes(make_image((300, 300), (60, 60, 200, 200)))

    def classify(paths):
        names = sorted(os.path.basename(p) for p in paths)
        return {names[0]: verdict("product-photo", "bottom-right",
                                  names[0]),
                names[1]: {"file": names[1], "kind": "weird",
                           "tip_corner": "up", "uncertain": True,
                           "note": "unknown kind 'weird'"}}

    summary, docs = run_stage(tmp_path, monkeypatch,
                              {"https://maker.example/img0_0.png": first,
                               "https://maker.example/img0_1.png": second},
                              classify)
    assert summary["status"] == "ok"
    with open(os.path.join(docs, "photos", "900400",
                           "photos_manifest.json"),
              encoding="utf-8") as f:
        manifest = json.load(f)
    by_output = {entry["output_file"]: entry
                 for entry in manifest["images"] if entry["output_file"]}
    assert set(by_output) == {"01.jpg", "02.jpg"}
    first_entry = next(entry for entry in manifest["images"]
                       if entry["content_hash"] == hashlib.sha256(
                           first).hexdigest())
    second_entry = next(entry for entry in manifest["images"]
                        if entry["content_hash"] == hashlib.sha256(
                            second).hexdigest())
    assert first_entry["rotation_deg_ccw"] == 180
    assert second_entry["rotation_deg_ccw"] == 0
    assert "uncertain" in second_entry["note"] or \
        "weird" in second_entry["note"]


def test_idempotence_same_hashes_skip_second_run(tmp_path, monkeypatch):
    """Repeat run with unchanged bytes: skipped, vision called once."""
    product = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    calls = []

    def classify(paths):
        calls.append(list(paths))
        names = [os.path.basename(p) for p in paths]
        return {name: verdict("product-photo", "top-left", name)
                for name in names}

    url_bytes = {"https://maker.example/img0_0.png": product}
    work_dir = os.path.join(str(tmp_path), "work")
    os.makedirs(work_dir)
    html_path, _urls = write_page(work_dir, 0, list(url_bytes))
    stub_env(monkeypatch, url_bytes)
    manifest = {"request_id": "rid", "work_dir": work_dir,
                "pages": [{"idx": 0, "url": "https://maker.example/p0",
                           "html_file": html_path, "digest_file": None,
                           "image_files": []}],
                "unique_images": []}
    docs = os.path.join(str(tmp_path), "docs")
    kwargs = dict(fetch_fn=hx.fetch_url_bytes,
                  extract_fn=hx.extract_content_image_urls,
                  ext_fn=hx.image_extension, classify_fn=classify)
    first = photos.process_compose_photos("900400", manifest, docs,
                                          "turning-tools", **kwargs)
    assert first["status"] == "ok"
    assert len(calls) == 1
    card_dir = os.path.join(docs, "photos", "900400")
    before = open(os.path.join(card_dir, "01.jpg"), "rb").read()
    second = photos.process_compose_photos("900400", manifest, docs,
                                           "turning-tools", **kwargs)
    assert second["status"] == "skipped"
    assert len(calls) == 1  # no second vision pass
    after = open(os.path.join(card_dir, "01.jpg"), "rb").read()
    assert before == after  # folder left intact


def test_changed_image_only_new_one_reprocessed(tmp_path, monkeypatch):
    """Changed bytes -> vision sees ONLY the new file; old verdict reused."""
    first = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    calls = []

    def classify(paths):
        calls.append(sorted(os.path.basename(p) for p in paths))
        return {os.path.basename(p): verdict("product-photo", "top-left",
                                             os.path.basename(p))
                for p in paths}

    url_bytes = {"https://maker.example/img0_0.png": first}
    work_dir = os.path.join(str(tmp_path), "work")
    os.makedirs(work_dir)
    html_path, _urls = write_page(work_dir, 0, list(url_bytes))
    stub_env(monkeypatch, url_bytes)
    manifest = {"request_id": "rid", "work_dir": work_dir,
                "pages": [{"idx": 0, "url": "https://maker.example/p0",
                           "html_file": html_path, "digest_file": None,
                           "image_files": []}],
                "unique_images": []}
    docs = os.path.join(str(tmp_path), "docs")
    kwargs = dict(fetch_fn=hx.fetch_url_bytes,
                  extract_fn=hx.extract_content_image_urls,
                  ext_fn=hx.image_extension, classify_fn=classify)
    one = photos.process_compose_photos("900400", manifest, docs,
                                        "turning-tools", **kwargs)
    assert one["status"] == "ok"
    assert len(calls) == 1
    # Change the image bytes (same URL): new hash -> reprocessed alone.
    second_bytes = png_bytes(make_image((300, 300), (90, 90, 210, 210)))
    url_bytes["https://maker.example/img0_0.png"] = second_bytes
    two = photos.process_compose_photos("900400", manifest, docs,
                                        "turning-tools", **kwargs)
    assert two["status"] == "ok"
    assert len(calls) == 2
    assert len(calls[1]) == 1  # only the new file through vision
    with open(os.path.join(docs, "photos", "900400",
                           "photos_manifest.json"),
              encoding="utf-8") as f:
        manifest_doc = json.load(f)
    assert manifest_doc["images"][0]["content_hash"] == hashlib.sha256(
        second_bytes).hexdigest()


# ---- executor wiring: fail-open + cache path ----

def compose_payload(card_id="900401"):
    return {"card_id": card_id,
            "fields": [
                {"label": "Polnoe opisanie", "field_id": "DETAIL_TEXT",
                 "type": "textarea", "options": None, "value": "",
                 "locked": False},
            ],
            "owner_compose_parent": True}


def compose_items(rid):
    return [{"field_id": "DETAIL_TEXT",
             "value": "<p>intro</p><table><tr><th>col</th></tr></table>",
             "source_url": ["https://maker.example/p1"],
             "confidence": 0.8, "needs_manual_review": False}]


def test_compose_success_calls_photos_stage(tmp_path, monkeypatch):
    """Fresh compose success triggers the photos hook exactly once."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900401-abc"
    batch = [{"request_id": rid, "payload": compose_payload("900401")}]
    calls = []

    def runner(_prompt_file):
        return True, json.dumps({rid: compose_items(rid)}), ""

    monkeypatch.setattr(hx, "run_photos_stage",
                        lambda *args: calls.append(args) or {"status": "ok"})
    outcomes = hx.process_batch(batch, {"fields": []}, runner=runner,
                                category="turning-tools")
    assert outcomes[rid]["ok"] is True
    assert len(calls) == 1
    assert calls[0][0] == rid


def test_photos_error_does_not_fail_compose(tmp_path, monkeypatch):
    """Fail-open: a raising photos hook still leaves the compose ok."""

    use_dirs(monkeypatch, tmp_path)
    rid = "900402-abc"
    batch = [{"request_id": rid, "payload": compose_payload("900402")}]

    def runner(_prompt_file):
        return True, json.dumps({rid: compose_items(rid)}), ""

    def boom(*_args):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(hx, "run_photos_stage", boom)
    outcomes = hx.process_batch(batch, {"fields": []}, runner=runner,
                                category="turning-tools")
    assert outcomes[rid]["ok"] is True
    assert os.path.isfile(os.path.join(hx.RESULT_DIR, rid + ".json"))


def test_non_compose_batch_skips_photos(tmp_path, monkeypatch):
    """Ordinary (non-parent) cards never trigger the photos hook."""
    use_dirs(monkeypatch, tmp_path)
    rid = "900403-abc"
    payload = compose_payload("900403")
    del payload["owner_compose_parent"]
    batch = [{"request_id": rid, "payload": payload}]

    def runner(_prompt_file):
        return True, json.dumps({rid: compose_items(rid)}), ""

    def boom(*_args):
        raise AssertionError("photos must not run here")

    monkeypatch.setattr(hx, "run_photos_stage", boom)
    outcomes = hx.process_batch(batch, {"fields": []}, runner=runner,
                                category="turning-tools")
    assert outcomes[rid]["ok"] is True


def test_cache_resend_does_not_touch_photos(tmp_path, monkeypatch):
    """Cache re-send path serves without invoking the photos stage."""
    use_dirs(monkeypatch, tmp_path)
    card_id = "900404"
    old_rid = card_id + "-oldhash1234"
    new_rid = card_id + "-newhash5678"
    urls = ["https://maker.example/p1"]
    old_payload = compose_payload(card_id)
    old_payload["owner_source_urls"] = list(urls)
    envelope = {"request_id": old_rid, "received_at": "2026-01-01T00:00:00",
                "payload": old_payload}
    with open(os.path.join(hx.REQUEST_DIR, old_rid + ".json"), "w",
              encoding="utf-8") as f:
        json.dump(envelope, f)
    with open(os.path.join(hx.RESULT_DIR, old_rid + ".json"), "w",
              encoding="utf-8") as f:
        json.dump({"request_id": old_rid, "card_id": card_id,
                   "category": "drills", "produced_at": "2026-01-01",
                   "agent": "filldraft", "model": "x", "attempts": 1,
                   "fill_plan": {"items": []}, "brand_ids_attached": 0,
                   "validation": {"stripped_locked": [], "dropped": [],
                                  "forced_review": []},
                   "agent_items_raw": compose_items(old_rid),
                   "prompt_fingerprint": hx.compose_prompt_fingerprint()},
                  f)
    new_payload = compose_payload(card_id)
    new_payload["owner_source_urls"] = list(urls)
    envelope = {"request_id": new_rid, "received_at": "2026-01-02T00:00:00",
                "payload": new_payload}
    with open(os.path.join(hx.REQUEST_DIR, new_rid + ".json"), "w",
              encoding="utf-8") as f:
        json.dump(envelope, f)

    def runner(_prompt_file):
        raise AssertionError("agent must not run on compose re-send")

    def boom(*_args):
        raise AssertionError("photos must not run on cache re-send")

    monkeypatch.setattr(hx, "run_photos_stage", boom)
    summary = hx.run_once(runner=runner)
    assert summary["done"] == 1 and summary["invocations"] == 0


# ---- round-3 review fixes: F9 summary honesty, F10 vanished-source
# provenance, F11 pre-fix manifest upgrade ----

def test_summary_counts_uncertain_fallbacks_separately(tmp_path,
                                                       monkeypatch):
    """F9: both images uncertain (vision down) -> the summary/log line
    must NOT label the numbered fallbacks as product photos."""
    first = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    second = png_bytes(make_image((300, 300), (60, 60, 200, 200)))

    def boom(_paths):
        raise RuntimeError("model endpoint down")

    summary, _docs = run_stage(tmp_path, monkeypatch,
                               {"https://maker.example/img0_0.png": first,
                                "https://maker.example/img0_1.png": second},
                               boom)
    assert summary["status"] == "ok"
    assert summary["outputs"] == ["01.jpg", "02.jpg"]
    assert "0 product photo(s)" in summary["note"]
    assert "2 kept as uncertain fallback" in summary["note"]


def test_vanished_source_leaves_removal_entry(tmp_path, monkeypatch):
    """F10: r1 delivers 01+02; r2 serves only one image -> the sweep
    deletes the vanished output but the manifest keeps an explicit
    removal entry (hash + old filename + reason)."""
    first = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    second = png_bytes(make_image((300, 300), (60, 60, 200, 200)))
    first_digest = hashlib.sha256(first).hexdigest()
    docs = os.path.join(str(tmp_path), "docs")
    card_dir = os.path.join(docs, "photos", "900400")
    url_a = "https://maker.example/img0_0.png"
    url_b = "https://maker.example/img0_1.png"

    def route(paths):
        return {os.path.basename(p):
                verdict("product-photo", "top-left",
                        os.path.basename(p)) for p in paths}

    def run_urls(tag, page_urls, blobs):
        # NOTE: the shared write_page() helper always renders
        # img<idx>_<pos>.png URLs, so a shrinking page needs explicit
        # URLs here (r2 must serve ONLY url_b, not a renamed img0_0).
        work_dir = os.path.join(str(tmp_path), "work_%s" % tag)
        os.makedirs(work_dir)
        html_path = os.path.join(work_dir, "page_0.html")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write("<html><body>" + "".join(
                '<img src="%s">' % url for url in page_urls)
                + "</body></html>")
        stub_env(monkeypatch, blobs)
        manifest = {"request_id": "rid", "work_dir": work_dir,
                    "pages": [{"idx": 0, "url": "https://maker.example/p0",
                               "html_file": html_path, "digest_file": None,
                               "image_files": []}],
                    "unique_images": []}
        return photos.process_compose_photos(
            "900400", manifest, docs, "turning-tools",
            fetch_fn=hx.fetch_url_bytes,
            extract_fn=hx.extract_content_image_urls,
            ext_fn=hx.image_extension, classify_fn=route)

    one = run_urls("r1", [url_a, url_b], {url_a: first, url_b: second})
    assert one["status"] == "ok"
    assert one["outputs"] == ["01.jpg", "02.jpg"]
    assert "2 product photo(s)" in one["note"]

    two = run_urls("r2", [url_b], {url_b: second})
    assert two["status"] == "ok"
    assert two["outputs"] == ["01.jpg"]
    assert not os.path.isfile(os.path.join(card_dir, "02.jpg"))
    by_hash = manifest_by_hash(card_dir)
    assert first_digest in by_hash
    removed = by_hash[first_digest]
    assert removed["output_file"] is None
    assert removed.get("source_vanished") is True
    assert "removed: source image no longer present" in removed["note"]
    assert "01.jpg" in removed["note"]

    # A third identical run stays stable: no duplicate removal entry,
    # the confident-skip fires (removal notices don't block it).
    three = run_urls("r3", [url_b], {url_b: second})
    assert three["status"] == "skipped"
    by_hash = manifest_by_hash(card_dir)
    assert len(by_hash) == 2
    assert by_hash[first_digest].get("source_vanished") is True


def write_prefix_manifest(card_dir, rows):
    """Simulate a manifest written before verdict_status existed."""
    assert all("verdict_status" not in row for row in rows)
    with open(os.path.join(card_dir, "photos_manifest.json"), "w",
              encoding="utf-8") as f:
        json.dump({"card_id": "900400", "category": "turning-tools",
                   "produced_at": "2026-11-01T00:00:00+00:00",
                   "config": {}, "images": rows}, f)


def test_prefix_manifest_without_verdict_status_upgrades(tmp_path,
                                                         monkeypatch):
    """F11: pre-fix manifest (no verdict_status) + same hashes -> the
    confident-skip must NOT fire; vision re-runs for the old uncertain
    fallback and the rewritten manifest carries verdict_status."""
    product = png_bytes(make_image((300, 300), (80, 80, 220, 220)))
    shot = png_bytes(make_image((300, 200), (10, 10, 290, 190)))
    product_digest = hashlib.sha256(product).hexdigest()
    shot_digest = hashlib.sha256(shot).hexdigest()
    docs = os.path.join(str(tmp_path), "docs")
    card_dir = os.path.join(docs, "photos", "900400")
    os.makedirs(os.path.join(card_dir, "originals"))
    with open(os.path.join(card_dir, "originals", "img_0_0.png"), "wb") \
            as f:
        f.write(product)
    with open(os.path.join(card_dir, "originals", "img_0_1.png"), "wb") \
            as f:
        f.write(shot)

    def pre_fix_trimmed(data):
        rgb = photos.open_image_bytes(data)
        out, _note = photos.trim_with_margin(rgb)
        return out

    pre_fix_trimmed(product).save(os.path.join(card_dir, "01.jpg"),
                                  "JPEG", quality=88)
    pre_fix_trimmed(shot).save(os.path.join(card_dir, "02.jpg"),
                                "JPEG", quality=88)
    # Old shape: no verdict_status; the 02.jpg row is an old uncertain
    # fallback (included non-photo output), the shot-free rows below
    # mirror the real pre-fix folder layout.
    write_prefix_manifest(card_dir, [
        {"source_page_url": "https://maker.example/p0",
         "source_image_url": "https://maker.example/img0_0.png",
         "original_file": "originals/img_0_0.png",
         "content_hash": product_digest,
         "kind": "product-photo", "tip_corner": "top-left",
         "rotation_deg_ccw": 0, "output_file": "01.jpg",
         "note": "no rotation (tip already top-left)"},
        {"source_page_url": "https://maker.example/p0",
         "source_image_url": "https://maker.example/img0_1.png",
         "original_file": "originals/img_0_1.png",
         "content_hash": shot_digest,
         "kind": "other", "tip_corner": None,
         "rotation_deg_ccw": 0, "output_file": "02.jpg",
         "note": "uncertain verdict, kept trimmed unrotated"},
    ])

    calls = []

    def healthy(paths):
        calls.append(sorted(os.path.basename(p) for p in paths))
        out = {}
        for path in paths:
            with open(path, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            base = os.path.basename(path)
            if digest == shot_digest:
                out[base] = verdict("catalog-screenshot", None, base)
            else:
                out[base] = verdict("product-photo", "top-left", base)
        return out

    url_bytes = {"https://maker.example/img0_0.png": product,
                 "https://maker.example/img0_1.png": shot}
    work_dir = os.path.join(str(tmp_path), "work")
    os.makedirs(work_dir)
    html_path, _urls = write_page(work_dir, 0, list(url_bytes))
    stub_env(monkeypatch, url_bytes)
    manifest = {"request_id": "rid", "work_dir": work_dir,
                "pages": [{"idx": 0, "url": "https://maker.example/p0",
                           "html_file": html_path, "digest_file": None,
                           "image_files": []}],
                "unique_images": []}
    summary = photos.process_compose_photos(
        "900400", manifest, docs, "turning-tools",
        fetch_fn=hx.fetch_url_bytes,
        extract_fn=hx.extract_content_image_urls,
        ext_fn=hx.image_extension, classify_fn=healthy)
    # NOT skipped: the upgrade path ran vision for the old fallback.
    assert summary["status"] == "ok"
    assert len(calls) == 1
    assert len(calls[0]) == 1  # only the old fallback re-sent
    by_hash = manifest_by_hash(card_dir)
    assert set(by_hash) == {product_digest, shot_digest}
    for entry in by_hash.values():
        assert entry["verdict_status"] in ("confident", "uncertain")
    assert by_hash[product_digest]["verdict_status"] == "confident"
    assert by_hash[shot_digest]["kind"] == "catalog-screenshot"
    assert by_hash[shot_digest]["output_file"] is None
    assert "removed" in by_hash[shot_digest]["note"]
    assert "02.jpg" in by_hash[shot_digest]["note"]
