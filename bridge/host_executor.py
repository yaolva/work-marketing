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
a result file) is never re-processed; re-sent snapshots reuse the same
request_id (server.compute_request_id), so at-most-once holds.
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
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

try:
    from validator import validate_fill_plan
except ImportError:  # allow `python3 bridge/host_executor.py` from repo root
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from validator import validate_fill_plan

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
FILLDRAFT_AGENT = os.environ.get("PIPELINE_AGENT", "filldraft")
MODEL = os.environ.get("PIPELINE_MODEL", "")
MAX_ATTEMPTS = 2  # first try + exactly one retry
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
# Parent composer: a card flagged by the owner toggle (snapshot key
# `owner_compose_parent`, userscript v1.3.34) is drafted as a PARENT whose
# owner_source_urls are its future modifications — the agent composes the
# 6 text blocks plus one size-table row per link. Such cards never run
# through the series/mod-master path (they are parents, not mods).
# PIPELINE_CATALOG_DIR holds manufacturer PDF catalogs (host paths); when
# it exists and holds >=1 .pdf, the newest file's path rides the task
# prompt as a provenance hint, compose_parent cards ONLY.
CATALOG_DIR = os.environ.get("PIPELINE_CATALOG_DIR",
                             os.path.join(REPO_ROOT, "materials",
                                          "catalogs"))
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
        if read_status(request_id).get("state") == "done":
            continue
        if os.path.isfile(result_path(request_id)):
            # Result exists but no done-status (e.g. interrupted run):
            # adopt it instead of re-processing.
            write_status(request_id, "done", attempts=0,
                         result=os.path.basename(result_path(request_id)))
            continue
        try:
            envelope = load_json_file(os.path.join(REQUEST_DIR, name))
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


def sanitize_owner_urls(value):
    """Owner-provided reference URLs from a snapshot payload.

    Keeps http(s) URLs only, drops garbage tokens, truncates each URL to
    MAX_OWNER_URL_LEN chars, caps the list at MAX_OWNER_URLS entries
    (order kept, duplicates dropped). Accepts the snapshot list form, or
    a raw string split the same way the userscript splits its input
    field (commas/whitespace/newlines); anything else means no URLs.
    """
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
        if len(urls) >= MAX_OWNER_URLS:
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


