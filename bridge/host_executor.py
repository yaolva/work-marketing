"""Stage 4 host-side pipeline executor (host-native, stdlib only).

File-drop relay half of the bridge->opencode hop (MAP.md Decision #7):
the containerized bridge drops card_snapshot envelopes into
knowledge/pipeline/requests/ (bind-mounted, writable); this script runs
on the HOST (the container must never shell out to host binaries),
processes pending requests in BATCHES via `opencode run`, validates every
fill_plan with bridge.validator, and writes one result + one status file
per request for the container to serve back to the userscript.

Layout under <repo>/knowledge/pipeline/:
    requests/<request_id>.json   envelope {request_id, received_at, payload}
    results/<request_id>.json    validated fill_plan + audit trail
    status/<request_id>.json     {state: done|error, attempts, ...}

Idempotency: a request whose status file says done (or that already has
a result file) is never re-processed — EXCEPT a re-send: a re-sent
snapshot reuses the same request_id (server.compute_request_id), so the
bridge overwrites the request file and its mtime ends up NEWER than the
status file's updated_at. Such a file counts as PENDING again (the
normal path runs; compose cards then go through the fingerprint cache
check). A file mtime at or before updated_at is a true duplicate and
stays skipped. After processing, the fresh status updated_at is newer
than the file mtime, so the request is done again (no loop risk).
Failures: a failed `opencode run` (nonzero exit / timeout / unparseable
output) is retried ONCE in-run; after that the request is marked error
and left for the next run (error does NOT block later reprocessing).
Locked fields never reach a result file (validator strips them).

This module does NO network fetching itself: the only network use is
inside the `opencode run` child process (its agents).

Usage:
    python3 bridge/host_executor.py [--once] [--watch 15]
"""

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

try:
    from validator import (_compose_missing_sections as _compose_missing,
                            compose_card_name, validate_fill_plan)
except ImportError:  # allow `python3 bridge/host_executor.py` from repo root
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from validator import (_compose_missing_sections as _compose_missing,
                            compose_card_name, validate_fill_plan)

try:
    from brand_dict import (BRAND_DICT_FILENAME, attach_brand_ids,
                            load_brand_dict)
except ImportError:  # same fallback as above
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from brand_dict import (BRAND_DICT_FILENAME, attach_brand_ids,
                            load_brand_dict)

try:
    from series_fill import (detect_key_column, extract_child_ids,
                             is_code_like, normalize_code,
                             parse_html_tables, pick_largest_table)
except ImportError:  # same fallback as above
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from series_fill import (detect_key_column, extract_child_ids,
                             is_code_like, normalize_code,
                             parse_html_tables, pick_largest_table)

try:
    from photos import process_compose_photos as _photos_process
except ImportError:  # same fallback as above
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from photos import process_compose_photos as _photos_process
    except ImportError:  # stale checkout without photos.py: stage disabled
        _photos_process = None

# ---- Configurable values: env var or named constant, never hardcoded ----
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PIPELINE_DIR = os.environ.get("PIPELINE_DIR",
                              os.path.join(REPO_ROOT, "knowledge", "pipeline"))
REQUEST_DIR = os.environ.get("PIPELINE_REQUEST_DIR",
                             os.path.join(PIPELINE_DIR, "requests"))
RESULT_DIR = os.environ.get("PIPELINE_RESULT_DIR",
                            os.path.join(PIPELINE_DIR, "results"))
STATUS_DIR = os.environ.get("PIPELINE_STATUS_DIR",
                            os.path.join(PIPELINE_DIR, "status"))
# Brand name -> element id dictionary (harvested from owner-entered brand
# values, see bridge/brand_dict.py). Committable knowledge file; absent
# until the first harvest — a missing file simply means "no ids known".
BRAND_DICT_PATH = os.environ.get(
    "PIPELINE_BRAND_DICT",
    os.path.join(REPO_ROOT, "knowledge", "corrections",
                 BRAND_DICT_FILENAME))
PROFILE_PATH = os.environ.get(
    "PIPELINE_PROFILE",
    os.path.join(REPO_ROOT, "knowledge", "categories", "drills.json"))
CATEGORY = os.environ.get("PIPELINE_CATEGORY", "drills")
# Compose prompt fingerprint: sha256 of the filldraft agent prompt file.
# The compose re-send cache (revalidate_compose_from_cache) serves the
# stored agent output ONLY when the stored fingerprint equals the
# current one — a prompt change invalidates every stored compose result
# (the owner re-sends and gets a fresh compose under the new rules).
# Path mirrors the other host-side repo-root resolutions above.
COMPOSE_PROMPT_PATH = os.environ.get(
    "PIPELINE_COMPOSE_PROMPT",
    os.path.join(REPO_ROOT, ".opencode", "agents", "filldraft.md"))
# Stage 6 multi-category roll-out: per-snapshot category resolution.
# REGISTRY_PATH maps slugs to breadcrumb keywords + section ids;
# CATEGORIES_DIR holds one committed profile per slug (registry.json
# itself is skipped when loading). PIPELINE_PROFILE/PIPELINE_CATEGORY
# stay as the fallback for snapshots without a usable category_hint.
REGISTRY_PATH = os.environ.get(
    "PIPELINE_REGISTRY",
    os.path.join(REPO_ROOT, "knowledge", "categories", "registry.json"))
CATEGORIES_DIR = os.environ.get(
    "PIPELINE_CATEGORIES_DIR",
    os.path.join(REPO_ROOT, "knowledge", "categories"))

BATCH_SIZE = int(os.environ.get("PIPELINE_BATCH_SIZE", "3"))
OPENCODE_TIMEOUT_S = float(os.environ.get("PIPELINE_OPENCODE_TIMEOUT", "600"))
# Compose cards get a larger agent timeout: the attached page HTMLs and
# catalog screenshots make these invocations much heavier than normal
# single-card drafts (env-overridable, never hardcoded inline).
OPENCODE_COMPOSE_TIMEOUT_S = float(
    os.environ.get("PIPELINE_AGENT_TIMEOUT_COMPOSE", "1200"))
