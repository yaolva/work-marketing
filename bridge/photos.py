"""PHOTOS post-compose stage: ready-to-paste product photos.

Runs INSIDE the fresh parent-compose success path of host_executor
(BEFORE the compose work-dir cleanup), using the already-downloaded
images + the already-saved page_N.html files — NO extra page downloads.
Fail-open: any stage error yields a warning summary and NEVER fails
the compose result.

Per fresh compose card:
  1. re-extract image URLs from each saved page HTML (cap
     PIPELINE_PHOTOS_IMAGES_PER_PAGE per page), download the image
     bytes (bounded per-image and total caps), dedupe by sha256 across
     pages, reusing work-dir files when the bytes match;
  2. idempotence: when the content-hash set equals the one stored in
     docs/photos/<card_id>/photos_manifest.json (and all outputs are
     present) the folder is left intact ("skipped") — UNLESS the stored
     manifest predates verdict_status or holds uncertain fallbacks,
     in which case the run upgrades once (re-sends what needs vision,
     rewrites the manifest WITH verdict_status); otherwise only
     new/changed hashes go through vision+processing while stored
     verdicts are reused for unchanged ones;
  3. ONE vision pass through the existing host `opencode run` mechanism
     (same PIPELINE_MODEL, same --file attachment pattern as the
     compose default_runner) classifying each unique image as
     product-photo|catalog-screenshot|other plus the cutting-tip corner;
  4. product photos: trim the near-white background so the object fills
     the frame with ~10% margin on each side (margin = 10% of the
     object's bounding box size per side, clamped to image bounds),
     then rotate tip-to-top-left (rotation ONLY, never mirrored);
     catalog screenshots / "other" are EXCLUDED (they exist for compose
     table reading only); uncertain/failed vision verdicts fall back to
     the trimmed UNROTATED image, marked honestly in the manifest;
  5. originals/ keeps the untouched downloads; photos_manifest.json
     records per-image provenance (source page URL, original file,
     verdicts + verdict_status confident|uncertain, rotation applied
     or the reason it was not).

All limits are named constants overridable by env vars (PIPELINE_PHOTOS_*
namespace) — nothing configurable is hardcoded inline.

Requires Pillow at runtime; when Pillow is missing the stage reports
an "unavailable" summary instead of raising (fail-open preserved).
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    from PIL import Image
    from PIL import ImageChops
except ImportError:  # runtime-degraded: stage reports unavailable
    Image = None
    ImageChops = None


# ---- Configurable values: env var or named constant, never hardcoded ----
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PHOTOS_IMAGES_PER_PAGE = int(
    os.environ.get("PIPELINE_PHOTOS_IMAGES_PER_PAGE", "8"))
PHOTOS_VISION_TIMEOUT_S = float(
    os.environ.get("PIPELINE_PHOTOS_VISION_TIMEOUT", "600"))
PHOTOS_JPEG_QUALITY = int(os.environ.get("PIPELINE_PHOTOS_JPEG_QUALITY",
                                         "88"))
PHOTOS_WHITE_THRESHOLD = int(os.environ.get("PIPELINE_PHOTOS_WHITE_THRESHOLD",
                                            "240"))
PHOTOS_MARGIN_FRACTION = float(
    os.environ.get("PIPELINE_PHOTOS_MARGIN_FRACTION", "0.10"))
PHOTOS_MAX_IMAGE_BYTES = int(os.environ.get("PIPELINE_PHOTOS_MAX_IMAGE_BYTES",
                                            str(8 * 1024 * 1024)))
PHOTOS_MAX_TOTAL_BYTES = int(os.environ.get("PIPELINE_PHOTOS_MAX_TOTAL_BYTES",
                                            str(25 * 1024 * 1024)))
# Vision runner identity: the EXISTING host runner mechanism — same model
# env as the compose default_runner, same agent default.
PHOTOS_AGENT = os.environ.get("PIPELINE_PHOTOS_AGENT",
                              os.environ.get("PIPELINE_AGENT", "filldraft"))
PHOTOS_MODEL = os.environ.get("PIPELINE_MODEL", "")

_BUNDLED_OPENCODE = os.path.expanduser("~/.opencode/bin/opencode")
PHOTOS_OPENCODE_BIN = os.environ.get(
    "OPENCODE_BIN",
    _BUNDLED_OPENCODE if os.path.isfile(_BUNDLED_OPENCODE) else "opencode")

DOCS_DIR = os.environ.get("PIPELINE_DOCS_DIR",
                           os.path.join(REPO_ROOT, "docs"))

# Vision verdict vocabulary (strict: anything else means "uncertain").
PHOTO_KINDS = ("product-photo", "catalog-screenshot", "other")
TIP_CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
# Rotation (degrees counter-clockwise) mapping each tip corner to top-left.
# top-right -> 90 CCW, bottom-right -> 180, bottom-left -> 90 CW (=270 CCW).
ROTATION_CCW_FOR_TIP = {
    "top-left": 0,
    "top-right": 90,
    "bottom-right": 180,
    "bottom-left": 270,
}

PHOTOS_CLASSIFY_INSTRUCTION = (
    "You are classifying product images for an e-commerce photo pipeline. "
    "The images are attached IN ORDER (image 1, image 2, ...). "
    "For EACH attached image, in the SAME ORDER, emit one JSON object with "
    'exactly these keys: {"file": "<exact attached basename if shown, '
    'else image N>", '
    '"kind": "product-photo"|"catalog-screenshot"|"other", '
    '"tip_corner": "top-left"|"top-right"|"bottom-left"|"bottom-right"|'
    '"none"}. "kind" rules: "product-photo" = a standalone product photo '
    "on a plain/light background (e.g. a cutting tool); "
    '"catalog-screenshot" = a catalog table/page excerpt, a dimensioned '
    'drawing, or any screenshot (these are read for tables only); '
    '"other" = anything else. "tip_corner" rules: for kind '
    '"product-photo" showing a cutting tool, the image corner where the '
    'cutting tip (the plate/insert end) sits; "none" when no cutting tip '
    "is visible or the kind is not product-photo. Return ONLY a JSON "
    "array of these objects in attachment order, no prose, no fences."
)


class PhotosVisionError(Exception):
    """The vision pass failed or its output was unusable."""


def photos_dir_for_card(card_id, docs_dir=None):
    """Output dir docs/photos/<safe_card_id>/ (safe-char fallback)."""
    base = docs_dir or DOCS_DIR
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_",
                  str(card_id or "")).strip("_") or "unknown"
    return os.path.join(base, "photos", safe)


def default_photos_runner(image_paths, instruction, timeout=None):
    """Invoke `opencode run` on image files; return (ok, stdout, err).

    Same mechanism as the compose default_runner: repo-root cwd so the
    project agent resolves, --model from PIPELINE_MODEL, one --file per
    image, the instruction as the positional prompt, bounded by
    PIPELINE_PHOTOS_VISION_TIMEOUT.
    """
    cmd = [PHOTOS_OPENCODE_BIN, "run", "--agent", PHOTOS_AGENT]
    if PHOTOS_MODEL:
        cmd += ["--model", PHOTOS_MODEL]
    for path in image_paths:
        cmd += ["--file", path]
    cmd += [instruction]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=(timeout if timeout is not None
                                       else PHOTOS_VISION_TIMEOUT_S),
                              cwd=REPO_ROOT)
    except subprocess.TimeoutExpired as exc:
        return False, "", "vision timeout: %s" % exc
    except OSError as exc:
        return False, "", "cannot start opencode: %s" % exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        return False, proc.stdout or "", "exit %s: %s" % (proc.returncode,
                                                          tail)
    return True, proc.stdout or "", ""


def extract_verdict_array(text):
    """Parse the vision JSON array (first '[' .. last ']')."""
    start = text.find("[")
    end = text.rfind("]")
    if start < 0 or end <= start:
        raise PhotosVisionError("no JSON array in vision output (%d chars)"
                                % len(text))
    try:
        payload = json.loads(text[start:end + 1])
    except ValueError as exc:
        raise PhotosVisionError("unparseable vision output: %s" % exc)
    if not isinstance(payload, list):
        raise PhotosVisionError("vision output is not an array")
    return payload


def normalize_verdict(entry):
    """Normalize one raw vision entry; invalid means uncertain (no guess).

    Returns {"file": basename, "kind": ..., "tip_corner": ...|None,
    "uncertain": bool, "note": ...}. tip_corner is None unless kind is
    product-photo with one of the four corners.
    """
    if not isinstance(entry, dict):
        return {"file": "", "kind": "other", "tip_corner": None,
                "uncertain": True, "note": "non-object verdict entry"}
    name = entry.get("file")
    base = os.path.basename(str(name) if isinstance(name, str) else "")
    kind = entry.get("kind")
    if kind not in PHOTO_KINDS:
        return {"file": base, "kind": "other", "tip_corner": None,
                "uncertain": True,
                "note": "unknown kind %r" % (kind,)}
    corner = entry.get("tip_corner")
    if kind != "product-photo":
        return {"file": base, "kind": kind, "tip_corner": None,
                "uncertain": False, "note": ""}
    if corner in TIP_CORNERS:
        return {"file": base, "kind": kind, "tip_corner": corner,
                "uncertain": False, "note": ""}
    if corner in (None, "none", ""):
        return {"file": base, "kind": kind, "tip_corner": None,
                "uncertain": False, "note": "tip not visible, no rotation"}
    return {"file": base, "kind": kind, "tip_corner": None,
            "uncertain": True,
            "note": "unknown tip_corner %r" % (corner,)}


def classify_images(image_paths, runner=None):
    """Vision-classify unique images; return {basename: verdict}.

    Aligned to the input order: exact basename matches win first; any
    remaining files take the leftover verdicts positionally (the model
    is instructed to answer in attachment order, but the harness does
    not always show it the basenames) — but ONLY when the counts are
    equal, otherwise the leftovers stay uncertain. Images with no
    verdict entry stay absent from the map (uncertain).
    Raises PhotosVisionError when the runner fails or its output is
    unusable (the caller falls back to trimmed-unrotated, never guesses).
    """
    invoke = runner or default_photos_runner
    ordered = [path for path in image_paths
               if isinstance(path, str) and path]
    ok, stdout, err = invoke(ordered, PHOTOS_CLASSIFY_INSTRUCTION)
    if not ok:
        raise PhotosVisionError(err or "vision runner failed")
    normalized = [normalize_verdict(entry)
                  for entry in extract_verdict_array(stdout)]
    wanted = {os.path.basename(path) for path in ordered}
    verdicts = {}
    for verdict in normalized:
        if verdict["file"] in wanted and verdict["file"] not in verdicts:
            verdicts[verdict["file"]] = verdict
    if not verdicts and len(normalized) == len(ordered):
        # The harness does not always show the model the basenames (it
        # then describes images positionally): with equal counts and
        # zero basename hits, attribute index-to-index, noted honestly.
        for path, verdict in zip(ordered, normalized):
            taken = dict(verdict)
            taken["file"] = os.path.basename(path)
            note = taken.get("note") or ""
            taken["note"] = (note + "; " if note else "") + \
                "matched by attachment order"
            verdicts[taken["file"]] = taken
    return verdicts


def foreground_bbox(img, white_threshold=None):
    """Bounding box of non-background pixels, or None when all-white.

    Background = every channel >= white_threshold (near-white supplier
    photos), i.e. per-pixel min(R, G, B) >= threshold — a min-RGB test,
    NOT luminance. Pale tints such as (255, 255, 220) have min-RGB 220
    (foreground) even though their luminance (~251) would read as
    background, so luminance-thresholding would eat light-coloured
    tool edges. Returns the box in the image's own coordinates
    (Pillow getbbox semantics, possibly None).
    """
    if img is None:
        return None
    threshold = (white_threshold if white_threshold is not None
                 else PHOTOS_WHITE_THRESHOLD)
    red, green, blue = img.convert("RGB").split()
    min_channel = ImageChops.darker(ImageChops.darker(red, green), blue)
    mask = min_channel.point(lambda v: 0 if v >= threshold else 255)
    return mask.getbbox()


def trim_with_margin(img, margin_fraction=None, white_threshold=None):
    """Crop to foreground + per-side margin (fraction of bbox size).

    Margin per side = margin_fraction * bbox width/height, clamped to the
    image bounds. Returns (image, note): an all-background image (or a
    degenerate crop) yields the ORIGINAL with an explanatory note.
    """
    fraction = (margin_fraction if margin_fraction is not None
                else PHOTOS_MARGIN_FRACTION)
    box = foreground_bbox(img, white_threshold)
    if box is None:
        return img.copy(), "all background, no trim"
    width, height = img.size
    x0, y0, x1, y1 = box
    margin_x = fraction * (x1 - x0)
    margin_y = fraction * (y1 - y0)
    crop = (max(0, int(round(x0 - margin_x))),
            max(0, int(round(y0 - margin_y))),
            min(width, int(round(x1 + margin_x))),
            min(height, int(round(y1 + margin_y))))
    if crop[2] <= crop[0] or crop[3] <= crop[1]:
        return img.copy(), "degenerate crop, kept original"
    if crop == (0, 0, width, height):
        return img.copy(), "foreground fills frame, no trim"
    return img.crop(crop), ""


def _transpose(img, degrees_ccw):
    """Rotate by a multiple of 90 (compat across Pillow versions)."""
    transpose = getattr(Image, "Transpose", Image)
    if degrees_ccw == 90:
        return img.transpose(transpose.ROTATE_90)
    if degrees_ccw == 180:
        return img.transpose(transpose.ROTATE_180)
    if degrees_ccw == 270:
        return img.transpose(transpose.ROTATE_270)
    return img


def rotate_tip_to_top_left(img, tip_corner):
    """Rotate so the cutting-plate tip sits top-left; return (img, deg).

    Rotation only (never mirrored): top-left -> 0, top-right -> 90 CCW,
    bottom-right -> 180, bottom-left -> 90 CW. Unknown/None corner ->
    (original, 0).
    """
    degrees = ROTATION_CCW_FOR_TIP.get(tip_corner, 0)
    if not degrees:
        return img, 0
    return _transpose(img, degrees), degrees


def load_previous_manifest(card_dir):
    """Previous photos manifest entries by content hash + completeness.

    Returns (entries, complete): entries maps sha256 -> stored entry for
    every parseable row; complete is True only when every stored included
    entry still has its output file AND every stored original file is on
    disk. Callers skip only on complete + equal hash sets, but reuse
    individual stored verdicts whenever present (the write phase falls
    back to re-encoding when an old output file is gone).
    Source-vanished removal notices (source_vanished rows, F10) are kept
    in the map for dedupe but ignored by the completeness check — they
    describe images that are gone, so they have no files to verify.
    """
    path = os.path.join(card_dir, "photos_manifest.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}, False
    images = data.get("images") if isinstance(data, dict) else None
    if not isinstance(images, list):
        return {}, False
    entries = {}
    for entry in images:
        if not isinstance(entry, dict) or not entry.get("content_hash"):
            return {}, False
        entries[entry["content_hash"]] = entry
    complete = True
    for entry in entries.values():
        if entry.get("source_vanished"):
            continue
        output = entry.get("output_file")
        if output and not os.path.isfile(os.path.join(card_dir, output)):
            complete = False
            continue
        original = entry.get("original_file")
        if not original or not os.path.isfile(
                os.path.join(card_dir, original)):
            complete = False
    return entries, complete


def _previous_needs_upgrade(previous):
    """True when the stored manifest must NOT satisfy the confident-skip.

    A manifest predates verdict_status (F11 upgrade path) when any live
    row lacks verdict_status, or when any live row is a previously
    uncertain fallback: the confident-skip must not fire — the run
    re-fetches the pages via the stored URLs, re-sends what needs
    vision (so a recovered vision pass can supersede old fallbacks),
    and rewrites the manifest WITH verdict_status. Removal notices
    (source_vanished rows) are ignored.
    """
    for old in previous.values():
        if not isinstance(old, dict) or old.get("source_vanished"):
            continue
        if old.get("verdict_status") not in ("confident", "uncertain"):
            return True
        if old.get("verdict_status") == "uncertain":
            return True
    return False


def _stored_verdict(old):
    """Reusable stored verdict from a previous manifest entry, or None.

    The stored verdict is consulted regardless of whether the old entry
    produced an output file (confident exclusions have none) — this is
    what keeps screenshots excluded and fallbacks honest across partial
    reprocesses. Entries without a verdict kind (decode-error rows, kind
    None) yield None. Manifests written before verdict_status existed
    are inferred: an old included non-photo output was necessarily an
    uncertain fallback; anything else with a known kind counts as
    confident.
    """
    if not isinstance(old, dict):
        return None
    if old.get("kind") not in PHOTO_KINDS:
        return None
    status = old.get("verdict_status")
    if status not in ("confident", "uncertain"):
        note = str(old.get("note") or "")
        uncertain_markers = ("uncertain", "no vision verdict",
                             "vision failed", "unknown kind",
                             "unknown tip_corner", "non-object")
        if old.get("output_file") and (
                old.get("kind") != "product-photo"
                or any(marker in note for marker in uncertain_markers)):
            status = "uncertain"
        else:
            status = "confident"
    return {"file": "", "kind": old.get("kind"),
            "tip_corner": old.get("tip_corner"),
            "uncertain": status != "confident",
            "note": str(old.get("note") or "")}


def open_image_bytes(data):
    """Decode downloaded bytes to RGB; raises ValueError when undecodable."""
    if Image is None:
        raise ValueError("Pillow not installed")
    if not data:
        raise ValueError("empty image body")
    import io
    try:
        with Image.open(io.BytesIO(data)) as handle:
            return handle.convert("RGB")
    except Exception as exc:
        raise ValueError("undecodable image: %s" % exc)


def process_compose_photos(card_id, manifest, docs_dir=None, category=None,
                           fetch_fn=None, extract_fn=None, ext_fn=None,
                           classify_fn=None):
    """Run the PHOTOS stage for one fresh compose card. Never raises.

    manifest: the compose fetch manifest ({pages: [{url, html_file, ...}],
    work_dir: ...}) with the already-saved page HTMLs + work dir.
    fetch_fn(url, max_bytes) -> (data|None, ctype, err);
    extract_fn(html, base_url) -> [absolute image urls];
    ext_fn(ctype, url) -> file extension; classify_fn(paths) ->
    {basename: verdict} (defaults to the real vision pass).
    Returns a summary dict; "error" status still carries the compose-safe
    note (the caller only logs it).
    """
    card_dir = photos_dir_for_card(card_id, docs_dir)
    summary = {"status": "error", "card_id": card_id,
               "card_dir": card_dir, "outputs": [],
               "manifest_path": None, "note": ""}
    if Image is None:
        summary["note"] = "Pillow not installed, photos unavailable"
        return summary
    if fetch_fn is None or extract_fn is None or ext_fn is None:
        summary["note"] = "no fetch/extract helpers wired, photos skipped"
        return summary
    pages = []
    work_dir = None
    if isinstance(manifest, dict):
        work_dir = manifest.get("work_dir")
        for page in manifest.get("pages", []) or []:
            if isinstance(page, dict) and page.get("html_file"):
                pages.append(page)
    if not pages or not work_dir or not os.path.isdir(work_dir):
        summary["status"] = "no-images"
        summary["note"] = "no saved page HTMLs in compose work dir"
        return summary
    # Reuse already-downloaded work-dir bytes by content hash (the compose
    # stage saved the first images per page; photos wants more per page).
    known = {}
    try:
        for name in sorted(os.listdir(work_dir)):
            path = os.path.join(work_dir, name)
            if not os.path.isfile(path) or name == "manifest.json":
                continue
            try:
                with open(path, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                continue
            known.setdefault(digest, path)
    except OSError as exc:
        summary["status"] = "no-images"
        summary["note"] = "work dir unreadable: %s" % exc
        return summary
    # Re-extract per page (NO page re-downloads), bounded per page.
    ordered = []  # (page_idx, page_url, image_url) first-seen order
    seen_urls = set()
    for page in sorted(pages, key=lambda p: p.get("idx", 0)):
        try:
            with open(page["html_file"], "r", encoding="utf-8",
                      errors="replace") as f:
                page_html = f.read()
        except OSError:
            continue
        try:
            urls = extract_fn(page_html, page.get("url", ""))
        except Exception:
            continue
        for url in (urls or [])[:PHOTOS_IMAGES_PER_PAGE]:
            if url not in seen_urls:
                seen_urls.add(url)
                ordered.append((page.get("idx", 0), page.get("url", ""),
                                url))
    # Download only the bytes (bounded), dedupe by sha256.
    unique = []  # {hash, file, page_idx, page_url, source_url}
    total_bytes = 0
    failures = []
    for page_idx, page_url, url in ordered:
        try:
            data, ctype, error = fetch_fn(url, PHOTOS_MAX_IMAGE_BYTES)
        except Exception as exc:  # fail-open per image
            failures.append({"url": url, "error": "%s: %s"
                             % (type(exc).__name__, exc)})
            continue
        if error or not data:
            failures.append({"url": url,
                             "error": error or "empty body"})
            continue
        digest = hashlib.sha256(data).hexdigest()
        if digest in known:
            unique.append({"content_hash": digest, "file": known[digest],
                           "page_idx": page_idx, "page_url": page_url,
                           "source_url": url, "downloaded": False})
            continue
        if total_bytes + len(data) > PHOTOS_MAX_TOTAL_BYTES:
            failures.append({"url": url, "error": "total size cap reached"})
            continue
        # New bytes: persist under a photos-specific name (img_* belongs
        # to the compose stage) so a re-run never collides.
        existing = sorted(name for name in os.listdir(work_dir)
                          if name.startswith("ph_"))
        target = os.path.join(work_dir, "ph_%d_%d%s"
                              % (page_idx, len(existing), ext_fn(ctype, url)))
        try:
            with open(target, "wb") as f:
                f.write(data)
        except OSError as exc:
            failures.append({"url": url, "error": "save failed: %s" % exc})
            continue
        total_bytes += len(data)
        known[digest] = target
        unique.append({"content_hash": digest, "file": target,
                       "page_idx": page_idx, "page_url": page_url,
                       "source_url": url, "downloaded": True})
    # Collapse to one entry per content hash (first page referencing it).
    deduped = []
    seen_hashes = set()
    for item in unique:
        if item["content_hash"] not in seen_hashes:
            seen_hashes.add(item["content_hash"])
            deduped.append(item)
    if not deduped:
        summary["status"] = "no-images"
        summary["note"] = ("no usable images (%d download failures)"
                           % len(failures)) if failures else "no images found"
        if failures:
            summary["download_failures"] = failures
        return summary
    # Idempotence: unchanged hash set + previous outputs present -> skip,
    # folder left intact. Otherwise only new/changed hashes are processed
    # (stored verdicts reused for the rest). The skip ALSO requires no
    # upgrade: a manifest predating verdict_status (or holding uncertain
    # fallbacks) re-runs once so vision can supersede old fallbacks and
    # the manifest is rewritten WITH verdict_status (F11).
    previous, complete = load_previous_manifest(card_dir)
    current_hashes = {item["content_hash"] for item in deduped}
    live_previous = {h for h, e in previous.items()
                     if not (isinstance(e, dict)
                             and e.get("source_vanished"))}
    if (complete and live_previous == current_hashes
            and not _previous_needs_upgrade(previous)):
        summary["status"] = "skipped"
        summary["note"] = ("unchanged %d image(s), folder left intact"
                           % len(current_hashes))
        summary["manifest_path"] = os.path.join(card_dir,
                                                "photos_manifest.json")
        return summary
    # Decode (per-image fail-open) + trim everything decodable.
    trimmed = []  # parallel to deduped: {img, note} or {error}
    for item in deduped:
        try:
            with open(item["file"], "rb") as f:
                raw = f.read()
        except OSError as exc:
            trimmed.append({"error": "unreadable file: %s" % exc})
            continue
        try:
            rgb = open_image_bytes(raw)
        except ValueError as exc:
            trimmed.append({"error": str(exc)})
            continue
        try:
            out, note = trim_with_margin(rgb)
        except Exception as exc:
            trimmed.append({"error": "trim failed: %s: %s"
                            % (type(exc).__name__, exc)})
            continue
        trimmed.append({"img": out, "note": note})
    # Vision for new/changed decodable images AND previously-uncertain
    # ones (an uncertain fallback is re-sent so a recovered vision pass
    # can supersede it); stored confident verdicts are reused, not re-run.
    classify = classify_fn or classify_images
    need_vision = []
    for item, slot in zip(deduped, trimmed):
        if "img" in slot:
            stored = _stored_verdict(previous.get(item["content_hash"]))
            if stored is None or stored.get("uncertain"):
                need_vision.append(item["file"])
    fresh_verdicts = {}
    vision_note = ""
    if need_vision:
        try:
            fresh_verdicts = classify(sorted(set(need_vision))) or {}
        except Exception as exc:
            vision_note = "vision failed: %s: %s" % (type(exc).__name__,
                                                     exc)
            fresh_verdicts = {}
    # Assemble entries in deterministic (page, url) order.
    entries = []
    for item, slot in zip(deduped, trimmed):
        entry = {"source_page_url": item["page_url"],
                 "source_image_url": item["source_url"],
                 "original_file": "originals/"
                 + os.path.basename(item["file"]),
                 "content_hash": item["content_hash"],
                 "kind": None, "tip_corner": None,
                 "verdict_status": None,
                 "rotation_deg_ccw": 0, "output_file": None, "note": ""}
        if "error" in slot:
            entry["note"] = slot["error"]
            entries.append(entry)
            continue
        old = previous.get(item["content_hash"])
        stored = _stored_verdict(old)
        base = os.path.basename(item["file"])
        fresh = fresh_verdicts.get(base)
        reused = False
        keep_bytes_from = None
        removed_fallback = None
        if stored is not None and stored.get("uncertain"):
            if fresh is not None and not fresh.get("uncertain"):
                # Vision recovered: the confident verdict supersedes the
                # previous uncertain fallback (promotion or removal below).
                verdict = fresh
                if old.get("output_file"):
                    removed_fallback = old["output_file"]
            else:
                # Vision still down/failed (or still uncertain): keep the
                # previous fallback output, staying honest about it — the
                # delivered file must NOT silently vanish.
                verdict = dict(stored)
                if fresh is not None and fresh.get("note"):
                    verdict["note"] = ((verdict.get("note") or "")
                                       + "; this run: " + fresh["note"])
                reused = True
                keep_bytes_from = old.get("output_file")
        elif stored is not None:
            # Confident verdict reused regardless of output_file presence
            # (excluded screenshots/other have none) — never re-sent to
            # vision, never re-numbered into the photos folder.
            verdict = stored
            reused = True
        else:
            verdict = (fresh
                       or {"file": base, "kind": "other",
                           "tip_corner": None, "uncertain": True,
                           "note": ("no vision verdict for image"
                                    + (" (%s)" % vision_note
                                       if vision_note else ""))})
            reused = False
        entry["kind"] = verdict.get("kind")
        entry["tip_corner"] = verdict.get("tip_corner")
        if verdict.get("uncertain"):
            entry["verdict_status"] = "uncertain"
            if reused:
                entry["note"] = (
                    "kept previous uncertain fallback"
                    + (" (%s)" % keep_bytes_from if keep_bytes_from else "")
                    + ": " + (verdict.get("note") or "uncertain verdict")
                    + " [trimmed, unrotated, not re-guessed]")
            else:
                entry["note"] = (verdict.get("note") or "uncertain verdict")
            entry["_img"] = slot["img"]  # trimmed, UNROTATED fallback
            entry["_reused_bytes_from"] = keep_bytes_from
        elif entry["kind"] != "product-photo":
            entry["verdict_status"] = "confident"
            if removed_fallback:
                entry["note"] = (
                    "removed previous %s: now confidently classified %r "
                    "(table-reading only); previous run was uncertain "
                    "fallback" % (removed_fallback, entry["kind"]))
            else:
                entry["note"] = ("excluded: kind %r "
                                 "(table-reading only)" % (entry["kind"],))
            if reused:
                entry["note"] = "reused previous verdict; " + entry["note"]
        else:
            entry["verdict_status"] = "confident"
            corner = verdict.get("tip_corner")
            if corner in TIP_CORNERS and corner != "top-left":
                degrees = ROTATION_CCW_FOR_TIP[corner]
                try:
                    entry["_img"] = _transpose(slot["img"], degrees)
                except Exception as exc:
                    entry["_img"] = slot["img"]
                    entry["note"] = ("rotate failed (%s), kept trimmed"
                                     % exc)
                    degrees = 0
                else:
                    entry["rotation_deg_ccw"] = degrees
                    if slot.get("note"):
                        entry["note"] = slot["note"]
            else:
                entry["_img"] = slot["img"]
                entry["rotation_deg_ccw"] = 0
                trim_note = slot.get("note") or ""
                if corner == "top-left":
                    entry["note"] = ("no rotation (tip already top-left)"
                                      + ("; " + trim_note if trim_note
                                         else ""))
                else:
                    entry["note"] = ("no rotation (%s)"
                                     % (verdict.get("note")
                                        or "tip not visible")
                                     + ("; " + trim_note if trim_note
                                        else ""))
            if reused and old.get("rotation_deg_ccw") is not None:
                # Stored rotation wins for reused hashes (same bytes ->
                # same decision); recompute the pixels deterministically.
                try:
                    entry["_img"] = _transpose(
                        slot["img"], old["rotation_deg_ccw"])
                    entry["rotation_deg_ccw"] = old["rotation_deg_ccw"]
                    entry["note"] = ("reused previous verdict "
                                     "(rotation %s deg)"
                                     % old["rotation_deg_ccw"])
                except Exception as exc:
                    entry["note"] = ("reused verdict, re-rotate failed "
                                     "(%s)" % exc)
        if (reused and entry.get("verdict_status") == "confident"
                and old.get("output_file")):
            entry["_reused_bytes_from"] = old["output_file"]
            if not entry["note"].startswith("reused"):
                entry["note"] = ("reused previous verdict; "
                                 + entry["note"]).strip("; ")
        entries.append(entry)
    # F10 provenance: a previously-delivered output whose source image
    # is no longer present on the pages must NOT vanish silently when
    # the stale-file sweep below deletes its numbered file — record an
    # explicit removal entry (content hash + old filename + reason).
    # Already-recorded notices (source_vanished) are never re-added.
    for old_hash, old in previous.items():
        if not isinstance(old, dict) or old.get("source_vanished"):
            continue
        if old_hash not in current_hashes and old.get("output_file"):
            stored_old = _stored_verdict(old)
            if stored_old is None or stored_old.get("uncertain"):
                old_status = "uncertain"
            else:
                old_status = "confident"
            entries.append({
                "source_page_url": old.get("source_page_url") or "",
                "source_image_url": old.get("source_image_url") or "",
                "original_file": None,
                "content_hash": old_hash,
                "kind": old.get("kind"),
                "tip_corner": old.get("tip_corner"),
                "verdict_status": old_status,
                "rotation_deg_ccw": 0,
                "output_file": None,
                "source_vanished": True,
                "note": ("removed: source image no longer present on "
                         "the pages (previous output %s; was kind %r)"
                         % (old.get("output_file"), old.get("kind"))),
            })
    # Write outputs: fresh 01.jpg... numbering, originals copies, manifest.
    try:
        os.makedirs(os.path.join(card_dir, "originals"), exist_ok=True)
    except OSError as exc:
        summary["note"] = "photos dir unwritable: %s" % exc
        return summary
    for item in deduped:
        dest = os.path.join(card_dir,
                            "originals/" + os.path.basename(item["file"]))
        if os.path.isfile(dest):
            try:
                with open(dest, "rb") as f:
                    same = (hashlib.sha256(f.read()).hexdigest()
                            == item["content_hash"])
            except OSError:
                same = False
            if same:
                continue
        try:
            shutil.copyfile(item["file"], dest)
        except OSError as exc:
            summary["status"] = "error"
            summary["note"] = "originals copy failed: %s" % exc
            return summary
    # Numbered outputs for included images, in order: confident
    # product photos plus uncertain fallbacks (trimmed, unrotated —
    # never guessed, never silently dropped). Confidently excluded
    # kinds (screenshots/other) carry no _img and stay out.
    counter = 0
    for entry in entries:
        if "_img" in entry:
            counter += 1
            entry["output_file"] = "%02d.jpg" % counter
    # Clear stale numbered files, then write new ones.
    try:
        for name in os.listdir(card_dir):
            if (re.match(r"^[0-9]+\.jpg$", name)
                    and name not in {e.get("output_file") for e in entries
                                     if e.get("output_file")}):
                try:
                    os.unlink(os.path.join(card_dir, name))
                except OSError:
                    pass
    except OSError:
        pass
    for entry in entries:
        if not entry.get("output_file"):
            entry.pop("_img", None)
            entry.pop("_reused_bytes_from", None)
            continue
        dest = os.path.join(card_dir, entry["output_file"])
        reused_from = entry.pop("_reused_bytes_from", None)
        if reused_from:
            src = os.path.join(card_dir, os.path.basename(reused_from))
            if os.path.isfile(src):
                try:
                    shutil.copyfile(src, dest)
                    entry["note"] += " [bytes reused]"
                    entry.pop("_img", None)
                    continue
                except OSError:
                    pass  # fall through to re-encode below
        img = entry.pop("_img", None)
        if img is None:
            entry["output_file"] = None
            entry["note"] += " (output missing, marked not-saved)"
            continue
        try:
            img.save(dest, "JPEG", quality=PHOTOS_JPEG_QUALITY)
        except OSError as exc:
            entry["output_file"] = None
            entry["note"] += " (save failed: %s)" % exc
    # Prune originals no longer referenced.
    wanted = {e["original_file"] for e in entries if e.get("original_file")}
    try:
        originals_dir = os.path.join(card_dir, "originals")
        for name in os.listdir(originals_dir):
            rel = "originals/" + name
            if rel not in wanted:
                try:
                    os.unlink(os.path.join(originals_dir, name))
                except OSError:
                    pass
    except OSError:
        pass
    manifest_doc = {
        "card_id": card_id,
        "category": category,
        "produced_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(),
        "config": {
            "images_per_page": PHOTOS_IMAGES_PER_PAGE,
            "jpeg_quality": PHOTOS_JPEG_QUALITY,
            "white_threshold": PHOTOS_WHITE_THRESHOLD,
            "margin_fraction": PHOTOS_MARGIN_FRACTION,
        },
        "images": entries,
    }
    if failures:
        manifest_doc["download_failures"] = failures
    if vision_note:
        manifest_doc["vision_note"] = vision_note
    manifest_path = os.path.join(card_dir, "photos_manifest.json")
    try:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest_doc, f, ensure_ascii=False, indent=2)
    except OSError as exc:
        summary["status"] = "error"
        summary["note"] = "manifest unwritable: %s" % exc
        return summary
    summary["status"] = "ok"
    # F9 honesty: numbered outputs mix confident product photos and
    # uncertain fallbacks — the log line must NOT label every output a
    # product photo. The manifest stays the detailed source of truth.
    confident_photos = sum(
        1 for e in entries
        if e.get("output_file") and e.get("kind") == "product-photo"
        and e.get("verdict_status") == "confident")
    uncertain_fallbacks = sum(
        1 for e in entries
        if e.get("output_file")
        and e.get("verdict_status") == "uncertain")
    skipped = len(entries) - confident_photos - uncertain_fallbacks
    summary["note"] = ("%d product photo(s), %d kept as uncertain "
                       "fallback, %d excluded/skipped "
                       "of %d unique image(s)"
                       % (confident_photos, uncertain_fallbacks,
                          skipped, len(entries)))
    summary["outputs"] = [e["output_file"] for e in entries
                          if e.get("output_file")]
    summary["manifest_path"] = manifest_path
    return summary