def parent_composer_instruction(catalog_pdf=None):
    """English PARENT-COMPOSER block for the draft agent (compose cards)."""
    lines = [
        "PARENT-COMPOSER MODE: this card is a PARENT to compose, not a "
        "modification. Its owner_source_urls (N links) are its planned "
        "future modifications — EACH link is ONE future modification and "
        "becomes ONE row of the size table. Fetch EVERY link first "
        "(inline webfetch).",
        "From each page extract the designation code and the size specs "
        "for the table columns, EXACT column names: Обозначение по "
        "каталогу, Ød, мм, H, мм, L, мм, l, мм, S, мм, ØD min, мм, α°, "
        "Применяемая пластина (СМП). Build ONE horizontal table with "
        "EXACTLY this opening tag: "
        '<table border="1" cellpadding="1" cellspacing="1" '
        'style="width: 100%;"> with a <th> header row (one <th> per '
        "column above) and one data row per link (designation in <b> in "
        "the first cell). Mirror the exemplar "
        "/tmp/calipso-diag/parent_exemplar.html when present (intro "
        "block order, retail style, table tag); otherwise this spec.",
        "Missing value on a page: use the manufacturer catalog PDF path "
        "below (search by the designation code) when present; still "
        "missing → GOST/ISO per the category → web search; still missing "
        "→ leave the cell EMPTY (never invent).",
        "DETAIL_TEXT: intro paragraph(s) in the exemplar's retail style "
        "(paraphrase, no verbatim marketing) + the size table; length "
        "consistent with the exemplar (~9000-11000 chars). Then the "
        "other 5 blocks per the existing rules (PROP[468] features, no "
        "sizes; META TITLE = name + 'купить в Москве'; META KEYWORDS; "
        "META DESCRIPTION = name + purpose + material + trailer; "
        "PROP[506] keywords). Locked fields (NAME, article, search/code, "
        "barcode, external code) are NEVER proposed.",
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
    English `owner_reference` prompt line for the draft agent. A card
    flagged owner_compose_parent gains `"compose_parent": true` (the
    batch-level parent_composer_instruction carries the method block).
    """
    payload = item.get("payload", {}) if isinstance(item, dict) else {}
    entry = {
        "request_id": item["request_id"],
        "card_id": payload.get("card_id"),
        "identity": identity_of(payload),
        "fields": batch_fields(payload, profile, category or CATEGORY),
    }
    owner_urls = sanitize_owner_urls(payload.get("owner_source_urls"))
    if owner_urls:
        entry["owner_source_urls"] = owner_urls
        entry["owner_reference"] = owner_reference_line(owner_urls)
    if is_compose_parent(payload):
        entry["compose_parent"] = True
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
    if any(isinstance(entry, dict) and entry.get("compose_parent")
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


def default_runner(prompt_file):
    """Invoke `opencode run` on the batch file; return (ok, stdout, err).

    cwd is pinned to the repo root so the project-level agent
    (.opencode/agents/<FILLDRAFT_AGENT>.md) always resolves, no matter
    where the executor process was launched from.
    """
    cmd = [OPENCODE_BIN, "run", "--agent", FILLDRAFT_AGENT]
    if MODEL:
        cmd += ["--model", MODEL]
    cmd += ["--file", prompt_file, BATCH_INSTRUCTION]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=OPENCODE_TIMEOUT_S, cwd=REPO_ROOT)
    except subprocess.TimeoutExpired as exc:
        return False, "", "timeout after %ss: %s" % (OPENCODE_TIMEOUT_S, exc)
    except OSError as exc:
        return False, "", "cannot start opencode: %s" % exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        return False, proc.stdout or "", "exit %s: %s" % (proc.returncode, tail)
    return True, proc.stdout or "", ""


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
    prompt_file = batch_temp_file()
    try:
        build_batch_file(batch, profile, prompt_file, category)
        parsed, error, invocations = None, None, 0
        for _attempt in range(MAX_ATTEMPTS):
            invocations += 1
            ok, stdout, err = runner(prompt_file)
            if not ok:
                error = err
                continue
            try:
                parsed = extract_result_object(stdout)
                error = None
                break
            except ValueError as exc:
                error = "unparseable agent output: %s" % exc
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
            # Series targets: values drafted by analogy with the owner's
            # table/reference are stamped BEFORE validation so the
            # validator can relax the missing-source rule for them
            # (every other rule still applies).
            if isinstance(item, dict) and isinstance(item.get("series"),
                                                       dict):
                for entry in raw_items:
                    if isinstance(entry, dict) and _has_proposal_value(
                            entry.get("value")):
                        entry["series_transferred"] = True
            # Validate BEFORE writing: locked stripped, bad items forced
            # into needs_manual_review, empty values dropped.
            report = validate_fill_plan({"items": raw_items},
                                        item["payload"], profile)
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
            write_json_file(result_path(rid), result)
            outcomes[rid]["ok"] = True
            outcomes[rid]["result_file"] = os.path.basename(result_path(rid))
    finally:
        try:
            os.unlink(prompt_file)
        except OSError:
            pass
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
    return sorted(sanitize_owner_urls(payload.get("owner_source_urls")))


def revalidate_compose_from_cache(item, profile, category):
    """Serve one compose_parent card from cache; True when served.

    When the newest stored result for this card_id holds non-empty
    agent_items_raw AND its stored request's owner_source_urls equal the
    new request's (compared as sorted canon lists), the agent is SKIPPED:
    the stored raw items are re-run through validate_fill_plan +
    attach_brand_ids (exactly the normal-path calls, under the current
    code and against the NEW snapshot) and the result file is rewritten
    under the new request_id. Anything else (not a compose card, no
    stored result, links differ) returns False for the normal path.
    """
    payload = item.get("payload", {}) if isinstance(item, dict) else {}
    if not is_compose_parent(payload):
        return False
    rid = item.get("request_id", "") if isinstance(item, dict) else ""
    card_id = payload.get("card_id") if isinstance(payload, dict) else None
    found = find_cached_compose_result(card_id)
    if found is None:
        return False
    _, cached_data = found
    old_urls = _cached_compose_urls(cached_data)
    if old_urls is None:
        return False
    new_urls = sorted(sanitize_owner_urls(
        payload.get("owner_source_urls")
        if isinstance(payload, dict) else None))
    if old_urls != new_urls:
        return False
    raw_items = cached_data.get("agent_items_raw")
    raw_copy = json.loads(json.dumps(raw_items))
    report = validate_fill_plan({"items": raw_copy}, payload, profile)
    try:
        brand_items, brand_attached = attach_brand_ids(
            report["items"],
            payload.get("fields", [])
            if isinstance(payload, dict) else [],
            load_brand_dict(BRAND_DICT_PATH))
    except Exception:
        brand_items, brand_attached = report["items"], 0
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
    }
    write_json_file(result_path(rid), result)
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
        if is_compose_parent(payload):
            # Parent-composer target: a parent, never a mod — skip the
            # whole series/mod-master path (no parent store, no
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