# Host-side compose fetch+download stage (compose cards: parent and
# plain): owner pages are fetched here (host, stdlib urllib) and
# attached to the agent invocation as files, so the agent reads them
# directly.
# owner pages are fetched here (host, stdlib urllib) and attached to
# the agent invocation as files, so the agent reads them directly.
COMPOSE_FETCH_UA = os.environ.get(
    "PIPELINE_COMPOSE_UA",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
COMPOSE_FETCH_TIMEOUT_S = float(
    os.environ.get("PIPELINE_COMPOSE_FETCH_TIMEOUT", "30"))
COMPOSE_WORK_PARENT = os.environ.get("PIPELINE_COMPOSE_WORK_DIR",
                                     tempfile.gettempdir())
# CMS content-image markers: img/data-src/src URLs containing one of
# these substrings are the proven catalog-screenshot pattern (e.g.
# /upload/medialibrary/*.png on manufacturer pages).
CONTENT_IMAGE_MARKERS = ["/upload/medialibrary/"]
COMPOSE_MAX_IMAGES_PER_PAGE = int(
    os.environ.get("PIPELINE_COMPOSE_IMAGES_PER_PAGE", "3"))
COMPOSE_MAX_IMAGE_BYTES = int(
    os.environ.get("PIPELINE_COMPOSE_MAX_IMAGE_BYTES",
                   str(8 * 1024 * 1024)))
COMPOSE_MAX_PAGE_BYTES = int(
    os.environ.get("PIPELINE_COMPOSE_MAX_PAGE_BYTES",
                   str(5 * 1024 * 1024)))
COMPOSE_MAX_TOTAL_BYTES = int(
    os.environ.get("PIPELINE_COMPOSE_MAX_TOTAL_BYTES",
                   str(25 * 1024 * 1024)))
# Slim per-page digest cap (chars): the attached page_<n>.txt text.
# Input-budget note: 6 x 20KB digests + batch ~= 140KB chars — far below
# the 983616-char model input limit that six full ~643KB page HTMLs blew;
# catalog images ride as vision tokens separately, not prompt chars.
COMPOSE_DIGEST_CHARS = int(os.environ.get("PIPELINE_COMPOSE_DIGEST_CHARS",
                                          "20000"))
FILLDRAFT_AGENT = os.environ.get("PIPELINE_AGENT", "filldraft")
MODEL = os.environ.get("PIPELINE_MODEL", "")
MAX_ATTEMPTS = 2  # first try + exactly one retry
# Compose sanity gate (degenerate-model-run guard): a compose agent
# output (parent or plain) is INCOMPLETE when any of these holds — fewer
# than this many raw items (healthy compose yields 6-7 incl the
# MOD_TEXT sentinel on parent cards, 6 on plain cards), or the
# DETAIL_TEXT value shorter than this many chars (healthy ~8000), or any
# mandatory <h2> block missing (rule-14 detection, reused — never
# reimplemented here). Env-overridable, never hardcoded inline.
COMPOSE_SANITY_MIN_ITEMS = int(os.environ.get(
    "PIPELINE_COMPOSE_SANITY_MIN_ITEMS", "4"))
COMPOSE_SANITY_MIN_DETAIL_CHARS = int(os.environ.get(
    "PIPELINE_COMPOSE_SANITY_MIN_DETAIL_CHARS", "1500"))
# Compose sanity gate (parent cards): the series/characteristics table in
# the composed DETAIL_TEXT must hold at least this many data rows (<tr>
# minus the header row). A parent with linked modifications is expected
# to yield >= 3 rows; fewer means the agent dropped family variants.
COMPOSE_SANITY_MIN_TABLE_ROWS = int(os.environ.get(
    "PIPELINE_COMPOSE_SANITY_MIN_TABLE_ROWS", "3"))
WATCH_INTERVAL_S = float(os.environ.get("PIPELINE_WATCH_INTERVAL", "15"))
# Labels longer than this are extractor chrome (e.g. ~24 KB of admin-menu
# JS leaking into one real-card label), not identifiers: truncate what the
# batch carries (matching always runs on the full label first).
MAX_BATCH_LABEL_CHARS = int(os.environ.get("PIPELINE_MAX_LABEL_CHARS",
                                           "300"))
# Owner-provided reference URL(s) per card (userscript snapshot key
# `owner_source_urls`): trusted manufacturer page(s) drafted against
# first. Caps are configurable, never hardcoded inline.
MAX_OWNER_URLS = int(os.environ.get("PIPELINE_MAX_OWNER_URLS", "12"))
MAX_OWNER_URL_LEN = int(os.environ.get("PIPELINE_MAX_OWNER_URL_LEN", "500"))
# Plain-compose owner-URL cap (owner's explicit choice: she won't have
# more sources for neutral products): a plain-compose card carries at
# most 5 owner links; parent-compose cards keep 12.
MAX_PLAIN_URLS = int(os.environ.get("PIPELINE_MAX_PLAIN_URLS", "5"))
# Parent composer: a card flagged by the owner toggle (snapshot key
# `owner_compose_parent`, userscript v1.3.34) is drafted as a PARENT whose
# owner_source_urls are its future modifications — the agent composes the
# 6 text blocks plus one size-table row per link. Such cards never run
# through the series/mod-master path (they are parents, not mods).
# Plain composer (owner decision 2026-11-17): a card flagged by the
# second owner toggle (snapshot key `owner_compose_plain`, userscript
# v1.3.38, a neutral product with no series/modifications) rides the
# SAME compose machinery (fetch + digests + images + exemplar attach +
# generic block checklist + search fallback) MINUS the series specifics:
# the sizes <h2>+<table> block is optional (only when the product's own
# size data exists in the fetched sources) and no MOD_TEXT is emitted.
# Such cards never run through the series/mod-master path either (they
# are compose targets, not mods).
# PIPELINE_CATALOG_DIR holds manufacturer PDF catalogs (host paths); when
# it exists and holds >=1 .pdf, the newest file's path rides the task
# prompt as a provenance hint, compose_parent cards ONLY.
CATALOG_DIR = os.environ.get("PIPELINE_CATALOG_DIR",
                             os.path.join(REPO_ROOT, "materials",
                                          "catalogs"))
# Durable parent-description exemplar (committed knowledge, mirrored into
# the container via the ./knowledge bind-mount): the COMPLETE DETAIL_TEXT
# of the richest real parent, one .html per category slug
# (knowledge/compose_exemplars/<slug>.html); turning-tools additionally
# carries per-execution files (<slug>-R.html / <slug>-L.html, picked by
# the parent NAME containing «лев»). Compose_parent cards get the
# resolved file attached as a separate --file (style/structure
# reference only, never a fact source); no match falls back to the
# newest .html in the dir; absent dir means no attach (no crash).
COMPOSE_EXEMPLAR_DIR = os.environ.get("PIPELINE_COMPOSE_EXEMPLAR_DIR",
                                      os.path.join(REPO_ROOT, "knowledge",
                                                   "compose_exemplars"))
# Owner-facing short modification text (parent composer MOD_TEXT sentinel):
# parent-compose runs write the agent's MOD_TEXT paragraph to
# docs/mod-text-<category>.html for the owner to copy. Plain-compose
# cards never write it (no modifications exist — a stray sentinel is
# stripped pre-validation and only logged).
# docs/mod-text-<category>.html for the owner to copy. The docs dir is
# committed; the file itself is runtime-written (overwritten on every
# compose) and always holds the LATEST compose's text.
DOCS_DIR = os.environ.get("PIPELINE_DOCS_DIR",
                          os.path.join(REPO_ROOT, "docs"))
MOD_TEXT_FIELD_ID = "MOD_TEXT"
# Server-side series fill (modifications by analogy): the parent card
# carries the size table in DETAIL_TEXT plus the child ID list in
# PROP[256]; the first filled child is stored as the reference sample,
# later children are drafted against it. Series state lives in
# knowledge/pipeline/series/<parent_id>.json (gitignored runtime state).
# All limits are env-overridable, never hardcoded inline.
SERIES_DIR = os.environ.get("PIPELINE_SERIES_DIR",
                            os.path.join(PIPELINE_DIR, "series"))
SERIES_PARENT_PROP = "PROP[256]"  # child ID list on the parent card
SERIES_PARENT_LINK_PROP = "PROP[14]"  # parent ID on a modification card
SERIES_MIN_ROWS = int(os.environ.get("PIPELINE_SERIES_MIN_ROWS", "3"))
SERIES_MAX_TABLES = int(os.environ.get("PIPELINE_SERIES_MAX_TABLES", "20"))
SERIES_MAX_ROWS = int(os.environ.get("PIPELINE_SERIES_MAX_ROWS", "500"))
SERIES_MAX_ROW_CELLS = int(os.environ.get("PIPELINE_SERIES_MAX_ROW_CELLS",
                                          "50"))
SERIES_MAX_CELL_CHARS = int(os.environ.get("PIPELINE_SERIES_MAX_CELL_CHARS",
                                           "2000"))
SERIES_MAX_DETAIL_CHARS = int(os.environ.get(
    "PIPELINE_SERIES_MAX_DETAIL_CHARS", "4000"))
SERIES_MAX_REF_PROPS = int(os.environ.get("PIPELINE_SERIES_MAX_REF_PROPS",
                                          "12"))
SERIES_MAX_REF_PROP_CHARS = int(os.environ.get(
    "PIPELINE_SERIES_MAX_REF_PROP_CHARS", "1000"))

_BUNDLED_OPENCODE = os.path.expanduser("~/.opencode/bin/opencode")
OPENCODE_BIN = os.environ.get("OPENCODE_BIN",
                              _BUNDLED_OPENCODE
                              if os.path.isfile(_BUNDLED_OPENCODE)
                              else "opencode")

BATCH_INSTRUCTION = (
    "Propose fill_plan values for EVERY request in the attached batch file. "
    "Output ONLY the JSON object keyed by request_id, no prose, no fences."
)


def utcnow_iso():
    return datetime.now(timezone.utc).isoformat()


def ensure_dirs():
    for path in (REQUEST_DIR, RESULT_DIR, STATUS_DIR):
        os.makedirs(path, exist_ok=True)


def load_json_file(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json_file(path, obj):
    tmp_fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(path),
                                        prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def status_path(request_id):
    return os.path.join(STATUS_DIR, request_id + ".json")


def result_path(request_id):
    return os.path.join(RESULT_DIR, request_id + ".json")


def read_status(request_id):
    try:
        data = load_json_file(status_path(request_id))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _status_updated_at_epoch(updated_at):
    """Epoch seconds of a status updated_at ISO stamp, or None.

    Naive stamps are read as UTC; a trailing Z is accepted; anything
    unparseable yields None (the caller treats that as "not a re-send").
    """
    if not isinstance(updated_at, str) or not updated_at.strip():
        return None
    text = updated_at.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    try:
        return stamp.timestamp()
    except (OverflowError, OSError):
        return None


def _request_is_resend(request_file_path, status):
    """True when a done-marked request file was re-sent after its status.

    Re-send detection rule: the request file counts as PENDING (re-send)
    only when its FILE mtime is strictly NEWER than the status file's
    updated_at. Equal-or-older mtime is a true duplicate and stays
    skipped; a missing/unparseable updated_at also stays skipped.
    No loop risk: after processing, write_status stamps a fresh
    updated_at newer than the file mtime, so the request is done again.
    """
    status_epoch = _status_updated_at_epoch(status.get("updated_at"))
    if status_epoch is None:
        return False
    try:
        return os.path.getmtime(request_file_path) > status_epoch
    except OSError:
        return False


def write_status(request_id, state, attempts, error=None, result=None,
                 invocations=0, note=None):
    doc = {
        "request_id": request_id,
        "state": state,
        "attempts": attempts,
        "invocations": invocations,
        "result": result,
        "error": error,
        "updated_at": utcnow_iso(),
    }
    if note is not None:
        doc["note"] = note
    write_json_file(status_path(request_id), doc)


def pending_requests():
    """Envelopes in REQUEST_DIR not yet done, oldest-received first.

    Processing order is chronological by envelope received_at (ISO-8601;
    lexicographic order matches chronological order for the UTC stamps the
    bridge writes). Envelopes without a timestamp sort last; the file name
    breaks ties deterministically.
    """
    try:
        names = sorted(os.listdir(REQUEST_DIR))
    except FileNotFoundError:
        return []
    staged = []
    for name in names:
        if not name.endswith(".json") or name.startswith(".tmp-"):
            continue
        request_id = name[:-len(".json")]
        request_path = os.path.join(REQUEST_DIR, name)
        status = read_status(request_id)
        if status.get("state") == "done":
            # Done usually means skip — unless the owner re-sent this
            # request_id after the status was written (request file mtime
            # newer than status updated_at): then the normal path runs
            # again (compose cards hit the fingerprint cache check there).
            # A re-send keeps its stored result file under the same name,
            # so the adopt-below branch must NOT swallow it either.
            if not _request_is_resend(request_path, status):
                continue
        elif os.path.isfile(result_path(request_id)):
            # Result exists but no done-status (e.g. interrupted run):
            # adopt it instead of re-processing.
            write_status(request_id, "done", attempts=0,
                         result=os.path.basename(result_path(request_id)))
            continue
        try:
            envelope = load_json_file(request_path)
        except (OSError, ValueError):
            continue
        if not isinstance(envelope, dict) or "payload" not in envelope:
            continue
        received_at = envelope.get("received_at")
        if not isinstance(received_at, str):
            received_at = ""
        staged.append((received_at, name, {
            "request_id": envelope.get("request_id", request_id),
            "payload": envelope.get("payload", {}),
        }))
    staged.sort(key=lambda entry: (entry[0] == "", entry[0], entry[1]))
    return [item for _, _, item in staged]


def load_registry(path=None):
    """Category registry {slug: {category, breadcrumb_keywords,
    section_ids}}; missing/unreadable file means "no registry"."""
    target = path or REGISTRY_PATH
    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_profiles(categories_dir=None):
    """All committed category profiles {slug: profile}.

    registry.json itself is skipped (it is the resolution map, not a
    field contract). Profiles that fail to parse are skipped silently;
    an empty dict means "fall back to the single-PROFILE_PATH path".
    """
    target = categories_dir or CATEGORIES_DIR
    try:
        names = sorted(os.listdir(target))
    except OSError:
        return {}
    profiles = {}
    for name in names:
        if not name.endswith(".json") or name == "registry.json":
            continue
        try:
            with open(os.path.join(target, name), "r",
                      encoding="utf-8") as f:
                profiles[name[:-len(".json")]] = json.load(f)
        except (OSError, ValueError):
            continue
    return profiles


def resolve_category(payload, registry=None, fallback=None):
    """Pick the category slug for one snapshot payload.

    (a) exact section-id match: payload category_hint.sections values
        (userscript sends [{value, text}, ...]) against registry
        section_ids; (b) keyword hit from the MOST SPECIFIC section
        text: among all (slug, keyword, keyword-source-text) hits in
        sections[].text (e.g. ". . Хомуты" — case-insensitive
        substring), the one whose source text is the SHORTEST wins
        (leaf-level titles are short); ties keep registry order, and
        any section-text hit beats a breadcrumb-only hit (the
        breadcrumb is consulted only when no section text matches,
        first registry hit wins there); (c) the PIPELINE_CATEGORY
        fallback with a WARNING (covers snapshots without
        category_hint, e.g. old envelopes).
    """
    fallback_slug = fallback if fallback is not None else CATEGORY
    reg = registry if registry is not None else load_registry()
    hint = {}
    if isinstance(payload, dict):
        hint = payload.get("category_hint", {}) or {}
        if not isinstance(hint, dict):
            hint = {}
    # (a) exact section-id match
    sections = hint.get("sections", []) or []
    if not isinstance(sections, list):
        sections = [sections]
    seen_ids = set()
    for entry in sections:
        value = entry.get("value") if isinstance(entry, dict) else entry
        if value is None:
            continue
        text = str(value).strip()
        if text:
            seen_ids.add(text)
    if seen_ids and isinstance(reg, dict):
        for slug, entry in reg.items():
            wanted = set()
            if isinstance(entry, dict):
                for raw in entry.get("section_ids", []) or []:
                    token = str(raw).strip()
                    if token:
                        wanted.add(token)
            if wanted and seen_ids & wanted:
                print("executor: category resolved %s (section-id match)"
                      % slug, flush=True)
                return slug
    # (b) section-text keyword hits first (case-insensitive):
    # sections[].text entries like ". . Хомуты" carry the category when
    # the breadcrumb is generic admin chrome such as "Рабочий стол ...
    # Продукция". Among all (slug, keyword, source-text) hits the one
    # whose source text is the SHORTEST wins (leaf-level section titles
    # are short: ". . Хомуты" beats ". . Нержавеющий крепеж"); ties
    # keep registry order. Any section-text hit beats a breadcrumb-only
    # hit — the breadcrumb is consulted only when no section text
    # matches (first registry slug with a keyword hit wins there).
    crumbs = hint.get("breadcrumb", []) or []
    if not isinstance(crumbs, list):
        crumbs = [crumbs]
    section_texts = [
        str(entry.get("text", "")) for entry in sections
        if isinstance(entry, dict) and entry.get("text")
    ]
    if any(text.strip() for text in section_texts) \
            and isinstance(reg, dict):
        best = None  # (source_len, registry_index, slug, keyword)
        for reg_index, (slug, entry) in enumerate(reg.items()):
            keywords = entry.get("breadcrumb_keywords", []) \
                if isinstance(entry, dict) else []
            for keyword in keywords or []:
                needle = str(keyword).casefold()
                if not needle:
                    continue
                for source in section_texts:
                    if needle in source.casefold():
                        candidate = (len(source), reg_index, slug,
                                     keyword)
                        if best is None or (candidate[0], candidate[1]) \
                                < (best[0], best[1]):
                            best = candidate
        if best is not None:
            print("executor: category resolved %s "
                  "(keyword %r)" % (best[2], best[3]),
                  flush=True)
            return best[2]
    crumb_blob = " ".join(str(crumb) for crumb in crumbs).casefold()
    if crumb_blob.strip() and isinstance(reg, dict):
        for slug, entry in reg.items():
            keywords = entry.get("breadcrumb_keywords", []) \
                if isinstance(entry, dict) else []
            for keyword in keywords or []:
                needle = str(keyword).casefold()
                if needle and needle in crumb_blob:
                    print("executor: category resolved %s "
                          "(keyword %r)" % (slug, keyword),
                          flush=True)
                    return slug
    # (c) fallback (also covers missing category_hint entirely)
    print("executor: WARNING category unresolved, using fallback %s"
          % fallback_slug, flush=True)
    return fallback_slug


def sanitize_owner_urls(value, max_urls=None):
    """Owner-provided reference URLs from a snapshot payload.

    Keeps http(s) URLs only, drops garbage tokens, truncates each URL to
    MAX_OWNER_URL_LEN chars, caps the list at `max_urls` entries
    (default MAX_OWNER_URLS; plain-compose cards pass MAX_PLAIN_URLS)
    (order kept, duplicates dropped). Accepts the snapshot list form, or
    a raw string split the same way the userscript splits its input
    field (commas/whitespace/newlines); anything else means no URLs.
    """
    cap = max_urls if max_urls is not None else MAX_OWNER_URLS
    if isinstance(value, str):
        tokens = re.split(r"[\s,]+", value)
    elif isinstance(value, (list, tuple)):
        tokens = list(value)
    else:
        return []
    urls = []
    for token in tokens:
        if not isinstance(token, str):
            continue
        url = token.strip()
        if not url:
            continue
        if not re.match(r"(?i)^https?://", url):
            continue
        if len(url) > MAX_OWNER_URL_LEN:
            url = url[:MAX_OWNER_URL_LEN]
        if url not in urls:
            urls.append(url)
        if len(urls) >= cap:
            break
    return urls


def owner_reference_line(urls):
    """English prompt line pointing the draft agent at owner URLs."""
    refs = ", ".join(urls) if urls else "none"
    return ("Owner-provided reference URL(s) for this card "
            "(trusted primary reference, fetched by you): " + refs)


def is_compose_parent(payload):
    """Owner toggle: this card is a PARENT to compose from its links."""
    return (isinstance(payload, dict)
            and payload.get("owner_compose_parent") is True)


def is_compose_plain(payload):
    """Owner toggle: this card is a PLAIN product to compose.

    A neutral product with no series/modifications (userscript v1.3.38
    «Составить описание»): same compose machinery as a parent, minus
    the series specifics (sizes table optional, no MOD_TEXT).
    """
    return (isinstance(payload, dict)
            and payload.get("owner_compose_plain") is True)


def is_compose_card(payload):
    """Any compose card (parent or plain)."""
    return is_compose_parent(payload) or is_compose_plain(payload)


def is_plain_only_compose(payload):
    """Plain-compose card that is NOT also flagged parent.

    A contradictory double-flagged payload is treated as a parent (the
    stricter path: sizes table required, MOD_TEXT allowed); the
    userscript's mutually-exclusive toggles prevent this in practice.
    """
    return is_compose_plain(payload) and not is_compose_parent(payload)


def compose_url_cap(payload):
    """Owner-URL cap for one card: 5 for plain-compose, 12 otherwise."""
    if is_plain_only_compose(payload):
        return MAX_PLAIN_URLS
    return MAX_OWNER_URLS


def owner_urls_for(payload):
    """Capped owner URLs honoring the card kind (plain=5, else 12)."""
    return sanitize_owner_urls(
        payload.get("owner_source_urls") if isinstance(payload, dict)
        else None,
        compose_url_cap(payload))


def catalog_pdf_path(catalog_dir=None):
    """Newest .pdf in the catalog dir (host path), or None.

    The dir defaults to PIPELINE_CATALOG_DIR (materials/catalogs under
    the repo root when relative); absent dir or no PDFs means None —
    the caller simply omits the catalog line then.
    """
    target = catalog_dir or CATALOG_DIR
    if not os.path.isabs(target):
        target = os.path.join(REPO_ROOT, target)
    try:
        names = sorted(os.listdir(target))
    except OSError:
        return None
    pdfs = [name for name in names
            if name.lower().endswith(".pdf")
            and os.path.isfile(os.path.join(target, name))]
    if not pdfs:
        return None
    pdfs.sort(key=lambda name: os.path.getmtime(os.path.join(target,
                                                             name)))
    return os.path.join(target, pdfs[-1])


def compose_exemplar_path(category=None, parent_name=None,
                          exemplar_dir=None):
    """Durable parent-description exemplar for compose cards (host path).

    Generalized resolution (single source of truth = the attached
    exemplar): an execution pair <slug>-R.html / <slug>-L.html wins
    first for ANY slug carrying one (a parent name containing «лев»
    case-insensitively takes the -L file, anything else the -R file —
    the turning-tools convention, now category-generic); a missing
    wanted execution file falls through to the single <slug>.html;
    then to the newest .html in the dir (legacy fallback); absent dir
    or no .html files means None — the caller simply omits the attach.
    Never raises.
    """
    target = exemplar_dir or COMPOSE_EXEMPLAR_DIR
    if not os.path.isabs(target):
        target = os.path.join(REPO_ROOT, target)
    try:
        names = sorted(os.listdir(target))
    except OSError:
        return None
    htmls = [name for name in names
             if name.lower().endswith(".html")
             and os.path.isfile(os.path.join(target, name))]
    if not htmls:
        return None
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_",
                  str(category)).strip("_") if category else ""
    if slug:
        pair_files = {slug + "-R.html", slug + "-L.html"}
        if pair_files & set(htmls):
            if parent_name and "лев" in str(parent_name).casefold():
                wanted_exec = slug + "-L.html"
            else:
                wanted_exec = slug + "-R.html"
            for name in htmls:
                if name == wanted_exec:
                    return os.path.join(target, name)
    if category:
        wanted = slug + ".html"
        for name in htmls:
            if name == wanted:
                return os.path.join(target, name)
    htmls.sort(key=lambda name: os.path.getmtime(os.path.join(target,
                                                              name)))
    return os.path.join(target, htmls[-1])


def compose_exemplar_html(category=None, parent_name=None,
                          exemplar_dir=None):
    """File content of the resolved compose exemplar, or None.

    Same resolution as compose_exemplar_path (so the prompt attach,
    the validator and the sanity gate always enforce the same file);
    the validator/gate stay filesystem-agnostic by receiving this
    string. Unreadable files and unresolvable categories mean None.
    Never raises.
    """
    path = compose_exemplar_path(category, parent_name, exemplar_dir)
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def parent_composer_instruction(catalog_pdf=None):
    """English PARENT-COMPOSER block for the draft agent (compose cards)."""
    lines = [
        "PARENT-COMPOSER MODE: this card is a PARENT to compose, not a "
        "modification. Its owner_source_urls (N links) are its planned "
        "future modifications — EACH link is ONE future modification and "
        "becomes ONE row of the size table. Attached files: the manifest "
        "+ per-page PAGE DIGESTS (page_<n>.txt — the product description "
        "text of each manufacturer page; generic extraction that may "
        "contain nav remnants, judge context) + catalog-screenshot images "
        "are ATTACHED to this invocation (--file flags; the manifest maps "
        "each page url to its files) — READ the attached files directly "
        "(no webfetch needed for these pages). The series/characteristics "
        "table: columns = the designation/key column + the characteristic "
        "columns that the family's OWN fetched sources actually provide "
        "(use the family's own labels — never a fixed column set; "
        "different product types have different dimensions: slings have "
        "length/load/hook type, cutting tools have geometry angles, "
        "etc.). The page DIGEST text and the catalog-screenshot IMAGE "
        "complement each other — read the image rows carefully; "
        "cross-check designation and key dimensions between digest and "
        "image; if a digest or image is missing/unreadable for a page → "
        "those cells needs_manual_review (honest), never invent. Pages "
        "with fetch errors in the manifest and no attached files may "
        "still be fetched inline.",
        "Identical catalog images are deduplicated: read each unique "
        "image ONCE and map its rows to every page that references it.",
        "From each page extract the designation code and the size/spec "
        "values for the family's own columns (one table row per link). "
        "For a PARENT compose the table MUST include every family "
        "variant the sources show — a parent with linked modifications "
        "is expected to yield >= 3 data rows; if the sources show "
        "fewer, flag needs_manual_review honestly (never invent rows). "
        "Build ONE horizontal table with "
        "EXACTLY this opening tag: "
        '<table border="1" cellpadding="1" cellspacing="1" '
        'style="width: 100%;"> with a <th> header row (one <th> per '
        "family column above) and one data row per link (designation in <b> in "
        "the first cell). Size/characteristics table formatting: plain "
        "bordered table — every cell is a plain <td> with NO "
        "text-align/align styles and NO <th>; do not center cells (the "
        "exemplar's centering is formatting noise — keep only the plain "
        "bordered look; the empty centered drawing-placeholder <p> before "
        "the table stays as is). An EXEMPLAR parent description is attached — "
        "the saved real card page for this series (an R/L execution "
        "variant when the category carries one). The exemplar is the "
        "STYLE and WORDING reference only (sentence style, list "
        "phrasing, table formatting — the attached exemplar's table is a "
        "FORMATTING hint only (border/alignment), never a column "
        "template; paraphrase facts, never copy "
        "marketing verbatim, never treat exemplar wording as a fact "
        "source): the DETAIL_TEXT block structure is FIXED, six blocks "
        "in this order — (1) opening intro <p> paragraph(s) starting "
        "with the product name (model designation and/or brand from "
        "the card NAME) stating what the product is for and where it "
        "is applied, most important facts first; (2) one marked note "
        "<p class=\"marked\"> of 1-2 sentences (attention-style or "
        "safety note, whichever fits the product type); (3) "
        "<h2>Преимущества</h2> with a bulleted <ul>; (4) <h2>Сферы "
        "применения</h2> with a bulleted <ul>; (5) ONE of <h2>Размеры"
        "</h2> or <h2>Технические характеристики</h2> — pick by table "
        "content (many numeric rows means the first title, mixed "
        "textual specs mean the second); (6) the sizes/tech table "
        "REQUIRED from the family data, preceded by an empty "
        "centered <p> (drawing placeholder) immediately before the "
        "table. A fixed "
        "block missing from the composed DETAIL_TEXT is rejected; "
        "every <h2> carries style=\"text-align: justify;\".",
        "Missing value on a page: use the manufacturer catalog PDF path "
        "below (search by the designation code) when present; still "
        "missing → GOST/ISO per the category → web search; still missing "
        "→ leave the cell EMPTY (never invent).",
        "When a card carries NO owner links (no attached_files for "
        "it): FIRST find the series' data online (websearch; official "
        "manufacturer pages preferred), fetch what is reachable, and "
        "compose from those; anything unfindable or unverifiable → "
        "honest needs_manual_review, never invent.",
        "PLAIN-COMPOSE VARIANT: a card carrying \"compose_mode\": "
        "\"plain\" is a PLAIN product (no series, no modifications) — "
        "compose it per the same fixed six-block structure, series "
        "specifics dropped: the sizes <h2>+<table> block is OPTIONAL — include "
        "it ONLY when the product's own size/spec data is present in "
        "the fetched sources (then the table plus the empty centered "
        "drawing placeholder before it, as usual); when the data is "
        "absent, OMIT the sizes block entirely and flag "
        "needs_manual_review with note «нет данных для таблицы — "
        "добавьте вручную». NEVER emit a MOD_TEXT item for "
        "plain-compose cards (no modifications exist). All other "
        "blocks and bans apply unchanged.",
        "DETAIL_TEXT: the six fixed blocks in order (intro naming the "
        "product first, marked note, two list sections, sizes h2, "
        "table); retail style and length follow the exemplar "
        "(~9000-11000 chars). Then the "
        "other 5 blocks per the existing rules (PROP[468] features, no "
        "sizes; META TITLE = name + 'купить в Москве'; META KEYWORDS; "
        "META DESCRIPTION = name + purpose + material + trailer; "
        "PROP[506] keywords) plus ONE extra MOD_TEXT item (short "
        "modification text, NOT a card field: one <p> paragraph, 7-8 "
        "sentences, per-modification angle, no brand/sizes/material/META "
        "trailer; the size fragment = the first table row's principal "
        "dimension value(s) verbatim from the composed table (e.g. tool "
        "WхL, sling length/diameter) — never a fixed WxL pattern; its "
        "FIRST sentence "
        "MUST name the series designation taken from the card NAME "
        "(e.g. «Серия SVUCL объединяет…» style); NO stray Latin/English "
        "words inside Russian text — designation codes (SVUCL, SVJCR…), "
        "dimension patterns (16х180), standards (ISO 1832, ГОСТ 19042-80) "
        "and units are allowed, random English words (e.g. «nothing»/ "
        "«positive») are banned). Locked fields "
        "(NAME, article, search/code, barcode, external code) are NEVER "
        "proposed.",
        ("source_url for table values = the manufacturer page the row "
         "came from; the catalog PDF path below may be cited as the "
         "source for catalog-derived cells. All hard rules hold (no "
         "invented values, needs_manual_review on doubt)."),
    ]
    if catalog_pdf:
        lines.append("Manufacturer catalog PDF (authoritative for sizes): "
                     + catalog_pdf + " — NOTE the pipeline cannot open "
                     "PDF files yet (no text-extraction stage), so treat "
                     "this path as provenance-only and never guess values "
                     "from it; leave the cell EMPTY when unfetchable.")
    return " ".join(lines)


def fetch_url_bytes(url, max_bytes):
    """GET one URL with the browser User-Agent (host-side, stdlib only).

    Returns (data_bytes_or_None, content_type_or_empty, error_or_None).
    Never raises; oversize bodies (> max_bytes) are reported as errors.
    """
    request = urllib.request.Request(url,
                                     headers={"User-Agent":
                                              COMPOSE_FETCH_UA})
    try:
        with urllib.request.urlopen(request,
                                    timeout=COMPOSE_FETCH_TIMEOUT_S) as resp:
            content_type = resp.headers.get("Content-Type", "") or ""
            data = resp.read(max_bytes + 1)
    except Exception as exc:
        return None, "", "%s: %s" % (type(exc).__name__, exc)
    if len(data) > max_bytes:
        return None, content_type, "body exceeds %d bytes" % max_bytes
    if not data:
        return None, content_type, "empty body"
    return data, content_type, None


def extract_content_image_urls(html, base_url):
    """Absolute image URLs from page HTML: primary pattern, else fallback.

    Primary: img/data-src URLs containing a CONTENT_IMAGE_MARKERS
    substring (the proven CMS catalog-screenshot pattern). Fallback
    (documented heuristic): every other <img> URL except ones matching
    _GENERIC_IMAGE_EXCLUDE_RE (logos/icons/svg site chrome).
    """
    tags = re.findall(r"<img\b[^>]*>", html or "", flags=re.IGNORECASE)
    raw_urls = []
    for tag in tags:
        for attr in ("data-original", "data-src", "src"):
            match = re.search(attr + r"""\s*=\s*["']([^"']+)["']""",
                              tag, flags=re.IGNORECASE)
            if match:
                token = match.group(1).strip()
                if token:
                    raw_urls.append(token)
                break  # one URL per tag (lazy-load attr wins over src)
    absolute = []
    for raw in raw_urls:
        if raw.startswith("data:"):
            continue
        full = urllib.parse.urljoin(base_url, raw)
        if full not in absolute:
            absolute.append(full)
    primary = [url for url in absolute
               if any(marker in url for marker in CONTENT_IMAGE_MARKERS)]
    if primary:
        return primary
    return [url for url in absolute
            if not _GENERIC_IMAGE_EXCLUDE_RE.search(url)]


def image_extension(content_type, url):
    """File extension for a downloaded image (Content-Type wins)."""
    ctype = (content_type or "").lower()
    if "png" in ctype:
        return ".png"
    if "webp" in ctype:
        return ".webp"
    if "gif" in ctype:
        return ".gif"
    if "jpeg" in ctype or "jpg" in ctype:
        return ".jpg"
    path = urllib.parse.urlparse(url).path.lower()
    if path.endswith(".jpeg"):
        return ".jpg"
    for ext in (".png", ".jpg", ".gif", ".webp"):
        if path.endswith(ext):
            return ext
    return ".png"


def extract_page_digest(html_text, cap=None):
    """Slim per-page text digest of a manufacturer page (generic only).

    Strips <script>/<style>/<noscript> subtrees, nav/header/footer/aside
    subtrees plus elements whose class/id hints at chrome (breadcrumb,
    menu, footer, header, sidebar), then all remaining tags; collapses
    whitespace into paragraphs and caps the length at `cap` chars
    (default COMPOSE_DIGEST_CHARS), truncating at a paragraph boundary.

    Generic extraction only: stdlib regexes, no site-specific selectors
    and no DOM parser. Limits (documented, by design): nested same-tag
    chrome can leak remnants into the digest, and tag-soup pages may
    keep stray text — the compose prompt tells the agent the digest may
    contain nav remnants and to judge context. After tag-stripping,
    boilerplate lines are dropped via _digest_line_is_junk (documented
    junk constants above): cart/cookie/subscribe/login chrome, phone
    labels and lonely phone-number lines, plus каталог/оплата/доставка
    ONLY as standalone short lines (at most _DIGEST_JUNK_SHORT_MAX_WORDS
    words — long product sentences, e.g. a "Доставка по РФ ..." sentence,
    survive the guard).
    """
    if cap is None:
        cap = COMPOSE_DIGEST_CHARS
    text = html_text if isinstance(html_text, str) else str(html_text or "")
    text = _DIGEST_STRIP_SUBTREE_RE.sub(" ", text)
    # Chrome-tag subtrees first, then class/id-hinted chrome; repeat —
    # removing an inner chrome tag can surface a hinted wrapper.
    for _ in range(3):
        reduced = _DIGEST_CHROME_TAG_RE.sub(" ", text)
        reduced = _DIGEST_CHROME_ATTR_RE.sub(" ", reduced)
        if reduced == text:
            break
        text = reduced
    text = _DIGEST_BLOCK_CLOSE_RE.sub("\n", text)
    text = re.sub(r"<br\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    paragraphs = []
    for line in text.split("\n"):
        collapsed = re.sub(r"\s+", " ", line).strip()
        if collapsed and not _digest_line_is_junk(collapsed):
            paragraphs.append(collapsed)
    digest = "\n\n".join(paragraphs)
    if cap < 0:
        return digest
    if len(digest) <= cap:
        return digest
    cut = digest[:cap]
    for sep in ("\n\n", "\n"):
        pos = cut.rfind(sep)
        if pos >= cap // 2:
            return cut[:pos]
    space = cut.rfind(" ")
    if space > 0:
        return cut[:space]
    return cut


def compose_work_dir(request_id, work_parent=None):
    """Work dir for one compose request: <parent>/compose-<safe_id>."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_",
                  str(request_id or "")).strip("_") or "unknown"
    return os.path.join(work_parent or COMPOSE_WORK_PARENT,
                        "compose-" + safe)


def fetch_compose_attachments(urls, request_id, work_parent=None):
    """Fetch owner pages + content images for one compose card.

    Saves page_<n>.html (full page, kept on disk for diagnosis — NEVER
    attached), page_<n>.txt (slim digest, the attached text) and
    img_<n>_<k>.<ext> into the request work dir plus manifest.json
    ({request_id, pages: [{idx, url, html_file, digest_file,
    image_files[], fetch_errors[]}], unique_images: [{file,
    pages: [idx, ...]}]}). Images are deduplicated by sha256 of their
    bytes within one run: a byte-identical image is saved ONCE and every
    later page references the shared path (per-page image_files keeps
    the shared path for compat; unique_images maps each unique file to
    the page indexes referencing it). Never raises: every page/image
    failure is recorded in the manifest and the run continues. Returns
    the manifest dict with "manifest" (path, None when unwritable) and
    "work_dir" attached.
    """
    manifest = {"request_id": request_id, "pages": [], "unique_images": []}
    try:
        work_dir = compose_work_dir(request_id, work_parent)
        os.makedirs(work_dir, exist_ok=True)
    except OSError as exc:
        manifest["manifest"] = None
        manifest["work_dir"] = None
        manifest["pages"] = [{"idx": -1, "url": url, "html_file": None,
                              "digest_file": None, "image_files": [],
                              "fetch_errors": ["work dir failed: %s" % exc]}
                             for url in urls]
        return manifest
    total_bytes = 0
    seen_hashes = {}  # sha256 hex of image bytes -> {"file": path,
    #                                            "pages": [page idx, ...]}
    for idx, url in enumerate(urls):
        page = {"idx": idx, "url": url, "html_file": None,
                "digest_file": None, "image_files": [],
                "fetch_errors": []}
        data, _ctype, error = fetch_url_bytes(url, COMPOSE_MAX_PAGE_BYTES)
        if error or not data:
            page["fetch_errors"].append(error or "empty page")
            manifest["pages"].append(page)
            continue
        html_path = os.path.join(work_dir, "page_%d.html" % idx)
        try:
            with open(html_path, "wb") as f:
                f.write(data)
            page["html_file"] = html_path
        except OSError as exc:
            page["fetch_errors"].append("html save failed: %s" % exc)
            manifest["pages"].append(page)
            continue
        html_text = data.decode("utf-8", errors="replace")
        digest_path = os.path.join(work_dir, "page_%d.txt" % idx)
        try:
            with open(digest_path, "w", encoding="utf-8") as f:
                f.write(extract_page_digest(html_text))
            page["digest_file"] = digest_path
        except OSError as exc:
            page["fetch_errors"].append("digest save failed: %s" % exc)
        image_urls = extract_content_image_urls(html_text, url)
        image_urls = image_urls[:COMPOSE_MAX_IMAGES_PER_PAGE]
        for pos, image_url in enumerate(image_urls):
            if total_bytes >= COMPOSE_MAX_TOTAL_BYTES:
                page["fetch_errors"].append(
                    "total size cap reached, %d image(s) skipped"
                    % (len(image_urls) - pos))
                break
            image_data, image_ctype, image_error = fetch_url_bytes(
                image_url, COMPOSE_MAX_IMAGE_BYTES)
            if image_error or not image_data:
                page["fetch_errors"].append(
                    "image failed %s: %s" % (image_url,
                                             image_error or "empty"))
                continue
            image_hash = hashlib.sha256(image_data).hexdigest()
            known = seen_hashes.get(image_hash)
            if known is not None:
                # Byte-identical to an already-saved image: reference
                # the shared file, save (and count) no second copy.
                page["image_files"].append(known["file"])
                if idx not in known["pages"]:
                    known["pages"].append(idx)
                continue
            if total_bytes + len(image_data) > COMPOSE_MAX_TOTAL_BYTES:
                page["fetch_errors"].append(
                    "image skipped (total size cap): %s" % image_url)
                continue
            image_path = os.path.join(
                work_dir, "img_%d_%d%s" % (idx, pos, image_extension(
                    image_ctype, image_url)))
            try:
                with open(image_path, "wb") as f:
                    f.write(image_data)
            except OSError as exc:
                page["fetch_errors"].append("image save failed: %s" % exc)
                continue
            page["image_files"].append(image_path)
            total_bytes += len(image_data)
            seen_hashes[image_hash] = {"file": image_path, "pages": [idx]}
        manifest["pages"].append(page)
    manifest["unique_images"] = [{"file": entry["file"],
                                  "pages": list(entry["pages"])}
                                 for entry in seen_hashes.values()]
    manifest_path = os.path.join(work_dir, "manifest.json")
    try:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump({"request_id": request_id,
                       "pages": manifest["pages"],
                       "unique_images": manifest["unique_images"]},
                      f, ensure_ascii=False, indent=2)
        manifest["manifest"] = manifest_path
    except OSError as exc:
        manifest["manifest"] = None
        print("executor: WARNING compose manifest unwritable: %s" % exc,
              flush=True)
    manifest["work_dir"] = work_dir
    return manifest


def identity_of(snapshot):
    """Product identity for the draft prompt (search keys, NOT proposals)."""
    name, article = None, None
    fields = snapshot.get("fields", []) if isinstance(snapshot, dict) else []
    for field in fields:
        if not isinstance(field, dict):
            continue
        value = field.get("value")
        if isinstance(value, bool) or value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if field.get("field_id") == "NAME":
            name = text
        label = str(field.get("label", "")).casefold()
        if "артикул" in label and article is None:
            article = text
    if name is None and isinstance(snapshot, dict):
        name = str(snapshot.get("card_id", ""))
    return {"name": name, "article": article}


def batch_fields(snapshot, profile=None, category=None):
    """Unlocked snapshot fields for the draft prompt.

    Locked fields are omitted entirely (validator strips them downstream
    anyway); NAME/article travel inside `identity` marked DO-NOT-PROPOSE.

    With a profile given, only fields matching the profile contract
    (knowledge/categories/<slug>.json `fields` + `extra_fields`) are kept:
    match by canonical PROP code first (PROP[32][n0] and the mangled
    PROP_468__... form both map to PROP[32]/PROP[468]), else by normalized
    label against the contract name/label. Options arrays travel only on
    these matched fields, which is what shrinks real-card batches from
    ~450 fields (~320 KB, mostly option lists) to ~25 (<30 KB).

    Fallback: if NO unlocked field matches (e.g. a normalization
    regression, or a resolved category whose profile matches nothing),
    the unfiltered unlocked list is kept and a warning is printed that
    names the resolved category, so the batch can never silently come
    back empty.
    With profile=None the legacy unfiltered behavior applies.
    """
    unlocked = []
    fields = snapshot.get("fields", []) if isinstance(snapshot, dict) else []
    for field in fields:
        if not isinstance(field, dict):
            continue
        if field.get("locked"):
            continue
        field_id = field.get("field_id")
        if not field_id:
            continue
        unlocked.append(field)
    if profile is None:
        return [_batch_field_entry(field) for field in unlocked]
    codes, labels = _contract_sets(profile)
    if not codes and not labels:
        return [_batch_field_entry(field) for field in unlocked]
    matched = [
        field for field in unlocked
        if snapshot_code(field.get("field_id")) in codes
        or norm_label(field.get("label", "")) in labels
    ]
    if not matched and unlocked:
        card_id = snapshot.get("card_id", "?") \
            if isinstance(snapshot, dict) else "?"
        scope = ("category %s" % category) if category else "no category"
        print("batch_fields: WARNING card %s [%s]: no contract match "
              "among %d unlocked fields - keeping all "
              "(unfiltered fallback)"
              % (card_id, scope, len(unlocked)), flush=True)
        return [_batch_field_entry(field) for field in unlocked]
    return [_batch_field_entry(field) for field in matched]


def _batch_field_entry(field):
    label = str(field.get("label", ""))
    if len(label) > MAX_BATCH_LABEL_CHARS:
        label = label[:MAX_BATCH_LABEL_CHARS] + "…"
    return {
        "field_id": str(field.get("field_id")),
        "label": label,
        "type": str(field.get("type", "")),
        "options": field.get("options"),
        "value": field.get("value"),
    }


_PROP_NUM_RE = re.compile(r"^PROP\[(\d+)\]")
_MANGLED_PROP_RE = re.compile(r"^PROP_(\d+)__")
_PAREN_SUFFIX_RE = re.compile(r"\s*\([^()]*\)\s*$")
# Inline admin-menu JS leaking into a real-card label cell (the cell's
# <script> text lands in textContent): simple BX.adminMenu.xxx(...) calls
# without nested parens. Calls WITH nested parens (registerItem({...}))
# are handled by the ']);' cut in norm_label below.
_ADMIN_MENU_CALL_RE = re.compile(r"BX\.adminMenu\.\w+\s*\([^()]*\)\s*;?")
# Generic content-image fallback heuristic: an <img> URL that does NOT
# match this pattern is treated as page content (not site chrome).
_GENERIC_IMAGE_EXCLUDE_RE = re.compile(
    r"(?i)(logo|icon|sprite|\.svg(\?|$)|pixel|loader|banner|avatar)")
# Page-digest chrome strippers (generic only — standard tag names plus
# class/id hints, no site-specific selectors). Limits, by design: stdlib
# regexes, no DOM parser, so nested same-tag chrome can leak remnants
# into the digest; the compose prompt tells the agent the digest may
# contain nav remnants and to judge context.
_DIGEST_STRIP_SUBTREE_RE = re.compile(
    r"<(script|style|noscript)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL)
_DIGEST_CHROME_TAG_RE = re.compile(
    r"<(header|footer|nav|aside)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL)
_DIGEST_CHROME_ATTR_RE = re.compile(
    r"<([A-Za-z][A-Za-z0-9]*)\b[^>]*\b(?:class|id)\s*=\s*"
    r"(?P<q>[\"'])[^\"']*(?:breadcrumb|menu|footer|header|sidebar)"
    r"[^\"']*(?P=q)[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL)
_DIGEST_BLOCK_CLOSE_RE = re.compile(
    r"</(?:p|div|section|article|h[1-6]|li|tr|td|th|ul|ol|table)\s*>",
    flags=re.IGNORECASE)
# Page-digest boilerplate cleanup: after tag-stripping, whole collapsed
# lines matching these junk patterns are dropped (case-insensitive).
# _DIGEST_JUNK_SUBSTRINGS are plain substrings (cart/cookie/subscribe
# chrome, phone-label lines). The login/register link ("Вход /
# Регистрация", spacing varies) is matched as a COMBINED check — a lone
# "вход" is NOT junk (it can sit inside product text). Lonely
# phone-number lines (_DIGEST_PHONE_LINE_RE) are dropped.
# _DIGEST_JUNK_SHORT_WORDS (stems) drop only STANDALONE SHORT menu lines
# of at most _DIGEST_JUNK_SHORT_MAX_WORDS words ("Каталог", "Оплата и
# доставка") — the word-count guard keeps long product sentences intact
# (a "Доставка по РФ ..." sentence from product text is longer and
# survives).
_DIGEST_JUNK_SUBSTRINGS = (
    "корзин",
    "cookies",
    "мы используем cookie",
    "подписаться",
    "телефон:",
)
_DIGEST_PHONE_LINE_RE = re.compile(r"^[\d\s()+-]{7,}$")
_DIGEST_JUNK_SHORT_WORDS = ("каталог", "оплат", "достав")
_DIGEST_JUNK_SHORT_MAX_WORDS = 3


def _digest_line_is_junk(line):
    """True when a collapsed digest line is site boilerplate, not text."""
    folded = line.casefold()
    for junk in _DIGEST_JUNK_SUBSTRINGS:
        if junk in folded:
            return True
    if "вход" in folded and "регистрац" in folded:
        return True
    if _DIGEST_PHONE_LINE_RE.match(folded):
        return True
    words = folded.split()
    if 0 < len(words) <= _DIGEST_JUNK_SHORT_MAX_WORDS:
        for stem in _DIGEST_JUNK_SHORT_WORDS:
            if stem in folded:
                return True
    return False


def snapshot_code(field_id):
    """Canonical contract code for a snapshot field_id.

    PROP[32][304065:32] -> PROP[32]; PROP[33][] -> PROP[33];
    PROP_468__304065_468__VALUE__TEXT_ -> PROP[468];
    DETAIL_TEXT / IPROPERTY_TEMPLATES[...] -> unchanged (the contract
    uses these ids verbatim).
    """
    if not isinstance(field_id, str) or not field_id:
        return ""
    match = _PROP_NUM_RE.match(field_id)
    if match:
        return "PROP[%s]" % match.group(1)
    match = _MANGLED_PROP_RE.match(field_id)
    if match:
        return "PROP[%s]" % match.group(1)
    return field_id


def norm_label(text):
    """Normalize a field label for contract comparison.

    Casefolds, unifies whitespace, drops the BX.hint_replace(...) JS
    prefix real-card labels carry (the human label follows the last
    ');'), drops leaked BX.adminMenu... script runs the same way (the
    human label follows the last ']);'), strips trailing ':'/'*',
    then trailing parenthesized units ('Диаметр (мм)' -> 'диаметр').
    """
    text = str(text or "")
    if "BX.adminMenu" in text:
        text = _ADMIN_MENU_CALL_RE.sub(" ", text)
        cut = text.rfind("]);")
        if cut >= 0:
            text = text[cut + 3:]
        if "BX.adminMenu" in text:
            # Nested-paren leftovers the regex could not balance: drop
            # through the last statement terminator.
            cut = text.rfind(";")
            if cut >= 0:
                text = text[cut + 1:]
        text = text.lstrip(" ;,")
    if "BX.hint_replace" in text:
        cut = text.rfind(");")
        if cut >= 0:
            text = text[cut + 2:]
    text = " ".join(text.casefold().split()).strip().rstrip(":*").strip()
    text = _PAREN_SUFFIX_RE.sub("", text).strip().rstrip(":*").strip()
    return " ".join(text.split())


def _contract_sets(profile):
    """(codes, normalized-labels) from a category profile contract."""
    codes, labels = set(), set()
    if not isinstance(profile, dict):
        return codes, labels
    catalog = []
    for key in ("fields", "extra_fields"):
        items = profile.get(key, [])
        if isinstance(items, list):
            catalog.extend(items)
    for entry in catalog:
        if not isinstance(entry, dict):
            continue
        code = snapshot_code(entry.get("code", ""))
        if code:
            codes.add(code)
        name = norm_label(entry.get("name") or entry.get("label", ""))
        if name:
            labels.add(name)
    return codes, labels


def profile_excerpt(profile):
    """Compact field contract for the prompt (examples truncated)."""
    excerpt = []
    if not isinstance(profile, dict):
        return excerpt
    catalog = []
    for key in ("fields", "extra_fields"):
        items = profile.get(key, [])
        if isinstance(items, list):
            catalog.extend(items)
    for field in catalog:
        if not isinstance(field, dict):
            continue
        examples = field.get("examples", [])
        if not isinstance(examples, list):
            examples = [examples]
        excerpt.append({
            "name": field.get("name") or field.get("label", ""),
            "code": field.get("code", ""),
            "value_type": field.get("value_type", ""),
            "absent": bool(field.get("absent_for_category", False)),
            "examples": [str(e)[:120] for e in examples[:3]
                         if str(e).strip()],
        })
    return excerpt


def _batch_card_entry(item, profile, category):
    """One per-card batch entry; owner URLs ride along only when present.

    Absent/empty owner_source_urls leaves the entry exactly as before
    ({request_id, card_id, identity, fields}) so old snapshots behave
    identically; a non-empty list adds `owner_source_urls` plus the
    English `owner_reference` prompt line for the draft agent (capped
    at 5 for plain-compose cards, 12 otherwise). A card flagged
    owner_compose_parent gains `"compose_parent": true`, a card flagged
    owner_compose_plain gains `"compose_mode": "plain"` (the
    batch-level parent_composer_instruction carries the method block
    for both, incl. the PLAIN-COMPOSE variant) plus `attached_files`
    ({manifest, pages:[{url, digest_file, image_files}],
    unique_images:[{file, pages:[idx, ...]}]}) when the host-side fetch
    stage produced files for it (absent otherwise — the entry shape
    stays byte-identical then) plus `exemplar_file` (the durable
    description exemplar for the resolved category, attached as a
    separate --file — never added to the manifest pages list; absent
    when the exemplar dir holds no match). The full page HTMLs are NOT
    listed here (kept on disk for diagnosis only, never attached — see
    compose_attachment_files).
    """
    payload = item.get("payload", {}) if isinstance(item, dict) else {}
    entry = {
        "request_id": item["request_id"],
        "card_id": payload.get("card_id"),
        "identity": identity_of(payload),
        "fields": batch_fields(payload, profile, category or CATEGORY),
    }
    owner_urls = owner_urls_for(payload)
    if owner_urls:
        entry["owner_source_urls"] = owner_urls
        entry["owner_reference"] = owner_reference_line(owner_urls)
    if is_compose_parent(payload):
        entry["compose_parent"] = True
        parent_name = identity_of(payload).get("name") \
            if isinstance(payload, dict) else None
        exemplar = compose_exemplar_path(category or CATEGORY,
                                         parent_name)
        if exemplar:
            print("executor: compose card %s exemplar %s"
                  % (entry.get("card_id"), exemplar), flush=True)
            entry["exemplar_file"] = exemplar
        else:
            print("executor: compose card %s no exemplar "
                  "(no matching file)" % (entry.get("card_id"),),
                  flush=True)
    elif is_compose_plain(payload):
        entry["compose_mode"] = "plain"
        parent_name = identity_of(payload).get("name") \
            if isinstance(payload, dict) else None
        exemplar = compose_exemplar_path(category or CATEGORY,
                                         parent_name)
        if exemplar:
            print("executor: compose card %s exemplar %s"
                  % (entry.get("card_id"), exemplar), flush=True)
            entry["exemplar_file"] = exemplar
        else:
            print("executor: compose card %s no exemplar "
                  "(no matching file)" % (entry.get("card_id"),),
                  flush=True)
    attached = item.get("compose_attachments") \
        if isinstance(item, dict) else None
    if isinstance(attached, dict):
        files = {"manifest": attached.get("manifest"), "pages": [],
                 "unique_images": []}
        for page in attached.get("pages", []) or []:
            if isinstance(page, dict):
                files["pages"].append({
                    "url": page.get("url"),
                    "digest_file": page.get("digest_file"),
                    "image_files": list(page.get("image_files", []) or []),
                })
        for uniq in attached.get("unique_images", []) or []:
            if isinstance(uniq, dict) and uniq.get("file"):
                files["unique_images"].append({
                    "file": uniq.get("file"),
                    "pages": list(uniq.get("pages", []) or []),
                })
        if files["manifest"] or files["unique_images"] or any(
                page["digest_file"] or page["image_files"]
                for page in files["pages"]):
            entry["attached_files"] = files
    series = item.get("series") if isinstance(item, dict) else None
    if isinstance(series, dict) and series:
        entry["series"] = series
        entry["series_instruction"] = series_instruction_line(
            series.get("parent_id"))
    return entry


def build_batch_file(batch, profile, dest_path, category=None):
    doc = {
        "category": category or CATEGORY,
        "profile_contract": profile_excerpt(profile),
        "locked_note": ("DO-NOT-PROPOSE: NAME, CODE, article / barcode / "
                        "stock fields. They appear under identity for "
                        "search context only."),
        "batch": [_batch_card_entry(item, profile, category)
                  for item in batch],
    }
    if any(isinstance(entry, dict)
           and (entry.get("compose_parent")
                or entry.get("compose_mode") == "plain")
           for entry in doc["batch"]):
        doc["parent_composer_instruction"] = parent_composer_instruction(
            catalog_pdf_path())
    with open(dest_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    kept = [len(entry["fields"]) for entry in doc["batch"]]
    print("batch file %s: %d cards, kept fields per card %s, %d bytes"
          % (dest_path, len(doc["batch"]), kept,
             os.path.getsize(dest_path)), flush=True)
    return dest_path


# ---- Server-side series fill (modifications by analogy) ----
#
# Pairing reads PROP[14]/PROP[256] from the RAW payload fields (they are
# dropped from the agent batch by contract filtering, so batch_fields
# output never carries them). Parent snapshots store SERIES CONTEXT
# (size table + children); the first child snapshot becomes the
# REFERENCE sample (stored, marked done, no agent run); later children
# are FILL TARGETS (series block injected into the batch).

def _raw_prop_entries(payload, prop_code):
    """Raw snapshot field entries for one canonical PROP code."""
    entries = []
    fields = payload.get("fields", []) if isinstance(payload, dict) else []
    for field in fields:
        if not isinstance(field, dict):
            continue
        if snapshot_code(field.get("field_id")) == prop_code:
            entries.append(field)
    return entries


def series_child_ids(payload):
    """All linked child ids from the raw PROP[256] carrier values."""
    ids = []
    for field in _raw_prop_entries(payload, SERIES_PARENT_PROP):
        for child_id in extract_child_ids(field.get("value")):
            if child_id not in ids:
                ids.append(child_id)
    return ids


def series_parent_id(payload):
    """Parent id from the raw PROP[14] carrier values (first id wins)."""
    for field in _raw_prop_entries(payload, SERIES_PARENT_LINK_PROP):
        ids = extract_child_ids(field.get("value"))
        if ids:
            return ids[0]
    return None


def series_detail_html(payload):
    """Current DETAIL_TEXT value from the raw payload fields."""
    for field in _raw_prop_entries(payload, "DETAIL_TEXT"):
        value = field.get("value")
        if isinstance(value, str) and value.strip():
            return value
    return ""


def series_state_path(parent_id):
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", str(parent_id or "")).strip("_")
    return os.path.join(SERIES_DIR, (safe or "unknown") + ".json")


def load_series_state(parent_id):
    try:
        data = load_json_file(series_state_path(parent_id))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def load_all_series_states():
    """Every stored series context, keyed by parent_id."""
    states = {}
    try:
        names = sorted(os.listdir(SERIES_DIR))
    except OSError:
        return states
    for name in names:
        if not name.endswith(".json") or name.startswith(".tmp-"):
            continue
        try:
            data = load_json_file(os.path.join(SERIES_DIR, name))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("parent_id"):
            states[str(data["parent_id"])] = data
    return states


def _split_display_names(display):
    """Child names from a carrier span text (comma/semicolon/newlines)."""
    if not isinstance(display, str) or not display.strip():
        return []
    return [part.strip() for part in re.split(r"[\n;,]+", display)
            if part.strip()]


def store_parent_series(payload, request_id):
    """Persist SERIES CONTEXT from a parent snapshot.

    Returns the state dict, or None when this payload is not a usable
    parent (fewer than 2 child ids, or no size table in DETAIL_TEXT).
    A previously stored reference sample survives a parent re-send.
    """
    child_ids = series_child_ids(payload)
    if len(child_ids) < 2:
        return None
    card_id = str(payload.get("card_id") or "") \
        if isinstance(payload, dict) else ""
    tables = parse_html_tables(series_detail_html(payload),
                               max_tables=SERIES_MAX_TABLES,
                               max_rows=SERIES_MAX_ROWS,
                               max_cells=SERIES_MAX_ROW_CELLS,
                               max_cell_chars=SERIES_MAX_CELL_CHARS)
    table = pick_largest_table(tables, min_rows=SERIES_MIN_ROWS)
    if table is None:
        print("executor: series parent %s has %d children but no size "
              "table (>= %d rows) in DETAIL_TEXT"
              % (card_id, len(child_ids), SERIES_MIN_ROWS), flush=True)
        return None
    names = []
    for field in _raw_prop_entries(payload, SERIES_PARENT_PROP):
        names.extend(_split_display_names(field.get("display_value")))
    children = []
    for index, child_id in enumerate(child_ids):
        name = None
        if len(names) == len(child_ids) and index < len(names):
            name = names[index]
        children.append({"id": child_id, "name": name})
    key_col = detect_key_column(table)
    previous = load_series_state(card_id)
    state = {
        "parent_id": card_id,
        "parent_name": identity_of(payload).get("name"),
        "table": table,
        "key_col": key_col,
        "children": children,
        "source_request_id": request_id,
        "saved_at": utcnow_iso(),
    }
    if isinstance(previous, dict) \
            and isinstance(previous.get("reference"), dict):
        state["reference"] = previous["reference"]
    os.makedirs(SERIES_DIR, exist_ok=True)
    write_json_file(series_state_path(card_id), state)
    print("executor: series context stored for parent %s "
          "(%d table rows, key col %d, %d children)"
          % (card_id, len(table["rows"]), key_col, len(children)),
          flush=True)
    return state


def store_series_reference(state, payload, request_id, profile, category):
    """Classify this child as the REFERENCE sample (no agent run).

    Stores its verbatim batch field list + identity into the series
    file, then marks the request done WITHOUT any `opencode run`
    invocation (status result stays null — a reference card
    deliberately gets no result file).
    """
    fields = batch_fields(payload, profile, category or CATEGORY)
    state["reference"] = {
        "request_id": request_id,
        "card_id": payload.get("card_id"),
        "identity": identity_of(payload),
        "fields": fields,
        "saved_at": utcnow_iso(),
    }
    write_json_file(series_state_path(state["parent_id"]), state)
    prior = read_status(request_id)
    try:
        attempts = int(prior.get("attempts", 0))
    except (TypeError, ValueError):
        attempts = 0
    write_json_file(status_path(request_id), {
        "request_id": request_id,
        "state": "done",
        "attempts": attempts,
        "invocations": 0,
        "result": None,
        "error": None,
        "note": "series reference stored; no draft needed",
        "updated_at": utcnow_iso(),
    })
    print("executor: %s reference stored for series parent %s "
          "(no agent run)" % (request_id, state["parent_id"]), flush=True)
    return state


def _payload_codes(payload):
    """Normalized code-like values carried by this card's own fields."""
    codes = []
    fields = payload.get("fields", []) if isinstance(payload, dict) else []
    for field in fields:
        if not isinstance(field, dict):
            continue
        value = field.get("value")
        if isinstance(value, bool) or value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if "артикул" in str(field.get("label", "")).casefold():
            for token in re.split(r"[\s,;]+", text):
                norm = normalize_code(token)
                if norm and is_code_like(token) and norm not in codes:
                    codes.append(norm)
        elif is_code_like(text):
            norm = normalize_code(text)
            if norm not in codes:
                codes.append(norm)
    return codes


def match_series_row(state, payload):
    """Match this card to a parent-table row index, or None.

    (1) index of this card_id in the stored children ID list;
    (2) digit-carrying name-token match into the row cells;
    (3) article/code match against the key column.
    """
    table = state.get("table") if isinstance(state, dict) else None
    rows = table.get("rows") if isinstance(table, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    card_id = str(payload.get("card_id") or "") \
        if isinstance(payload, dict) else ""
    children = state.get("children") if isinstance(state, dict) else None
    if not isinstance(children, list):
        children = []
    ids = [str(child.get("id")) for child in children
           if isinstance(child, dict)]
    if card_id and card_id in ids:
        index = ids.index(card_id)
        if index < len(rows):
            return index
    child_name = None
    for child in children:
        if isinstance(child, dict) and str(child.get("id")) == card_id:
            child_name = child.get("name")
            break
    if isinstance(child_name, str) and child_name.strip():
        tokens = [token for token in re.split(r"\s+", child_name.strip())
                  if len(token) >= 3
                  and any(char.isdigit() for char in token)]
        blobs = [" ".join(cell for cell in row).casefold()
                 for row in rows if isinstance(row, list)]
        for token in tokens:
            needle = token.casefold()
            for index, blob in enumerate(blobs):
                if needle and needle in blob:
                    return index
    try:
        key_col = int(state.get("key_col", 0))
    except (TypeError, ValueError):
        key_col = 0
    codes = _payload_codes(payload)
    if codes:
        for index, row in enumerate(rows):
            if not isinstance(row, list) or key_col >= len(row):
                continue
            if normalize_code(row[key_col]) in codes:
                return index
    return None


def reference_excerpt(state):
    """Small reference sample for the prompt: NAME + DETAIL_TEXT + props."""
    ref = state.get("reference") if isinstance(state, dict) else None
    if not isinstance(ref, dict):
        return {}
    excerpt = {}
    identity = ref.get("identity")
    if not isinstance(identity, dict):
        identity = {}
    if identity.get("name"):
        excerpt["NAME"] = str(identity["name"])[:500]
    if identity.get("article"):
        excerpt["article"] = str(identity["article"])[:120]
    props = {}
    fields = ref.get("fields")
    if not isinstance(fields, list):
        fields = []
    for entry in fields:
        if not isinstance(entry, dict):
            continue
        field_id = str(entry.get("field_id") or "")
        value = entry.get("value")
        if isinstance(value, bool) or value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if field_id == "DETAIL_TEXT":
            excerpt["DETAIL_TEXT"] = text[:SERIES_MAX_DETAIL_CHARS]
            continue
        if not field_id.startswith("PROP["):
            continue
        if text in props.values():
            continue
        props[field_id] = text[:SERIES_MAX_REF_PROP_CHARS]
        if len(props) >= SERIES_MAX_REF_PROPS:
            break
    if props:
        excerpt["props"] = props
    return excerpt


def series_instruction_line(parent_id):
    """English prompt line pointing the draft agent at the series block."""
    return ("Series context: this card is a modification of parent %s. "
            "Fill it BY ANALOGY with the reference card (see the series "
            "block): swap in this card's matched row values, copy "
            "variant-independent fields from the reference. Values taken "
            "from the owner's table/reference need no source_url "
            "(stamped series_transferred); anything not derivable gets "
            "needs_manual_review=true." % (parent_id,))


def _row_as_dict(headers, row):
    width = max(len(headers), len(row) if isinstance(row, list) else 0)
    record = {}
    for index in range(width):
        key = headers[index] if index < len(headers) \
            else "col%d" % index
        record[key] = row[index] \
            if isinstance(row, list) and index < len(row) else ""
    return record


def build_series_block(state, payload):
    """Per-card series context injected into the agent batch entry.

    Small by design: the matched row + headers travel always; the full
    table ONLY when no row matched.
    """
    table = state.get("table") if isinstance(state, dict) else None
    if not isinstance(table, dict):
        table = {}
    headers = list(table.get("headers") or [])
    rows = list(table.get("rows") or [])
    try:
        key_col = int(state.get("key_col", 0))
    except (TypeError, ValueError):
        key_col = 0
    if key_col < 0 or (headers and key_col >= len(headers)):
        key_col = 0
    matched = match_series_row(state, payload)
    block = {
        "parent_id": state.get("parent_id"),
        "all_headers": headers,
        "key_col": key_col,
        "key_col_label": headers[key_col]
        if 0 <= key_col < len(headers) else "",
        "matched_row_index": matched,
        "reference": reference_excerpt(state),
    }
    if matched is not None and 0 <= matched < len(rows):
        block["matched_row"] = _row_as_dict(headers, rows[matched])
    else:
        block["matched_row"] = None
        block["table"] = [_row_as_dict(headers, row) for row in rows]
    return block


def _has_proposal_value(value):
    """Non-empty agent value (mirrors the validator's empty-value drop)."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return len(value) > 0
    return True


def compose_attachment_files(doc):
    """Existing --file paths from a batch doc's attached_files blocks.

    Collects the manifest + page DIGESTS (.txt) + images of every
    compose entry in order, plus each compose entry's `exemplar_file`
    (the durable parent-description exemplar — a separate --file, never
    part of the manifest pages list); the full page HTMLs are NEVER
    attached (kept on disk for diagnosis — attaching six full ~643KB
    pages blew the model's 983616-char input limit). Images travel ONE
    --file per UNIQUE image: entries carrying `unique_images` attach
    each unique file once (per-page image_files may reference the same
    shared path); entries without it fall back to the per-page lists
    (still path-deduped). Input-budget note:
    6 x 20KB digests + batch ~= 140KB chars — far below that limit;
    catalog images ride as vision tokens separately, not prompt chars.
    Missing files (failed saves, cleaned dirs) are skipped so a partial
    fetch never breaks the agent invocation.
    """
    files = []
    batch = doc.get("batch", []) if isinstance(doc, dict) else []
    for entry in batch:
        if not isinstance(entry, dict):
            continue
        attached = entry.get("attached_files")
        if not isinstance(attached, dict):
            attached = {}
        candidates = []
        if attached.get("manifest"):
            candidates.append(attached["manifest"])
        for page in attached.get("pages", []) or []:
            if not isinstance(page, dict):
                continue
            if page.get("digest_file"):
                candidates.append(page["digest_file"])
        unique = [uniq for uniq in attached.get("unique_images", []) or []
                  if isinstance(uniq, dict) and uniq.get("file")]
        if unique:
            for uniq in unique:
                candidates.append(uniq["file"])
        else:
            for page in attached.get("pages", []) or []:
                if not isinstance(page, dict):
                    continue
                for image in page.get("image_files", []) or []:
                    candidates.append(image)
        if entry.get("exemplar_file"):
            candidates.append(entry["exemplar_file"])
        for path in candidates:
            if isinstance(path, str) and path \
                    and path not in files and os.path.isfile(path):
                files.append(path)
    return files
    return files


def batch_has_compose(doc):
    """True when any batch entry is a compose card (parent or plain)."""
    batch = doc.get("batch", []) if isinstance(doc, dict) else []
    return any(isinstance(entry, dict)
               and (entry.get("compose_parent")
                    or entry.get("compose_mode") == "plain")
               for entry in batch)


def default_runner(prompt_file):
    """Invoke `opencode run` on the batch file; return (ok, stdout, err).

    cwd is pinned to the repo root so the project-level agent
    (.opencode/agents/<FILLDRAFT_AGENT>.md) always resolves, no matter
    where the executor process was launched from. Compose batches ride
    with their attached manifest/digest/image files (--file flags read
    back from the batch doc) and a larger timeout.
    """
    try:
        with open(prompt_file, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {}
    timeout = (OPENCODE_COMPOSE_TIMEOUT_S if batch_has_compose(doc)
               else OPENCODE_TIMEOUT_S)
    cmd = [OPENCODE_BIN, "run", "--agent", FILLDRAFT_AGENT]
    if MODEL:
        cmd += ["--model", MODEL]
    for path in compose_attachment_files(doc):
        cmd += ["--file", path]
    cmd += ["--file", prompt_file, BATCH_INSTRUCTION]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, cwd=REPO_ROOT)
    except subprocess.TimeoutExpired as exc:
        return False, "", "timeout after %ss: %s" % (timeout, exc)
    except OSError as exc:
        return False, "", "cannot start opencode: %s" % exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        return False, proc.stdout or "", "exit %s: %s" % (proc.returncode, tail)
    return True, proc.stdout or "", ""


def compose_prompt_fingerprint(prompt_path=None):
    """sha256 hex of the filldraft prompt file, or None when unreadable.

    A prompt change invalidates the compose re-send cache: stored
    results carry their prompt's fingerprint ("prompt_fingerprint") and
    revalidate_compose_from_cache serves them only on an exact match.
    """
    target = prompt_path or COMPOSE_PROMPT_PATH
    try:
        with open(target, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


# Empty centered drawing placeholder the owner requires immediately before
# the size table in compose_parent DETAIL_TEXT (she pastes the product
# drawing there). Injected deterministically post-validation so the agent
# cannot drop it again; the filldraft prompt rule stays as documentation.
DRAWING_PLACEHOLDER = '<p style="text-align: center;"></p>'
# An empty centered <p> (style attr with text-align:center, empty body),
# allowing small whitespace differences (spacing around the colon, quote
# style, trailing semicolon, whitespace-only body).
_EMPTY_CENTERED_P_RE = re.compile(
    r"<p\b[^>]*style\s*=\s*[\"'][^\"']*text-align\s*:\s*center[^\"']*"
    r"[\"'][^>]*>\s*</p\s*>\s*$",
    flags=re.IGNORECASE | re.DOTALL)
_TABLE_OPEN_RE = re.compile(r"<table\b", flags=re.IGNORECASE)
_TABLE_CLOSE_RE = re.compile(r"</table\s*>", flags=re.IGNORECASE)
_TR_OPEN_RE = re.compile(r"<tr\b", flags=re.IGNORECASE)


def compose_table_data_rows(detail_html):
    """Data-row count of the compose's main table (first <table>).

    Counts <tr> openings minus one header row (the compose spec always
    carries a <th> header row); a missing table or a header-only table
    counts as 0 rows. Non-string input counts as 0. Pure predicate —
    never raises, never logs.
    """
    if not isinstance(detail_html, str) or not detail_html:
        return 0
    match = _TABLE_OPEN_RE.search(detail_html)
    if match is None:
        return 0
    close = _TABLE_CLOSE_RE.search(detail_html, match.start())
    table = detail_html[match.start():close.end()] \
        if close is not None else detail_html[match.start():]
    tr_count = len(_TR_OPEN_RE.findall(table))
    if tr_count <= 0:
        return 0
    return max(0, tr_count - 1)


def inject_drawing_placeholder(detail_html):
    """Insert the drawing placeholder right before the first <table.

    Pure string op, idempotent: no <table> -> unchanged; an empty
    centered <p> already immediately before the first <table> (only
    whitespace between </p> and <table>, small attribute/body
    whitespace differences tolerated) -> unchanged; otherwise the
    exact DRAWING_PLACEHOLDER is inserted before the first <table
    occurrence. An «Размеры» h2 (or anything else) between the intro
    and the table is left alone — the placeholder always lands
    immediately before the table itself.
    """
    if not isinstance(detail_html, str):
        return detail_html
    match = _TABLE_OPEN_RE.search(detail_html)
    if match is None:
        return detail_html
    if _EMPTY_CENTERED_P_RE.search(detail_html[:match.start()]):
        return detail_html
    return (detail_html[:match.start()] + DRAWING_PLACEHOLDER
            + detail_html[match.start():])


def apply_drawing_placeholder(items):
    """Inject the drawing placeholder into DETAIL_TEXT items, in place.

    Operates on one validated item list (the served fill_plan items);
    returns the same list for call-chaining. Non-DETAIL_TEXT entries,
    missing/non-string values and values without a table are untouched.
    """
    if not isinstance(items, list):
        return items
    for entry in items:
        if not isinstance(entry, dict):
            continue
        if entry.get("field_id") != "DETAIL_TEXT":
            continue
        value = entry.get("value")
        if isinstance(value, str) and value:
            entry["value"] = inject_drawing_placeholder(value)
    return items


# Owner-standard plate-exclusion marked note (series-neutral template
# boilerplate, exempt from the paraphrase rule — same standing as the
# DRAWING_PLACEHOLDER above). It is the REQUIRED standalone block after
# the intro <p>s and before the first <h2> (the exemplar position).
# NOTE (replan vs the task letter, documented): the task assumes the
# turning-tools exemplar's marked block IS this plate sentence, but the
# committed exemplar's marked block is series-specific instead
# ("Данная линейка представлена строго в правом конструктивном
# исполнении (R)…" — false for left-hand series such as SVQCL), while
# its plate wording sits in an UNMARKED paragraph. Verbatim-injecting
# the exemplar's marked block would therefore plant a false handedness
# claim into other series. So the post-process ensures the PLATE note:
# the exemplar's own marked block when it carries the plate sentence
# (verbatim — this also tracks a future exemplar refresh automatically),
# else this house-standard sentence (never a series-specific claim).
MARKED_PLATE_NOTE_HTML = (
    '<p style="text-align: justify;" class="marked">'
    "Сменные твердосплавные пластины (СМП) в комплект поставки "
    "не входят и подбираются отдельно в соответствии с "
    "обрабатываемым материалом, геометрией стружколома и режимами "
    "резания.</p>"
)
# Canon core of the plate sentence: a marked block counts as "the plate
# note" when its stripped text carries both halves (whitespace- and
# case-tolerant).
_MARKED_PLATE_CORE_RES = (
    re.compile(r"комплект\w*\s+поставк\w*\s+не\s+вход\w+",
               flags=re.IGNORECASE),
    re.compile(r"подбира\w+\s+отдельно", flags=re.IGNORECASE),
)
_MARKED_P_RE = re.compile(
    r"<p\b[^>]*\bclass\s*=\s*[\"'][^\"']*\bmarked\b[^\"']*[\"'][^>]*>"
    r".*?</p\s*>",
    flags=re.IGNORECASE | re.DOTALL)
_H2_OPEN_RE = re.compile(r"<h2\b", flags=re.IGNORECASE)
_P_CLOSE_RE = re.compile(r"</p\s*>", flags=re.IGNORECASE)


def _canon_text(html_text):
    """Whitespace/case-folded plain text of an HTML fragment."""
    text = re.sub(r"<[^>]+>", " ", html_text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def extract_marked_blocks(exemplar_html):
    """Verbatim <p ... class="marked" ...>...</p> blocks, in order."""
    if not isinstance(exemplar_html, str) or not exemplar_html:
        return []
    return _MARKED_P_RE.findall(exemplar_html)


def _is_plate_note_block(marked_html):
    """True when a marked block carries the plate-exclusion sentence."""
    text = _canon_text(marked_html)
    return all(expr.search(text) for expr in _MARKED_PLATE_CORE_RES)


def required_marked_note(category=None, parent_name=None):
    """The marked block the compose post-process must ensure, or None.

    Turning-tools ONLY (owner decision 2026-11-17): reads the
    category exemplar via compose_exemplar_path (execution-aware:
    the parent name picks the R/L file): its own plate marked
    block wins when present (verbatim); else the house-standard
    MARKED_PLATE_NOTE_HTML. Every other category returns None --
    the AGENT authors the category-appropriate marked note there
    (the validator checks its presence for every category), and no
    deterministic injection applies. No exemplar file (or an
    unreadable one, or one with NO marked block at all) means None:
    skip silently, never invent.
    """
    if (category or CATEGORY) != "turning-tools":
        return None
    path = compose_exemplar_path(category or CATEGORY, parent_name)
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            exemplar_html = f.read()
    except OSError:
        return None
    marked = extract_marked_blocks(exemplar_html)
    if not marked:
        return None
    for block in marked:
        if _is_plate_note_block(block):
            return block
    return MARKED_PLATE_NOTE_HTML


def ensure_marked_note(detail_html, category=None, parent_name=None):
    """Insert the required marked note at the exemplar position.

    Pure string op, idempotent: non-string values pass through; when
    the composed DETAIL_TEXT already contains the required block's text
    (whitespace-tolerant — covers verbatim copies with different
    newlines) it is returned unchanged; otherwise the required block is
    inserted AFTER the last intro </p> and BEFORE the first <h2>. No
    <h2> (degenerate compose) falls back to before the first <table>,
    else the block is appended. A folded paraphrase inside an intro
    paragraph does NOT count as present — the owner requires the
    standalone verbatim block even then.
    """
    if not isinstance(detail_html, str) or not detail_html:
        return detail_html
    required = required_marked_note(category, parent_name)
    if not required:
        return detail_html
    if _canon_text(required) in _canon_text(detail_html):
        return detail_html
    anchor = _H2_OPEN_RE.search(detail_html)
    if anchor is not None:
        closes = list(_P_CLOSE_RE.finditer(detail_html, 0, anchor.start()))
        if closes:
            pos = closes[-1].end()
            return detail_html[:pos] + required + detail_html[pos:]
        return detail_html[:anchor.start()] + required \
            + detail_html[anchor.start():]
    table = _TABLE_OPEN_RE.search(detail_html)
    if table is not None:
        return detail_html[:table.start()] + required \
            + detail_html[table.start():]
    return detail_html + required


# Owner-standard plain table cells (owner decision 2026-11-20): the
# sizes/characteristics tables inside composed DETAIL_TEXT must use PLAIN
# <td> cells — the model copies the source/exemplar centered-cell
# formatting (text-align:center styles, align="center" attrs) otherwise.
# strip_table_cell_centering removes those two centering forms from
# <td>/<th> opening tags INSIDE <table> subtrees only (table regions are
# depth-scanned, so nested tables are covered; an unclosed <table> runs
# to the end). Alignment OUTSIDE tables is never touched — the centered
# drawing-placeholder <p> and centered <h2> styles stay byte-identical.
# Deterministic + idempotent; wired into apply_compose_post_process
# (fresh compose + cache-revalidate paths share that point).
_TABLE_TAG_RE = re.compile(r"<table\b[^>]*>|</table\s*>",
                            flags=re.IGNORECASE)
_TABLE_CELL_OPEN_RE = re.compile(r"<(td|th)\b[^>]*>", flags=re.IGNORECASE)
# One whitespace before "align" keeps valign="..." safe; the lookahead
# keeps align="centered" (quoted forms are exactly delimited).
_CENTER_ALIGN_ATTR_RE = re.compile(
    r"""\salign\s*=\s*("center"|'center'|center(?=[\s>]))""",
    flags=re.IGNORECASE)
_STYLE_ATTR_RE = re.compile(
    r"""(\sstyle\s*=\s*)(?P<q>["'])(?P<body>.*?)(?P=q)""",
    flags=re.IGNORECASE | re.DOTALL)
_TEXT_ALIGN_CENTER_DECL_RE = re.compile(
    r"^\s*text-align\s*:\s*center\s*$", flags=re.IGNORECASE)


def _strip_center_from_cell_tag(cell_match):
    """One <td>/<th> opening tag minus centering (re.sub replacement).

    Takes the regex match of the cell opening tag (re.sub passes a
    Match, not a string) and returns the cleaned tag text.
    """
    tag = cell_match.group(0)
    tag = _CENTER_ALIGN_ATTR_RE.sub("", tag)

    def _style_repl(match):
        kept = []
        dropped = False
        for decl in match.group("body").split(";"):
            if not decl.strip():
                continue
            if _TEXT_ALIGN_CENTER_DECL_RE.match(decl):
                dropped = True
                continue
            kept.append(decl.strip())
        if not dropped:
            return match.group(0)
        if not kept:
            return ""
        return (match.group(1) + match.group("q") + ";".join(kept)
                + match.group("q"))

    return _STYLE_ATTR_RE.sub(_style_repl, tag)


def strip_table_cell_centering(detail_html):
    """Strip centering from table cells only (pure string op, idempotent).

    Non-string input passes through; input without a <table> is returned
    unchanged. Only <td>/<th> opening tags inside <table> subtrees lose
    their text-align:center declarations and align="center" attributes
    (other style declarations and attributes stay); every byte outside
    the table regions — including centered <p>/<h2> — is untouched.
    """
    if not isinstance(detail_html, str) or not detail_html:
        return detail_html
    regions = []
    depth = 0
    region_start = None
    for match in _TABLE_TAG_RE.finditer(detail_html):
        if match.group(0).startswith("</"):
            if depth > 0:
                depth -= 1
                if depth == 0 and region_start is not None:
                    regions.append((region_start, match.end()))
                    region_start = None
        else:
            if depth == 0:
                region_start = match.start()
            depth += 1
    if depth > 0 and region_start is not None:
        regions.append((region_start, len(detail_html)))
    if not regions:
        return detail_html
    parts = []
    pos = 0
    for start, end in regions:
        parts.append(detail_html[pos:start])
        parts.append(_TABLE_CELL_OPEN_RE.sub(
            _strip_center_from_cell_tag, detail_html[start:end]))
        pos = end
    parts.append(detail_html[pos:])
    return "".join(parts)


def apply_compose_post_process(items, category=None, parent_name=None):
    """All three deterministic compose DETAIL_TEXT fixes, in place, in order.

    Marked-note first, then the drawing placeholder (positions do not
    interact: the note lands after the intro <p>s, the placeholder
    immediately before the size table), then the table-cell centering
    strip (cells only — the centered drawing placeholder and centered
    <h2> styles stay). Operates on one validated item list (the served
    fill_plan items); returns the same list for call-chaining.
    Non-DETAIL_TEXT entries and missing/non-string values are untouched.
    The category threads through from the batch job so the exemplar
    lookup is category-resolved; the parent name threads through from
    the current request identity so the lookup is execution-aware
    (turning-tools R/L).
    """
    if not isinstance(items, list):
        return items
    for entry in items:
        if not isinstance(entry, dict):
            continue
        if entry.get("field_id") != "DETAIL_TEXT":
            continue
        value = entry.get("value")
        if isinstance(value, str) and value:
            value = ensure_marked_note(value, category, parent_name)
            value = inject_drawing_placeholder(value)
            entry["value"] = strip_table_cell_centering(value)
    return items


def mod_text_filename(category):
    """Docs file name for one compose category: mod-text-<slug>.html."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_",
                  str(category or "")).strip("_") or "unknown"
    return "mod-text-%s.html" % safe


# Synthetic test cards (Stage-4 convention 900101-900103, later 900300)
# must never overwrite the owner-facing mod-text artifact. Threshold is
# env-overridable, never hardcoded inline at the call sites.
SYNTHETIC_CARD_ID_MIN = int(os.environ.get("PIPELINE_SYNTHETIC_CARD_MIN",
                                           "900000"))


def is_synthetic_card_id(card_id):
    """True when card_id is a synthetic test card (integer >= threshold).

    Non-numeric ids (e.g. "nocard") are real by definition here and
    return False; unparseable input never raises.
    """
    try:
        return int(str(card_id).strip()) >= SYNTHETIC_CARD_ID_MIN
    except (TypeError, ValueError, AttributeError):
        return False


def extract_mod_text(raw_items):
    """Split the MOD_TEXT sentinel off the agent items (non-mutating).

    Returns (sentinel_value_or_None, rest_list): every item whose
    field_id is MOD_TEXT_FIELD_ID is excluded from the rest list (it is
    not a card field and must never reach the validator); the returned
    value is the first non-empty string value among them, or None when
    the agent emitted no usable sentinel. Non-list input passes through
    with a None value.
    """
    if not isinstance(raw_items, list):
        return None, raw_items
    sentinel = None
    rest = []
    for entry in raw_items:
        if isinstance(entry, dict) \
                and entry.get("field_id") == MOD_TEXT_FIELD_ID:
            if sentinel is None and isinstance(entry.get("value"), str) \
                    and entry["value"].strip():
                sentinel = entry["value"].strip()
            continue
        rest.append(entry)
    return sentinel, rest


def write_mod_text_file(category, value):
    """Write the MOD_TEXT paragraph to docs/mod-text-<category>.html.

    Minimal owner-facing HTML (charset utf-8, heading, the tagged
    paragraph as escaped copyable text, usage note). Overwrites on
    every call — the file always holds the LATEST compose's text.
    Never raises: an unwritable docs dir is a logged warning and
    returns None; otherwise returns the written path.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    tagged = value.strip()
    page = ("<!DOCTYPE html>\n"
            "<html lang=\"ru\">\n"
            "<head>\n"
            "<meta charset=\"utf-8\">\n"
            "<title>Готовый текст для модификаций</title>\n"
            "</head>\n"
            "<body>\n"
            "<h1>Готовый текст для модификаций</h1>\n"
            "<p>Файл перезаписывается при каждой новой компоновке — "
            "всегда текст последней компоновки.</p>\n"
            "\n"
            "<h2>Текст с тегом (для режима «Текст»)</h2>\n"
            "<pre><code>" + html.escape(tagged) + "</code></pre>\n"
            "\n"
            "<h2>Как использовать</h2>\n"
            "<ul>\n"
            "<li>Размер — от первой модификации серии; замените на размер "
            "вашей шаблонной модификации при вставке.</li>\n"
            "<li>Вставлять в «Полное описание» шаблонной модификации "
            "вместо нынешних абзацев (таблицу размеров ниже не "
            "трогать).</li>\n"
            "<li>Сохранить карточку → «Запомнить шаблон» → далее "
            "«Заполнить как модификацию» подставляет размер каждой "
            "модификации из её названия и обновляет таблицу.</li>\n"
            "</ul>\n"
            "</body>\n"
            "</html>\n")
    try:
        os.makedirs(DOCS_DIR, exist_ok=True)
        path = os.path.join(DOCS_DIR, mod_text_filename(category))
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
    except OSError as exc:
        print("executor: WARNING mod-text file unwritable: %s" % exc,
              flush=True)
        return None
    print("executor: mod-text written to %s" % path, flush=True)
    return path


def batch_temp_file():
    """A writable temp path for the batch prompt file.

    Prefers the shared /tmp/opencode dir when it exists AND is writable,
    otherwise falls back to the default temp dir.
    """
    shared = "/tmp/opencode"
    directory = None
    if os.path.isdir(shared) and os.access(shared, os.W_OK | os.X_OK):
        directory = shared
    fd, path = tempfile.mkstemp(prefix="fillbatch-", suffix=".json",
                                 dir=directory)
    os.close(fd)
    return path


def extract_result_object(text):
    """Parse the agent's JSON object (first '{' .. last '}')."""
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object found in agent output "
                         "(%d chars)" % len(text))
    return json.loads(text[start:end + 1])


def prepare_compose_attachments(batch):
    """Host-side fetch stage for compose cards in one batch.

    For every compose card (parent or plain) with owner URLs: fetch the
    pages + content images (fetch_compose_attachments) and stash the
    serializable {manifest, pages, work_dir} block on the item for the
    batch entry; returns {request_id: full manifest} for post-run
    cleanup. Never raises — a stage failure degrades to "no attached
    files" (the prompt keeps its inline-fetch fallback) and the run
    continues.
    """
    manifests = {}
    for item in batch:
        if not isinstance(item, dict):
            continue
        payload = item.get("payload", {})
        if not isinstance(payload, dict) or not is_compose_card(payload):
            continue
        urls = owner_urls_for(payload)
        if not urls:
            continue
        try:
            manifest = fetch_compose_attachments(
                urls, item.get("request_id", ""))
        except Exception as exc:
            manifest = {"request_id": item.get("request_id", ""),
                        "pages": [], "manifest": None, "work_dir": None,
                        "fetch_errors": ["stage failed: %s" % exc]}
        manifests[item["request_id"]] = manifest
        item["compose_attachments"] = {
            "manifest": manifest.get("manifest"),
            "pages": [{"url": page.get("url"),
                       "html_file": page.get("html_file"),
                       "digest_file": page.get("digest_file"),
                       "image_files": list(page.get("image_files", [])
                                           or [])}
                      for page in manifest.get("pages", []) or []
                      if isinstance(page, dict)],
            "unique_images": [
                {"file": uniq.get("file"),
                 "pages": list(uniq.get("pages", []) or [])}
                for uniq in manifest.get("unique_images", []) or []
                if isinstance(uniq, dict) and uniq.get("file")],
            "work_dir": manifest.get("work_dir"),
        }
    return manifests


def run_photos_stage(request_id, payload, category, manifest):
    """PHOTOS post-compose stage for one fresh compose card (fail-open).

    Produces ready-to-paste product photos under
    docs/photos/<card_id>/ (trimmed, tip rotated top-left) from the
    already-downloaded images + saved page HTMLs in the compose work
    dir. Any stage error only logs a WARNING — the compose result is
    already written and stays ok. Returns the photos summary dict.
    """
    card_id = payload.get("card_id") if isinstance(payload, dict) else None
    if _photos_process is None:
        print("executor: WARNING photos stage unavailable "
              "(photos module missing)", flush=True)
        return {"status": "unavailable", "card_id": card_id, "note":
                "photos module missing"}
    try:
        summary = _photos_process(
            card_id, manifest, DOCS_DIR, category,
            fetch_fn=fetch_url_bytes,
            extract_fn=extract_content_image_urls,
            ext_fn=image_extension)
    except Exception as exc:
        print("executor: WARNING photos stage failed for %s: %s: %s "
              "(compose result kept)"
              % (request_id, type(exc).__name__, exc), flush=True)
        return {"status": "error", "card_id": card_id,
                "note": "%s: %s" % (type(exc).__name__, exc)}
    status = summary.get("status")
    if status in ("ok", "skipped", "no-images"):
        print("executor: photos %s for %s (%s)"
              % (status, request_id, summary.get("note", "")), flush=True)
    else:
        print("executor: WARNING photos stage %s for %s: %s"
              % (status, request_id, summary.get("note", "")), flush=True)
    return summary


def compose_sanity_check(raw_items, require_table_block=True,
                         card_name=None):
    """Sanity verdict for one compose agent output (raw items list).

    Returns (complete, item_count, detail_len, missing_sections): INCOMPLETE
    when ANY of — mandatory <h2> blocks missing (rule-14
    _compose_missing_sections check of the fixed owner-spec blocks
    (intro naming the product, marked note, two list sections,
    sizes h2 + table; plain-compose cards pass
    require_table_block=False so the sizes block is not required),
    raw item count below
    COMPOSE_SANITY_MIN_ITEMS, or DETAIL_TEXT value shorter than
    COMPOSE_SANITY_MIN_DETAIL_CHARS. Parent-compose cards (the default
    require_table_block=True path) additionally need at least
    COMPOSE_SANITY_MIN_TABLE_ROWS data rows in the DETAIL_TEXT table
    (a parent with linked modifications is expected to yield >= 3
    rows; fewer means the agent dropped family variants). A
    missing/non-string DETAIL_TEXT
    counts as length 0 with every required section missing. Non-list
    input counts as 0 items. Pure predicate — never raises, never logs.
    """
    items = raw_items if isinstance(raw_items, list) else []
    detail_value = ""
    for entry in items:
        if isinstance(entry, dict) and entry.get("field_id") == "DETAIL_TEXT":
            value = entry.get("value")
            if isinstance(value, str):
                detail_value = value
            break
    detail_len = len(detail_value)
    missing = _compose_missing(detail_value, require_table_block,
                               card_name)
    if require_table_block:
        table_rows = compose_table_data_rows(detail_value)
        if table_rows < COMPOSE_SANITY_MIN_TABLE_ROWS:
            missing = list(missing) + [
                "compose table rows=%d (need >=%d)"
                % (table_rows, COMPOSE_SANITY_MIN_TABLE_ROWS)]
    complete = (not missing
                and len(items) >= COMPOSE_SANITY_MIN_ITEMS
                and detail_len >= COMPOSE_SANITY_MIN_DETAIL_CHARS)
    return complete, len(items), detail_len, missing


def compose_sanity_reason(item_count, detail_len, missing):
    """Human-readable reason fragment for an incomplete compose output."""
    return ("compose incomplete: items=%d, detail_len=%d, missing=[%s]"
            % (item_count, detail_len, ", ".join(missing)))


def _best_compose_raw(candidates, require_table_block=True,
                        card_name=None):
    """Best raw-items list across attempts (complete beats incomplete,
    then more items, then longer DETAIL_TEXT). Returns one of the
    candidates; None when the list is empty."""
    best, best_key = None, None
    for raw in candidates:
        complete, count, detail_len, _missing = compose_sanity_check(
            raw, require_table_block, card_name)
        key = (1 if complete else 0, count, detail_len)
        if best is None or key > best_key:
            best, best_key = raw, key
    return best


def process_batch(batch, profile, runner=default_runner, category=None):
    """Run one batch; return per-request outcomes.

    outcomes: {request_id: {"ok": bool, "result_file": str|None,
                            "error": str|None, "invocations": int}}.
    "invocations" is the ACTUAL number of `opencode run` process calls
    made for the batch (first try + at most one retry, shared by the whole
    batch) — every request in the batch reports that same count.
    `category` stamps the batch file and every result file; defaults to
    the PIPELINE_CATEGORY fallback (legacy single-profile callers pass
    nothing and behave exactly as before).
    """
    outcomes = {item["request_id"]: {"ok": False, "result_file": None,
                                     "error": None, "invocations": 0}
                for item in batch}
    if not batch:
        return outcomes
    attachments = prepare_compose_attachments(batch)
    prompt_file = batch_temp_file()
    try:
        build_batch_file(batch, profile, prompt_file, category)
        parsed_list, parsed, error, invocations = [], None, None, 0
        sanity_retried, sanity_complete = False, True
        for _attempt in range(MAX_ATTEMPTS):
            invocations += 1
            ok, stdout, err = runner(prompt_file)
            if not ok:
                error = err
                continue
            try:
                attempt_parsed = extract_result_object(stdout)
            except ValueError as exc:
                error = "unparseable agent output: %s" % exc
                continue
            parsed_list.append(attempt_parsed)
            # Compose sanity gate (compose cards — parent and plain; plain
            # cards enter with require_table_block=False, so the
            # sizes block is not required for them — and the table-row
            # check is skipped there too): an
            # incomplete compose output routes into the existing retry
            # path as a failed attempt (same in-run retry cap as runner
            # errors).
            incomplete = {}
            if isinstance(attempt_parsed, dict):
                for item in batch:
                    rid = item.get("request_id") \
                        if isinstance(item, dict) else None
                    payload = item.get("payload") \
                        if isinstance(item, dict) else None
                    if not is_compose_card(payload):
                        continue
                    raw = attempt_parsed.get(rid)
                    if not isinstance(raw, list):
                        # Missing/non-list items are downstream per-request
                        # errors (existing path), not a sanity retry.
                        continue
                    complete, count, detail_len, missing = \
                        compose_sanity_check(
                            raw,
                            not is_plain_only_compose(payload),
                            compose_card_name(payload))
                    if complete:
                        print("executor: compose sanity: ok "
                              "(items=%d, detail_len=%d)"
                              % (count, detail_len), flush=True)
                    else:
                        incomplete[rid] = (count, detail_len, missing)
            if not incomplete:
                error = None
                sanity_complete = True
                break
            sanity_complete = False
            reason = "; ".join(compose_sanity_reason(*incomplete[rid])
                               for rid in sorted(incomplete))
            if _attempt < MAX_ATTEMPTS - 1:
                error = reason
                sanity_retried = True
                for rid in sorted(incomplete):
                    count, detail_len, missing = incomplete[rid]
                    print("executor: compose sanity: incomplete "
                          "(items=%d, detail_len=%d, missing=[%s]) — "
                          "retrying"
                          % (count, detail_len, ", ".join(missing)),
                          flush=True)
                continue
            break
        if parsed_list:
            # Fresh attempt wins by default (existing semantics); a compose
            # card retried for sanity gets the BEST attempt's raw items
            # per request (a healthy retry replaces the degenerate first
            # run; two degenerate runs keep the fuller/longer one).
            parsed = parsed_list[-1]
            if sanity_retried and isinstance(parsed, dict):
                for item in batch:
                    rid = item.get("request_id") \
                        if isinstance(item, dict) else None
                    payload = item.get("payload") \
                        if isinstance(item, dict) else None
                    if not is_compose_card(payload):
                        continue
                    candidates = [
                        entry.get(rid) for entry in parsed_list
                        if isinstance(entry, dict)
                        and isinstance(entry.get(rid), list)]
                    if candidates:
                        parsed[rid] = _best_compose_raw(
                            candidates,
                            not is_plain_only_compose(payload),
                            compose_card_name(payload))
            if not sanity_complete:
                # The retry is ALSO incomplete: accept the best attempt
                # with the existing honest soft-flags (validator marks
                # compose_missing_sections + needs_manual_review below —
                # the request stays done, never error), plus a WARNING so
                # the degenerate case stays visible. Flags travel with the
                # result, so a re-send revalidation re-serves them, never
                # a silently-healthy plan.
                still = []
                if isinstance(parsed, dict):
                    for item in batch:
                        rid = item.get("request_id") \
                            if isinstance(item, dict) else None
                        payload = item.get("payload") \
                            if isinstance(item, dict) else None
                        if not is_compose_card(payload):
                            continue
                        raw = parsed.get(rid)
                        if not isinstance(raw, list):
                            continue
                        complete, count, detail_len, _missing = \
                            compose_sanity_check(
                                raw,
                                not is_plain_only_compose(payload),
                                compose_card_name(payload))
                        if not complete:
                            still.append("items=%d, detail_len=%d"
                                         % (count, detail_len))
                error = None
                print("executor: WARNING compose incomplete after retry "
                      "— accepted with manual-review flags (%s)"
                      % "; ".join(still), flush=True)
        for item in batch:
            rid = item["request_id"]
            outcomes[rid]["invocations"] = invocations
            if parsed is None:
                outcomes[rid]["error"] = error or "opencode failed"
                continue
            if not isinstance(parsed, dict) or rid not in parsed:
                outcomes[rid]["error"] = ("agent output omitted "
                                          "request_id %s" % rid)
                continue
            raw_items = parsed[rid]
            if not isinstance(raw_items, list):
                outcomes[rid]["error"] = ("agent items for %s are not "
                                          "a list" % rid)
                continue
            # Compose MOD_TEXT sentinel: not a card field — split it off
            # BEFORE validation (the validator would otherwise flag it
            # as an unknown field) and, on PARENT cards only, write it to
            # the owner-facing docs file. The stored agent_items_raw keeps
            # the sentinel (the revalidate path extracts it the same way).
            # A missing sentinel means no docs write (honest: the feature
            # depends on the agent emitting it); a PLAIN card's stray
            # sentinel is stripped the same way but never written (no
            # modifications exist) — one log line; non-compose cards never
            # carry it (left to the validator's normal unknown-field path).
            mod_text_value = None
            plan_items = raw_items
            if is_compose_parent(item.get("payload")
                                 if isinstance(item, dict) else {}):
                mod_text_value, plan_items = extract_mod_text(raw_items)
            elif is_compose_plain(item.get("payload")
                                  if isinstance(item, dict) else {}):
                _plain_sentinel, plan_items = extract_mod_text(raw_items)
                if _plain_sentinel is not None:
                    print("executor: plain compose %s emitted MOD_TEXT "
                          "sentinel — stripped, no file write"
                          % (rid,), flush=True)
            # table/reference are stamped BEFORE validation so the
            # validator can relax the missing-source rule for them
            # (every other rule still applies).
            if isinstance(item, dict) and isinstance(item.get("series"),
                                                       dict):
                for entry in plan_items:
                    if isinstance(entry, dict) and _has_proposal_value(
                            entry.get("value")):
                        entry["series_transferred"] = True
            # Validate BEFORE writing: locked stripped, bad items forced
            # into needs_manual_review, empty values dropped. Compose
            # cards validate the fixed owner-spec blocks (rule 14);
            # plain-compose cards pass require_table_block=False (the
            # sizes block is optional for them).
            _payload = item.get("payload") \
                if isinstance(item, dict) else {}
            _is_compose = is_compose_card(_payload)
            _is_plain_only = is_plain_only_compose(_payload)
            report = validate_fill_plan(
                {"items": plan_items}, item["payload"], profile,
                (not _is_plain_only) if _is_compose else True)
            # Brand ids: a brand-field proposal whose text matches the
            # harvested dictionary gets its numeric element id attached
            # as value_id for the userscript element-link writer; names
            # with no entry stay exactly as today (honest manual fill).
            try:
                brand_items, brand_attached = attach_brand_ids(
                    report["items"],
                    item["payload"].get("fields", [])
                    if isinstance(item["payload"], dict) else [],
                    load_brand_dict(BRAND_DICT_PATH))
            except Exception:
                brand_items, brand_attached = report["items"], 0
            result = {
                "request_id": rid,
                "card_id": item["payload"].get("card_id"),
                "category": category or CATEGORY,
                "produced_at": utcnow_iso(),
                "agent": FILLDRAFT_AGENT,
                "model": MODEL or "session-default",
                "attempts": invocations,
                "fill_plan": {"items": brand_items},
                "brand_ids_attached": brand_attached,
                "validation": {
                    "stripped_locked": report["stripped_locked"],
                    "dropped": report["dropped"],
                    "forced_review": report["forced_review"],
                },
                "agent_items_raw": raw_items,
            }
            if is_compose_card(item.get("payload")
                                 if isinstance(item, dict) else {}):
                result["prompt_fingerprint"] = \
                    compose_prompt_fingerprint()
                # Deterministic compose post-process (the agent kept
                # dropping them, so they are injected here): the required
                # marked note at the exemplar position, then the empty
                # centered drawing placeholder immediately before the
                # size table (a no-op when the value carries no table —
                # the plain-compose case without size data). Category
                # threads through for the category-resolved exemplar
                # lookup; the parent name is resolved from the CURRENT
                # request identity (the stored result carries no name)
                # for the execution-aware (R/L) lookup.
                _pp_payload = item.get("payload") \
                    if isinstance(item, dict) else None
                _pp_name = identity_of(_pp_payload).get("name") \
                    if isinstance(_pp_payload, dict) else None
                apply_compose_post_process(brand_items,
                                           category or CATEGORY,
                                           _pp_name)
            write_json_file(result_path(rid), result)
            if mod_text_value:
                _mod_card_id = item.get("payload", {}).get("card_id") \
                    if isinstance(item, dict) and \
                    isinstance(item.get("payload"), dict) else None
                if is_synthetic_card_id(_mod_card_id):
                    print("executor: skipping mod-text write for "
                          "synthetic card %s" % (_mod_card_id,), flush=True)
                else:
                    write_mod_text_file(category or CATEGORY, mod_text_value)
            # PHOTOS post-compose stage (a separate stage, not a change
            # to the compose agent's job — the prompt above is
            # untouched): ready-to-paste product photos for this fresh
            # compose, built BEFORE the work-dir cleanup below.
            # Fail-open (belt and suspenders: run_photos_stage catches
            # internally, and this call is wrapped too): any stage error
            # only warns; the compose result above is already written
            # and stays ok.
            if is_compose_parent(item.get("payload")
                                 if isinstance(item, dict) else {}):
                try:
                    run_photos_stage(rid, item.get("payload"),
                                     category or CATEGORY,
                                     attachments.get(rid))
                except Exception as exc:
                    print("executor: WARNING photos stage failed for %s: "
                          "%s: %s (compose result kept)"
                          % (rid, type(exc).__name__, exc), flush=True)
            outcomes[rid]["ok"] = True
            outcomes[rid]["result_file"] = os.path.basename(result_path(rid))
    finally:
        try:
            os.unlink(prompt_file)
        except OSError:
            pass
        # Compose work dirs: removed on success, kept for diagnosis when
        # the run failed (the manifest inside maps every page/image).
        for rid, manifest in attachments.items():
            work_dir = manifest.get("work_dir") \
                if isinstance(manifest, dict) else None
            if not work_dir:
                continue
            if outcomes.get(rid, {}).get("ok"):
                shutil.rmtree(work_dir, ignore_errors=True)
            else:
                print("executor: compose files kept for diagnosis: %s"
                      % work_dir, flush=True)
    return outcomes


def find_cached_compose_result(card_id):
    """Newest result file for one card_id holding agent_items_raw.

    Scans RESULT_DIR for "<safe_card_id>-*.json" (the request_id shape
    server.compute_request_id builds, so same-card requests share the
    prefix), newest mtime first; returns (path, data) for the first file
    whose agent_items_raw is a non-empty list, else None. Never raises.
    """
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", str(card_id or "")).strip("_")
    if not safe:
        return None
    try:
        names = os.listdir(RESULT_DIR)
    except OSError:
        return None
    prefix = safe + "-"
    candidates = []
    for name in names:
        if name.startswith(".tmp-") or not name.endswith(".json"):
            continue
        if not name.startswith(prefix):
            continue
        path = os.path.join(RESULT_DIR, name)
        try:
            if not os.path.isfile(path):
                continue
            candidates.append((os.path.getmtime(path), path))
        except OSError:
            continue
    candidates.sort()
    for _, path in reversed(candidates):
        try:
            data = load_json_file(path)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        raw = data.get("agent_items_raw")
        if isinstance(raw, list) and len(raw) > 0:
            return path, data
    return None


def _cached_compose_urls(cached_data):
    """Sorted canon owner_source_urls of the stored request behind a cache.

    Resolves via the cached result's request_id back to its envelope in
    REQUEST_DIR. Returns None when the envelope is missing/unreadable
    (caller treats that as "no cache"), else the sorted sanitized list
    (possibly empty).
    """
    rid = cached_data.get("request_id") \
        if isinstance(cached_data, dict) else None
    if not rid:
        return None
    try:
        envelope = load_json_file(
            os.path.join(REQUEST_DIR, str(rid) + ".json"))
    except (OSError, ValueError):
        return None
    payload = envelope.get("payload") \
        if isinstance(envelope, dict) else None
    if not isinstance(payload, dict):
        return None
    return sorted(owner_urls_for(payload))


def revalidate_compose_from_cache(item, profile, category):
    """Serve one compose card (parent or plain) from cache; True when served.

    When the newest stored result for this card_id holds non-empty
    agent_items_raw AND its stored request's owner_source_urls equal the
    new request's (compared as sorted canon lists, capped per card kind:
    5 for plain-compose, 12 otherwise) AND its stored
    prompt_fingerprint equals the CURRENT filldraft prompt fingerprint,
    the agent is SKIPPED:
    the stored raw items are re-run through validate_fill_plan +
    attach_brand_ids (exactly the normal-path calls, under the current
    code and against the NEW snapshot) and the result file is rewritten
    under the new request_id. A plain card's stored MOD_TEXT sentinel is
    stripped and never written (no modifications exist). Anything else
    (not a compose card, no stored result, links differ, fingerprint
    mismatch/missing) returns False for the normal path (fresh compose
    under the new rules).
    """
    payload = item.get("payload", {}) if isinstance(item, dict) else {}
    if not is_compose_card(payload):
        return False
    rid = item.get("request_id", "") if isinstance(item, dict) else ""
    card_id = payload.get("card_id") if isinstance(payload, dict) else None
    found = find_cached_compose_result(card_id)
    if found is None:
        return False
    _, cached_data = found
    current_fingerprint = compose_prompt_fingerprint()
    stored_fingerprint = cached_data.get("prompt_fingerprint") \
        if isinstance(cached_data, dict) else None
    if not current_fingerprint or not stored_fingerprint \
            or stored_fingerprint != current_fingerprint:
        return False
    old_urls = _cached_compose_urls(cached_data)
    if old_urls is None:
        return False
    new_urls = sorted(owner_urls_for(payload))
    if old_urls != new_urls:
        return False
    raw_items = cached_data.get("agent_items_raw")
    raw_copy = json.loads(json.dumps(raw_items))
    mod_text_value, plan_raw = extract_mod_text(raw_copy)
    if is_plain_only_compose(payload) and mod_text_value is not None:
        print("executor: plain compose %s cached MOD_TEXT sentinel — "
              "stripped, no file write" % (rid,), flush=True)
        mod_text_value = None
    _pp_name = identity_of(payload).get("name") \
        if isinstance(payload, dict) else None
    report = validate_fill_plan(
        {"items": plan_raw}, payload, profile,
        not is_plain_only_compose(payload))
    try:
        brand_items, brand_attached = attach_brand_ids(
            report["items"],
            payload.get("fields", [])
            if isinstance(payload, dict) else [],
            load_brand_dict(BRAND_DICT_PATH))
    except Exception:
        brand_items, brand_attached = report["items"], 0
    # Same deterministic post-process as the fresh compose path above:
    # the marked note plus the drawing slot. The parent name comes from
    # the CURRENT request identity (the cached result carries no name).
    _pp_name = identity_of(payload).get("name") \
        if isinstance(payload, dict) else None
    apply_compose_post_process(brand_items, category or CATEGORY,
                               _pp_name)
    result = {
        "request_id": rid,
        "card_id": payload.get("card_id")
        if isinstance(payload, dict) else None,
        "category": category or CATEGORY,
        "produced_at": utcnow_iso(),
        "agent": FILLDRAFT_AGENT,
        "model": MODEL or "session-default",
        "attempts": 0,
        "fill_plan": {"items": brand_items},
        "brand_ids_attached": brand_attached,
        "validation": {
            "stripped_locked": report["stripped_locked"],
            "dropped": report["dropped"],
            "forced_review": report["forced_review"],
        },
        "agent_items_raw": raw_items,
        "prompt_fingerprint": current_fingerprint,
    }
    write_json_file(result_path(rid), result)
    if mod_text_value:
        _mod_card_id = payload.get("card_id") \
            if isinstance(payload, dict) else None
        if is_synthetic_card_id(_mod_card_id):
            print("executor: skipping mod-text write for synthetic card %s"
                  % (_mod_card_id,), flush=True)
        else:
            write_mod_text_file(category or CATEGORY, mod_text_value)
    prior = read_status(rid)
    try:
        attempts = int(prior.get("attempts", 0))
    except (TypeError, ValueError):
        attempts = 0
    write_status(rid, "done", attempts,
                 result=os.path.basename(result_path(rid)),
                 invocations=0,
                 note="revalidated from cache (no agent run)")
    print("executor: %s revalidated from cache "
          "(compose re-send, no agent run)" % (rid,), flush=True)
    return True


def _plan_category_jobs(pending, registry, profiles, fallback_profile):
    """Group pending items by resolved category, chunked to BATCH_SIZE.

    Returns [(slug, profile, chunk)] in first-seen category order;
    chronological order holds within each category. A resolved slug
    with no profile file falls back to PIPELINE_CATEGORY entirely.
    """
    groups = {}
    for item in pending:
        payload = item.get("payload", {}) if isinstance(item, dict) else {}
        slug = resolve_category(payload, registry, CATEGORY)
        if slug not in profiles:
            print("executor: WARNING resolved category %s has no profile "
                  "file, using fallback %s" % (slug, CATEGORY), flush=True)
            slug = CATEGORY
        groups.setdefault(slug, []).append(item)
    jobs = []
    for slug, items in groups.items():
        profile = profiles.get(slug, fallback_profile)
        for i in range(0, len(items), BATCH_SIZE):
            jobs.append((slug, profile, items[i:i + BATCH_SIZE]))
    return jobs


def run_once(runner=default_runner):
    """One pass over all pending requests. Returns a summary dict.

    summary["invocations"] is the actual number of `opencode run`
    process calls made on this pass (one per batch attempt, not
    per request).

    Stage 6: each request resolves its own category (resolve_category)
    and is drafted against that category's profile; the result file is
    stamped with the resolved slug. When no committable profiles load
    at all, the legacy single-PROFILE_PATH path applies (backwards
    compatibility for old envelopes and minimal installs).
    """
    ensure_dirs()
    registry = load_registry()
    profiles = load_profiles()
    fallback_profile = profiles.get(CATEGORY) if profiles else None
    if profiles and fallback_profile is None:
        try:
            with open(PROFILE_PATH, "r", encoding="utf-8") as f:
                fallback_profile = json.load(f)
        except (OSError, ValueError) as exc:
            print("cannot load fallback profile %s: %s"
                  % (PROFILE_PATH, exc), flush=True)
            return {"pending": 0, "done": 0, "errors": 0, "invocations": 0,
                    "elapsed_s": 0.0, "fatal": str(exc)}
    pending = pending_requests()
    summary = {"pending": len(pending), "done": 0, "errors": 0,
               "invocations": 0, "elapsed_s": 0.0}
    if not pending:
        print("executor: no pending requests in %s" % REQUEST_DIR, flush=True)
        return summary
    started = time.monotonic()
    # Series pre-pass: parent snapshots store SERIES CONTEXT (then run
    # normally); the first child of a stored parent is the REFERENCE
    # sample (stored, marked done, never sent to the agent); later
    # children are FILL TARGETS (series block attached for the batch).
    series_states = load_all_series_states()
    live = []
    for item in pending:
        payload = item.get("payload", {}) \
            if isinstance(item, dict) else {}
        rid = item.get("request_id", "") \
            if isinstance(item, dict) else ""
        if is_compose_card(payload):
            # Compose target (parent or plain): a parent, never a mod —
            # skip the whole series/mod-master path (no parent store, no
            # reference/match classification); it runs the normal agent
            # batch with the parent_composer_instruction block.
            live.append(item)
            continue
        state = store_parent_series(payload, rid)
        if state is not None:
            series_states[str(state["parent_id"])] = state
            live.append(item)
            continue
        parent_id = series_parent_id(payload)
        known = series_states.get(str(parent_id)) \
            if parent_id else None
        if parent_id and known is not None:
            if not isinstance(known.get("reference"), dict):
                if profiles:
                    slug = resolve_category(payload, registry, CATEGORY)
                    if slug not in profiles:
                        print("executor: WARNING resolved category %s "
                              "has no profile file, using fallback %s"
                              % (slug, CATEGORY), flush=True)
                        slug = CATEGORY
                    profile = profiles.get(slug, fallback_profile)
                else:
                    slug, profile = CATEGORY, fallback_profile
                store_series_reference(known, payload, rid, profile, slug)
                summary["done"] += 1
                continue
            item["series"] = build_series_block(known, payload)
            live.append(item)
            continue
        live.append(item)
    if profiles:
        jobs = _plan_category_jobs(live, registry, profiles,
                                   fallback_profile)
    else:
        try:
            with open(PROFILE_PATH, "r", encoding="utf-8") as f:
                profile = json.load(f)
        except (OSError, ValueError) as exc:
            print("cannot load profile %s: %s" % (PROFILE_PATH, exc),
                  flush=True)
            return {"pending": 0, "done": 0, "errors": 0, "invocations": 0,
                    "elapsed_s": 0.0, "fatal": str(exc)}
        jobs = [(CATEGORY, profile,
                 live[i:i + BATCH_SIZE])
                for i in range(0, len(live), BATCH_SIZE)]
    for slug, profile, batch in jobs:
        # Compose re-send fast path (v1.3.35 recovery): a compose_parent
        # card whose links match a stored result is revalidated from
        # cache inside revalidate_compose_from_cache (no agent run) and
        # leaves the batch before any `opencode run` invocation.
        rest = []
        for item in batch:
            if revalidate_compose_from_cache(item, profile, slug):
                summary["done"] += 1
            else:
                rest.append(item)
        if not rest:
            continue
        outcomes = process_batch(rest, profile, runner, slug)
        # Actual `opencode run` calls: counted ONCE per batch (every
        # request in a batch shares the same invocations count, so summing
        # per-request would multiply one call by the batch size).
        if outcomes:
            summary["invocations"] += max(
                outcome["invocations"] for outcome in outcomes.values())
        for rid, outcome in outcomes.items():
            prior = read_status(rid)
            attempts = int(prior.get("attempts", 0)) + outcome["invocations"]
            if outcome["ok"]:
                write_status(rid, "done", attempts,
                             result=outcome["result_file"],
                             invocations=outcome["invocations"])
                summary["done"] += 1
                print("executor: %s done (%s)" % (rid, outcome["result_file"]),
                      flush=True)
            else:
                write_status(rid, "error", attempts, error=outcome["error"],
                             invocations=outcome["invocations"])
                summary["errors"] += 1
                print("executor: %s ERROR %s" % (rid, outcome["error"]),
                      flush=True)
    summary["elapsed_s"] = time.monotonic() - started
    print("executor: pending=%d done=%d errors=%d invocations=%d "
          "elapsed=%.1fs" % (summary["pending"], summary["done"],
                             summary["errors"], summary["invocations"],
                             summary["elapsed_s"]), flush=True)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true",
                        help="single pass over pending requests, then exit")
    parser.add_argument("--watch", type=float, default=0.0,
                        help="poll every N seconds instead of exiting")
    args = parser.parse_args(argv)
    interval = args.watch or (WATCH_INTERVAL_S if not args.once else 0.0)
    if not interval:
        summary = run_once()
        return 1 if summary.get("errors") or summary.get("fatal") else 0
    print("executor: watching %s every %ss (Ctrl-C to stop)"
          % (REQUEST_DIR, interval), flush=True)
    try:
        while True:
            run_once()
            time.sleep(interval)
    except KeyboardInterrupt:
        print("executor: stopped", flush=True)
        return 0


if __name__ == "__main__":
    sys.exit(main())
