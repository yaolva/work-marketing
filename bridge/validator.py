"""Stage 4 hard validator for fill_plan items (stdlib only).

Rules (MAP.md Stage 4):
  1. Every non-empty fill_plan item MUST carry >= 1 source_url,
     otherwise the item is forced into needs_manual_review=true.
  2. Every select-field value MUST be one of that field's known options
     (snapshot <select> options first, category-profile examples as
     fallback), otherwise the item is forced into needs_manual_review=true.
  3. Locked fields (NAME, ARTICLE, BARCODE, CODE, STOCK) MUST never appear
     in a fill_plan: such items are stripped from the output entirely.
     Lock matching is STRICT: fixed input names, locked PROP codes, or a
     canonical article/barcode/stock label matched exactly-or-by-suffix
     (case-insensitive, trailing units/parens dropped) — never free
     substring, so legit fields like "Quantity of components" survive.
  4. Items with an empty value carry no proposal and are dropped.
  5. Items whose field_id exists nowhere in the snapshot (hallucinated
     field) are forced into needs_manual_review=true.
  6. The features field (PROP[468] "Osobennosti") must read as a short
     feature list, not a second description: a rich-text features value
     containing <h2>/<table> or longer than 1500 chars is forced into
     needs_manual_review=true with an explanatory note (soft flag — kept
     in the output for human review, never stripped or dropped).
   7. The features field must not contain sizes/dimensions: a number
     adjacent to a unit (mm/cm/m/inch), a thread code (M8 / M6x20
     style), or a dimension word (diameter/length/width/height/thread/
     thickness/size) sharing a sentence with a digit. Numbers inside
     standard designations (DIN 933, GOST 22787-88, ISO 9001) and plain
     counts are NOT sizes. Soft flag with rule-6 mechanics.
   8. The first <li> of the features field must start with the purpose
     prefix (the product's purpose). Soft flag with rule-6 mechanics;
     only checked when the value contains <li>.
   9. The META TITLE template field
     (IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]) must end with
     the title suffix; the META DESCRIPTION template field
     (IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]) must
     end with the delivery trailer. Matching is by exact field_id (the
     [INHERITED] checkbox twins never match). Soft flags with rule-6
     mechanics.
   10. The DETAIL_TEXT "Polnoe opisanie" value must not contain a
     «Преимущества» block: an <h2> heading whose text contains
     «Преимуществ» (case-insensitive) is a soft flag with rule-6
     mechanics. DETAIL_TEXT only — never PROP[468] or other fields.
   11. Every item of the «Сферы применения» list in DETAIL_TEXT must
     start with a capital letter: an <li> in the <ul> block(s)
     following that <h2> (up to the next <h2>) whose first alphabetic
     character is lowercase is a soft flag with rule-6 mechanics.
     Absent section/list does not fire. DETAIL_TEXT only.
   12. The PROP[506] "Ключевики для поиска" search-keywords field is
     always proposed (keep + expand): a non-empty value with fewer
     than 5 comma-separated phrases is a soft flag
     ("keywords_too_few"); when the snapshot current value is
     non-empty, every existing comma-separated phrase must survive
     in the proposed value (case-insensitive substring check), or the
     missing ones are a soft flag ("keywords_missing_existing").
     Soft flags with rule-6 mechanics; the META KEYWORDS template row
     never matches this guard (code-only match on PROP[506]).
   13. Items stamped series_transferred (server-side series fill:
     values transferred from the owner's parent size table /
     reference card, not from a fetched page) are exempt from the
     missing_source reason (rule 1). Every other rule — select
     options, unknown field, features guards, META guards, keywords
     guards — applies to stamped items unchanged.
    14. Compose cards (the SNAPSHOT carries owner_compose_parent or
      owner_compose_plain truthy): the FIXED owner-spec block structure
      is REQUIRED in a non-empty DETAIL_TEXT value — (1) an opening
      intro <p> naming the product (model designation / brand tokens
      from the card NAME), (2) a <p class="marked"> note, (3) an
      <h2>Преимущества</h2> with a <ul>, (4) an <h2>Сферы
      применения</h2> with a <ul>, (5) a sizes <h2> titled either
      «Размеры» or «Технические характеристики», (6) the sizes/tech
      <table> after it (parents only). A value missing any of these is
      a soft flag with reason "compose_missing_sections" and a Russian
      note listing the actually-missing blocks (value kept, never
      stripped or dropped). The card NAME rides the `card_name`
      parameter (None means "no distinctive tokens to check" — the
      intro <p> itself is still required); it defaults to the snapshot
      NAME field when the caller passes nothing. Plain-compose cards
      (owner_compose_plain: neutral products with no series) pass
      require_table_block=False — the whole sizes block (h2 + table)
      is optional there (a plain card carries a sizes table only when
      its own size data exists in the fetched sources); every other
      block stays required. The category exemplar no longer defines
      the required set — it is the prompt's style/wording reference
      only. Companion: rule 10 (no advantages block - the plain-card
      template) never fires for compose snapshots, where the composer
      prompt REQUIRES the fixed blocks.

The validator never raises on bad input shapes: unparseable items are
dropped with a recorded reason. It returns a NEW plan dict; inputs are
not mutated.
"""

import re

# Locked by fixed input name (userscript LOCKED_FIELDS namePatterns).
LOCKED_FIELD_IDS = frozenset({
    "NAME",
    "CODE",
    "CML2_BAR_CODE",
    "CAT_BASE_QUANTITY",
})

# Locked category-property codes (article / barcode / stock-display props;
# cf. LOCKED_CODES in tools/render_admin_view.py). Exact match on the
# normalized PROP key (PROP[104][n0] -> PROP[104]), so a relabeled snapshot
# field is still stripped. Only the codes that were already stripped via
# labels (plus the stock-display prop, an exact-code match with zero
# over-match risk) — other presentation-locked codes (PROP[802] "In stock",
# PROP[344], PROP[555], PROP[340]) were never stripped here and stay
# fillable until the owner decides otherwise.
LOCKED_PROP_CODES = frozenset({
    "PROP[104]",  # Article
    "PROP[359]",  # Barcode
    "PROP[644]",  # Stock-display leftovers
})

# Canonical locked labels for the ARTICLE / BARCODE / STOCK logical fields.
# Compared STRICTLY (see _label_is_locked): normalized label must equal a
# canonical label or end with one after a separator — never free substring.
# A free-substring check on e.g. "количеств" strips legit fillable fields
# like "Quantity of components" (PROP[516], chemistry).
LOCKED_LABELS = frozenset({
    "артикул",
    "штрихкод",  # after normalization also covers "штрих код"/"штрих-код"
    "barcode",
    "остаток",
    "остатки",
    "остатков",
    "отображение остатков",
    "количество",
    "количества",
})

# Separators allowed before a suffix match ("товар: артикул" still locked).
_SUFFIX_SEPARATORS = (" ", ":", "-", "/", "(", ".", ",")

_WS_RE = re.compile(r"\s+")
_PAREN_SUFFIX_RE = re.compile(r"\s*\([^()]*\)\s*$")
_UNIT_SUFFIX_RE = re.compile(
    r"[\s,;:\-–—]+(шт\.?|уп\.?|упак\.?|мм|см|м|кг|г|л|мл)\s*\.?$")
_SHTRIKH_RE = re.compile(r"штрих[\s\-–—]*код")

_PROP_KEY_RE = re.compile(r"^PROP\[(\d+)\]")


def normalize_prop_key(field_id):
    """Map a snapshot field_id to its profile code: PROP[32][n0] -> PROP[32]."""
    if not isinstance(field_id, str):
        return ""
    match = _PROP_KEY_RE.match(field_id)
    if match:
        return "PROP[%s]" % match.group(1)
    return field_id


def _norm(text):
    return str(text).strip().casefold()


def _normalize_label(label):
    """Lowercase a label and drop trailing noise for lock comparison.

    Strips trailing punctuation (":", "*"), parenthetical units
    ("Quantity (pcs)"), and trailing unit words ("Leftover, pcs"), then
    unifies barcode spellings ("штрих код", "штрих-код" -> "штрихкод").
    """
    text = _WS_RE.sub(" ", str(label or "").casefold()).strip()
    text = text.rstrip(":*").strip()
    while True:
        pared = _PAREN_SUFFIX_RE.sub("", text).strip()
        if pared == text:
            break
        text = pared
    while True:
        deunit = _UNIT_SUFFIX_RE.sub("", text).strip().rstrip(":*").strip()
        if deunit == text:
            break
        text = deunit
    text = _SHTRIKH_RE.sub("штрихкод", text)
    return _WS_RE.sub(" ", text).strip()


def _label_is_locked(label):
    """Strict label lock: exact-or-suffix match on canonical labels only."""
    norm = _normalize_label(label)
    if not norm:
        return False
    if norm in LOCKED_LABELS:
        return True
    return any(norm.endswith(sep + locked)
               for locked in LOCKED_LABELS
               for sep in _SUFFIX_SEPARATORS)


def is_locked(field_id, label="", snapshot_locked=False):
    """True when the field is a locked field (Decision #2)."""
    if snapshot_locked:
        return True
    if isinstance(field_id, str):
        if field_id in LOCKED_FIELD_IDS:
            return True
        if normalize_prop_key(field_id) in LOCKED_PROP_CODES:
            return True
    return _label_is_locked(label)


# Features-field guard (rule 6): the draft prompt used to lump PROP[468]
# "Osobennosti" with DETAIL_TEXT, so the model sometimes returns a full
# description clone (intro <p> + <h2> sections + table) instead of the
# short feature list. Soft flag only — kept for human review.
FEATURES_PROP_KEY = "PROP[468]"
FEATURES_MAX_CHARS = 1500
FEATURES_REVIEW_REASON = "features_looks_like_description"
FEATURES_REVIEW_NOTE = ("Особенности не похожи на список — "
                        "похоже на описание; проверьте вручную")

# Features size guard (rule 7): sizes/dimensions belong in the
# DETAIL_TEXT size table and size props, never in PROP[468]. Soft flag
# only — kept for human review.
FEATURES_SIZE_REVIEW_REASON = "features_contains_sizes"
FEATURES_SIZE_REVIEW_NOTE = ("В Особенностях не должно быть размеров — "
                             "проверьте вручную")
# Features first-item guard (rule 8): the first <li> states the
# product's purpose. Soft flag only — kept for human review.
FEATURES_FIRST_LI_PREFIX = "Применяется для"
FEATURES_FIRST_LI_REVIEW_REASON = "features_first_li_no_purpose"
FEATURES_FIRST_LI_REVIEW_NOTE = ("Первый пункт Особенностей должен "
                                 "начинаться с «Применяется для» — "
                                 "проверьте вручную")
# META template guards (rule 9): exact trailer/suffix match, compared
# case-insensitively with trailing whitespace ignored. Soft flags only.
META_TITLE_CODE = "IPROPERTY_TEMPLATES[ELEMENT_META_TITLE][TEMPLATE]"
META_TITLE_SUFFIX = "купить в Москве"
META_TITLE_REVIEW_REASON = "meta_title_missing_suffix"
META_TITLE_REVIEW_NOTE = ("META TITLE должен заканчиваться на "
                          "«купить в Москве»")
META_DESCRIPTION_CODE = \
    "IPROPERTY_TEMPLATES[ELEMENT_META_DESCRIPTION][TEMPLATE]"
META_DESCRIPTION_TRAILER = "Доставка по РФ. Звоните 8-800-333-21-68"
META_DESCRIPTION_REVIEW_REASON = "meta_description_missing_trailer"
META_DESCRIPTION_REVIEW_NOTE = ("META DESCRIPTION должен заканчиваться "
                                "на «Доставка по РФ. "
                                "Звоните 8-800-333-21-68»")

# DETAIL_TEXT guards (rules 10-11): the owner removed the «Преимущества»
# block from the DETAIL_TEXT "Polnoe opisanie" template and requires the
# «Сферы применения» list items to start with a capital letter. Soft
# flags only — kept in the output for human review, never stripped.
DETAIL_TEXT_ADVANTAGES_REVIEW_REASON = "detail_text_advantages_section"
DETAIL_TEXT_ADVANTAGES_REVIEW_NOTE = ("Блок «Преимущества» больше не "
                                     "используется — проверьте вручную")
DETAIL_TEXT_LIST_CASE_REVIEW_REASON = "detail_text_list_item_lowercase"
DETAIL_TEXT_LIST_CASE_REVIEW_NOTE = ("Пункты «Сферы применения» должны "
                                    "начинаться с большой буквы")

# Search-keywords guard (rule 12): PROP[468]-style family is NOT the
# model here — PROP[506] "Ключевики для поиска" is always proposed and,
# when filled, expanded (existing phrases kept + new ones added). Two
# soft flags only — kept in the output for human review, never stripped.
KEYWORDS_PROP_KEY = "PROP[506]"
# Compose-parent guard (rule 14): the parent-composer prompt requires
# fixed DETAIL_TEXT blocks. Fires only when the SNAPSHOT carries
# owner_compose_parent truthy (the payload IS the snapshot on this
# path) and the item is a non-empty DETAIL_TEXT value. Soft flag only:
# kept in the output for human review, never stripped or dropped.
COMPOSE_SECTIONS_REVIEW_REASON = "compose_missing_sections"
COMPOSE_SECTIONS_REVIEW_NOTE = ("в описании не хватает разделов: %s — "
                                "проверьте вручную")
KEYWORDS_MIN_PHRASES = 5
KEYWORDS_TOO_FEW_REVIEW_REASON = "keywords_too_few"
KEYWORDS_TOO_FEW_REVIEW_NOTE = ("Ключевиков мало — "
                                "проверьте вручную")
KEYWORDS_MISSING_REVIEW_REASON = "keywords_missing_existing"
KEYWORDS_MISSING_REVIEW_NOTE = ("Пропали прежние ключевики — "
                                "проверьте вручную")

# Tag stripper for size/prefix checks: attribute quotes (border="1")
# must not read as inch marks, so checks run on tag-free text.
_TAG_RE = re.compile(r"<[^>]*>")
# Number directly followed by a unit: 8 мм, 100мм, 12 см, 5 м, 3 дюйма.
_SIZE_UNIT_RE = re.compile(
    r"\d\s*(мм|см|мкм|м|дюйм(?:ов|а|ы)?|inch(?:es)?)\b", re.IGNORECASE)
# Inch marks in tag-free text: 12", 1/2″ (attribute quotes are gone).
_SIZE_INCH_RE = re.compile(r"\d\s*[\"″]")
# Thread codes: М8, M10, М6х20 (Cyrillic/Latin M, x, ×). The leading
# word boundary keeps grades like Р6М5 and words like "дом 8" out:
# their М is word-internal, and only whitespace may sit between М
# and the digits (so "номер 05" does not match either).
_THREAD_RE = re.compile(r"\b[мm]\s*\d+(?:\s*[хx×]\s*\d+)?",
                        re.IGNORECASE)
# Dimension words that need a digit in the same sentence to count.
_DIM_WORD_RE = re.compile(
    r"диаметр|длина|ширина|высота|резьба|толщина|размер", re.IGNORECASE)
# Standard designations are NOT sizes: stripped from a sentence before
# the dimension-word + digit check (DIN 933, ГОСТ 22787-88, ISO 9001).
_STANDARD_RE = re.compile(r"\b(?:din|гост|iso)\s*[\d\-/]+", re.IGNORECASE)
_DIGIT_RE = re.compile(r"\d")
_SENTENCE_SPLIT_RE = re.compile(r"[.!?…;\n]+")
# First list item, inner HTML captured for tag stripping.
_FIRST_LI_RE = re.compile(r"<li[^>]*>(.*?)</li>",
                           re.IGNORECASE | re.DOTALL)
_NBSP_RE = re.compile(r"&nbsp;|&#160;", re.IGNORECASE)
# DETAIL_TEXT section/list parsing (rules 10-11): raw-HTML regexes.
# Limits: nested <ul> inside an <li> ends the outer match early
# (non-greedy), and headings split across unusual tags may be missed —
# both cases just skip the flag for human review to catch nothing
# (soft flags only, so a miss degrades to no flag, never to a drop).
_H2_RE = re.compile(r"<h2[^>]*>(.*?)</h2>", re.IGNORECASE | re.DOTALL)
_H2_OPEN_RE = re.compile(r"<h2[\s>]", re.IGNORECASE)
_UL_RE = re.compile(r"<ul[^>]*>(.*?)</ul>", re.IGNORECASE | re.DOTALL)
_LI_RE = re.compile(r"<li[^>]*>(.*?)</li>", re.IGNORECASE | re.DOTALL)
# Leading HTML entity (&laquo; &nbsp; &#171; ...) stripped when looking
# for the first alphabetic character of a list item.
_ENTITY_LEAD_RE = re.compile(r"^&[a-zA-Z#0-9]+;?")
# Leading quote/dash/bracket punctuation stripped the same way
# (« " " ' – — - • ... plus surrounding whitespace).
_LI_LEAD_STRIP_CHARS = " \t\r\n«»\"'’‘“”‚„–—-‒―•·*()[]{}"


def _strip_tags(value):
    """Tag-free text for size/prefix checks (attributes dropped)."""
    return _TAG_RE.sub(" ", str(value))


def _features_has_sizes(value):
    """True when tag-free features text carries a size/dimension."""
    text = _strip_tags(value)
    if _SIZE_UNIT_RE.search(text) or _SIZE_INCH_RE.search(text):
        return True
    if _THREAD_RE.search(text):
        return True
    for sentence in _SENTENCE_SPLIT_RE.split(text):
        clean = _STANDARD_RE.sub(" ", sentence)
        if _DIM_WORD_RE.search(clean) and _DIGIT_RE.search(clean):
            return True
    return False


def _features_first_li_text(value):
    """Inner text of the first <li>...</li>, or None when absent."""
    match = _FIRST_LI_RE.search(str(value))
    if not match:
        return None
    text = _strip_tags(match.group(1))
    text = _NBSP_RE.sub(" ", text)
    return text.strip()

# Snapshot/contract markers of a rich-text (HTML-editor) field: the
# userscript reports visual-editor textareas as type "textarea", the
# category profile uses value_type "html_text".
_RICH_TYPE_NAMES = frozenset({"textarea", "html", "html_text", "richtext",
                              "rich_text"})


def _is_rich_type(field_type):
    text = str(field_type or "").casefold()
    if not text:
        return False
    if text in _RICH_TYPE_NAMES:
        return True
    return "html" in text or "rich" in text


def is_features_field(field_id, label=""):
    """True for the PROP[468] "Osobennosti" features field.

    Matches the canonical PROP key (PROP[468][n0] -> PROP[468]), the
    mangled snapshot form (PROP_468__...), or a normalized label
    containing "особенност".
    """
    if isinstance(field_id, str) and field_id.strip():
        if normalize_prop_key(field_id) == FEATURES_PROP_KEY:
            return True
        if "PROP_468" in field_id:
            return True
    return "особенност" in _normalize_label(label)


def is_meta_title_field(field_id):
    """True for the META TITLE template field only, by exact field_id.

    The [INHERITED] checkbox twin shares the label but never matches:
    matching is code-only on purpose.
    """
    return (isinstance(field_id, str)
            and field_id.strip() == META_TITLE_CODE)


def is_meta_description_field(field_id):
    """True for the META DESCRIPTION template field only (same exclusion)."""
    return (isinstance(field_id, str)
            and field_id.strip() == META_DESCRIPTION_CODE)


def is_detail_text(field_id, label=""):
    """True for the DETAIL_TEXT "Polnoe opisanie" full-description field.

    Matches the verbatim snapshot field_id, or a normalized label
    containing "полное описание". Label matching is tolerant on purpose
    (same style as is_features_field): a leaked BX.hint_replace prefix
    still contains the human label as a substring, so it still matches.
    """
    if isinstance(field_id, str) and field_id.strip() == "DETAIL_TEXT":
        return True
    return "полное описание" in _normalize_label(label)


def is_keywords_field(field_id, label=""):
    """True for the PROP[506] search-keywords field only.

    Matches the canonical PROP key (PROP[506][n0] -> PROP[506]), the
    mangled snapshot form (PROP_506__...), or a normalized label
    containing "ключевик". The META KEYWORDS template row
    (IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE], label
    «Шаблон META KEYWORDS») never matches: its id is not a PROP key
    and its label has no "ключевик" substring.
    """
    if isinstance(field_id, str) and field_id.strip():
        if normalize_prop_key(field_id) == KEYWORDS_PROP_KEY:
            return True
        if "PROP_506" in field_id:
            return True
    return "ключевик" in _normalize_label(label)


def _split_keywords(value):
    """Comma-separated non-empty phrases, stripped of whitespace."""
    return [phrase.strip() for phrase in str(value).split(",")
            if phrase.strip()]


def _missing_existing_keywords(current, proposed):
    """Existing phrases (from the snapshot current value) absent from
    the proposed value. Compared case-insensitively as normalized
    substring checks (whitespace collapsed); returns the missing
    phrases in snapshot order."""
    folded = _WS_RE.sub(" ", str(proposed)).casefold()
    missing = []
    for phrase in _split_keywords(current):
        norm = _WS_RE.sub(" ", phrase).casefold()
        if norm and norm not in folded:
            missing.append(phrase)
    return missing


def _detail_text_has_advantages(value):
    """True when a DETAIL_TEXT <h2> heading mentions «Преимуществ»."""
    for match in _H2_RE.finditer(str(value)):
        heading = _NBSP_RE.sub(" ", _strip_tags(match.group(1)))
        if "преимуществ" in heading.casefold():
            return True
    return False


def _li_first_alpha_is_lowercase(li_inner):
    """True when the item's first alphabetic char is lowercase.

    Skips leading whitespace, HTML entities (&laquo; &nbsp; ...), and
    quote/dash punctuation (« " – - ...); nested tags are stripped
    first. An item with no alphabetic character at all does not fire.
    """
    text = _strip_tags(li_inner)
    while True:
        text = text.lstrip(_LI_LEAD_STRIP_CHARS)
        entity = _ENTITY_LEAD_RE.match(text)
        if not entity:
            break
        text = text[entity.end():]
    for char in text:
        if char.isalpha():
            return char.islower()
    return False


def _spheres_list_has_lowercase(value):
    """True when a «Сферы применения» <li> starts lowercase (rule 11).

    Only the <ul> block(s) following that <h2> count, up to the next
    <h2>; several <ul> blocks in the section all belong to it. An
    absent section heading or absent list does not fire.
    """
    text = str(value)
    for heading in _H2_RE.finditer(text):
        title = _NBSP_RE.sub(" ", _strip_tags(heading.group(1)))
        if "сферы применения" not in title.casefold():
            continue
        rest = text[heading.end():]
        following = _H2_OPEN_RE.search(rest)
        section = rest[:following.start() if following else len(rest)]
        for ulist in _UL_RE.finditer(section):
            for item in _LI_RE.finditer(ulist.group(1)):
                if _li_first_alpha_is_lowercase(item.group(1)):
                    return True
    return False


def is_compose_snapshot(snapshot):
    """True when the snapshot payload flags a compose card.

    The payload IS the snapshot on the validation path (process_batch
    passes item["payload"]), so the owner compose toggles ride along
    directly: a parent compose (owner_compose_parent) or a plain compose
    (owner_compose_plain, neutral product with no series). Truthy check
    on purpose: the toggles are owner-set.
    """
    return (isinstance(snapshot, dict)
            and (bool(snapshot.get("owner_compose_parent"))
                 or bool(snapshot.get("owner_compose_plain"))))


def _norm_h2_title(html_fragment):
    """Tag-free, whitespace-collapsed, casefolded <h2> title text."""
    text = _NBSP_RE.sub(" ", _strip_tags(html_fragment))
    return _WS_RE.sub(" ", text).strip().casefold()


def exemplar_section_titles(exemplar_html):
    """Required <h2> section titles of a compose exemplar, in order.

    Filesystem-agnostic: takes the exemplar HTML string, never a path.
    Returns the display titles (tag-free, whitespace-collapsed,
    original casing), deduplicated case-insensitively in first-seen
    order. Non-string or h2-less input means no titles.
    Note: the fixed owner spec no longer derives validator requirements
    from these titles (the exemplar is the style reference only); kept
    for the make_exemplar cross-check and general use.
    """
    if not isinstance(exemplar_html, str) or not exemplar_html:
        return []
    titles, seen = [], set()
    for match in _H2_RE.finditer(exemplar_html):
        display = _WS_RE.sub(
            " ", _NBSP_RE.sub(" ", _strip_tags(match.group(1)))).strip()
        norm = display.casefold()
        if norm and norm not in seen:
            seen.add(norm)
            titles.append(display)
    return titles


def _detail_h2_norms(value):
    """Normalized <h2> title set of a DETAIL_TEXT value."""
    present = set()
    for match in _H2_RE.finditer(str(value)):
        norm = _norm_h2_title(match.group(1))
        if norm:
            present.add(norm)
    return present


_TABLE_OPEN_RE = re.compile(r"<table\b", flags=re.IGNORECASE)


def _exemplar_table_block_title(exemplar_html):
    """Legacy shim (kept for import compatibility; always None).

    The fixed owner spec (2026-11-17) no longer derives any required
    block from the exemplar, so there is no excludable table title.
    Pure string op, never raises.
    """
    return None


# Fixed owner-spec compose blocks (owner decision 2026-11-17,
# supersedes the exemplar-derived required set): the category
# exemplar is the style and wording reference only, never the block
# source. Both parents and plain cards require blocks 1-4; the
# sizes and tech block (5-6) is required for parents and optional
# for plain cards (require_table_block=False).
_COMPOSE_SIZES_H2_NORMS = frozenset([
    "размеры",
    "технические характеристики",
])
_COMPOSE_ADVANTAGES_NEEDLE = "преимуществ"
_COMPOSE_SPHERES_NEEDLE = "сферы применения"
_COMPOSE_SIZES_MISSING_NAME = ("Размеры/Технические характеристики")
_COMPOSE_TABLE_MISSING_NAME = "таблица размеров"
COMPOSE_INTRO_NAME_MISSING = "в первом абзаце нет названия товара"
COMPOSE_MARKED_NOTE_MISSING = "нет примечания (marked)"
# Distinctive NAME tokens: runs with a Latin letter (designations
# like SVJCR or S20R), with a digit (sizes like 16x180, articles),
# or all-uppercase Cyrillic words (brand names). Ordinary lowercase
# words carry no identity and are skipped.
_COMPOSE_NAME_LATIN_RE = re.compile(r"[A-Za-z]")
_COMPOSE_NAME_STRIP_CHARS = (" \t\r\n\u00ab\u00bb\u0027\u2019\u2018"
                              "\u201c\u201d\u201e()[]{}.,;:!?\u2013\u2014-")
_COMPOSE_NAME_CYRILLIC_UPPER_RE = re.compile("[\u0410-\u042f\u0401]")
_MARKED_P_RE = re.compile(
    r"<p\b[^>]*\bclass\s*=\s*[\"'][^\"'\"]*\bmarked\b[^\"'\"]*[\"'][^>]*>"
    r".*?</p\s*>",
    re.IGNORECASE | re.DOTALL)
_P_ELEMENT_RE = re.compile(r"<p\b[^>]*>.*?</p\s*>",
                           re.IGNORECASE | re.DOTALL)


def compose_card_name(snapshot):
    """Card NAME field value of a snapshot payload, or None.

    Only a real NAME field counts (identity fallbacks such as
    card_id are not a product name). The fixed compose intro-name
    check uses this; callers pass it as card_name.
    """
    fields = snapshot.get("fields", []) if isinstance(snapshot, dict) else []
    for field in fields:
        if not isinstance(field, dict):
            continue
        if field.get("field_id") != "NAME":
            continue
        value = field.get("value")
        if isinstance(value, bool) or value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _compose_name_tokens(card_name):
    """Distinctive tokens of the card NAME for the intro-name check.

    Keeps whitespace-separated runs carrying a Latin letter, a digit,
    or all-uppercase Cyrillic; single characters and ordinary
    lowercase words are skipped. Returns casefolded tokens without
    duplicates; non-string or empty input means no tokens.
    """
    if not isinstance(card_name, str) or not card_name.strip():
        return []
    tokens = []
    for raw in card_name.split():
        token = raw.strip(_COMPOSE_NAME_STRIP_CHARS)
        if len(token) < 2:
            continue
        if (_COMPOSE_NAME_LATIN_RE.search(token)
                or any(ch.isdigit() for ch in token)
                or (token == token.upper()
                    and _COMPOSE_NAME_CYRILLIC_UPPER_RE.search(token))):
            folded = token.casefold()
            if folded not in tokens:
                tokens.append(folded)
    return tokens


def _compose_intro_text(value):
    """Tag-free text of the first <p> when it leads the value.

    Returns None when no <p> element precedes the first <h2> (or the
    value holds no <p> at all): the fixed-spec intro block is absent
    then. Never raises.
    """
    if not isinstance(value, str) or not value:
        return None
    first_p = _P_ELEMENT_RE.search(value)
    if first_p is None:
        return None
    first_h2 = _H2_RE.search(value)
    if first_h2 is not None and first_h2.start() < first_p.start():
        return None
    return _strip_tags(first_p.group(0)).strip() or None


def _compose_section_ul_present(text, h2_match):
    """True when a <ul> follows the h2 before the next <h2>."""
    next_h2 = _H2_RE.search(text, h2_match.end())
    segment = text[h2_match.end():
                   next_h2.start() if next_h2 is not None else len(text)]
    return _UL_RE.search(segment) is not None




def _compose_missing_sections(value, require_table_block=True,
                              card_name=None):
    """Missing fixed owner-spec compose blocks in a DETAIL_TEXT value.

    Checks the fixed blocks: (1) an opening intro <p> naming the
    product (the distinctive NAME tokens in the first paragraph),
    (2) a <p class="marked"> note, (3) an h2 section on advantages
    with a <ul>, (4) an h2 section on applications with a <ul>,
    (5) a sizes h2 titled «Размеры» or «Технические характеристики»,
    (6) the sizes and tech table after it (parents only;
    plain-compose cards pass require_table_block=False and skip
    blocks 5-6). Returns the missing block descriptors in this order
    (empty means complete). Heading match is case-insensitive on the
    tag-free heading text; a non-string value counts as fully
    missing.
    """
    missing = []
    text = value if isinstance(value, str) else ""
    intro = _compose_intro_text(text)
    tokens = _compose_name_tokens(card_name)
    if intro is None or (tokens and not all(token in intro.casefold()
                                            for token in tokens)):
        missing.append(COMPOSE_INTRO_NAME_MISSING)
    if not _MARKED_P_RE.search(text):
        missing.append(COMPOSE_MARKED_NOTE_MISSING)
    adv_match = None
    spheres_match = None
    sizes_match = None
    for match in _H2_RE.finditer(text):
        norm = _norm_h2_title(match.group(1))
        if adv_match is None and _COMPOSE_ADVANTAGES_NEEDLE in norm:
            adv_match = match
        if spheres_match is None and _COMPOSE_SPHERES_NEEDLE in norm:
            spheres_match = match
        if sizes_match is None and norm in _COMPOSE_SIZES_H2_NORMS:
            sizes_match = match
    if adv_match is None or not _compose_section_ul_present(text,
                                                            adv_match):
        missing.append("Преимущества")
    if spheres_match is None or not _compose_section_ul_present(
            text, spheres_match):
        missing.append("Сферы применения")
    if require_table_block:
        if sizes_match is None:
            missing.append(_COMPOSE_SIZES_MISSING_NAME)
        elif not _TABLE_OPEN_RE.search(text[sizes_match.end():]):
            missing.append(_COMPOSE_TABLE_MISSING_NAME)
    return missing



def _flag_soft(item, reasons, reason, note):
    """Attach a soft flag: reason string + pipe-joined RU note.

    The value is always kept; needs_manual_review is set by the caller
    once all guards have run.
    """
    reasons.append(reason)
    existing_note = str(item.get("note") or "").strip()
    item["note"] = ((existing_note + " | " + note)
                    if existing_note else note)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def build_field_index(snapshot=None, profile=None):
    """Index fillable fields by snapshot field_id.

    Returns {field_id: {"locked": bool, "is_select": bool, "is_rich": bool,
                        "current": str (snapshot current value or ""),
                        "options": [raw option strings]}}.
    Option sources: snapshot <select> options (value + text) first,
    category-profile examples as fallback. Rich-text basis: snapshot
    "textarea"/"html" types first, category-profile "html_text"
    value_type as fallback.
    """
    index = {}

    def ensure(field_id):
        return index.setdefault(field_id, {"locked": False,
                                           "is_select": False,
                                           "is_rich": False,
                                           "current": "",
                                           "options": []})

    fields = []
    if isinstance(snapshot, dict):
        raw_fields = snapshot.get("fields", [])
        if isinstance(raw_fields, list):
            fields = raw_fields
    for field in fields:
        if not isinstance(field, dict):
            continue
        field_id = field.get("field_id")
        if not field_id:
            continue
        entry = ensure(field_id)
        entry["locked"] = is_locked(field_id, field.get("label", ""),
                                    bool(field.get("locked")))
        raw_current = field.get("value")
        if isinstance(raw_current, str) and raw_current.strip():
            entry["current"] = raw_current
        field_type = str(field.get("type") or "")
        if _is_rich_type(field_type):
            entry["is_rich"] = True
        if field_type.startswith("select"):
            entry["is_select"] = True
            for option in _as_list(field.get("options")):
                if isinstance(option, dict):
                    for key in ("value", "text"):
                        text = option.get(key)
                        if text is not None and str(text).strip():
                            entry["options"].append(str(text))
                elif option is not None and str(option).strip():
                    entry["options"].append(str(option))

    if isinstance(profile, dict):
        catalogs = []
        for key in ("fields", "extra_fields"):
            catalog = profile.get(key, [])
            if isinstance(catalog, list):
                catalogs.extend(catalog)
        # Profile codes are PROP keys; link them to snapshot field_ids that
        # share the same PROP number (snapshot ids carry an [n0] suffix).
        by_prop_key = {}
        for field_id in list(index):
            by_prop_key.setdefault(normalize_prop_key(field_id), []).append(field_id)
        for field in catalogs:
            if not isinstance(field, dict):
                continue
            code = field.get("code", "")
            prop_key = normalize_prop_key(code)
            targets = by_prop_key.get(prop_key, [])
            if not targets and isinstance(code, str) and code:
                targets = [code]
                ensure(code)
                by_prop_key.setdefault(prop_key, []).append(code)
            value_type = str(field.get("value_type") or "")
            for field_id in targets:
                entry = ensure(field_id)
                if value_type == "select":
                    entry["is_select"] = True
                if _is_rich_type(value_type):
                    entry["is_rich"] = True
                for example in _as_list(field.get("examples")):
                    if example is not None and str(example).strip():
                        option = str(example)
                        if option not in entry["options"]:
                            entry["options"].append(option)

    return index


def _coerce_confidence(value):
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return 0.0
    if confidence != confidence:  # NaN
        return 0.0
    return max(0.0, min(1.0, confidence))


def _is_empty_value(value):
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False


def _snapshot_id_sets(snapshot):
    """Snapshot field identity: exact ids + normalized PROP keys.

    The PROP-key set tolerates agents that drop the per-element suffix
    (proposing "PROP[31]" for snapshot field "PROP[31][n0]") while still
    catching invented PROP numbers. Non-PROP ids compare exactly.
    """
    ids, keys = set(), set()
    if isinstance(snapshot, dict):
        raw_fields = snapshot.get("fields", [])
        if isinstance(raw_fields, list):
            for field in raw_fields:
                if not isinstance(field, dict):
                    continue
                field_id = field.get("field_id")
                if isinstance(field_id, str) and field_id.strip():
                    ids.add(field_id)
                    keys.add(normalize_prop_key(field_id))
    return ids, keys


def validate_fill_plan(fill_plan, snapshot=None, profile=None,
                       require_table_block=True, card_name=None):
    """Validate a fill_plan dict (or bare item list).

    Returns {"items": [...], "stripped_locked": [...],
             "dropped": [{"item":..., "reason":...}],
             "forced_review": [{"field_id":..., "reasons":[...]}]}.

    card_name (rule 14 only): the card NAME for the fixed-spec
    intro-name check (distinctive tokens must open the first
    paragraph); None (default) derives it from the snapshot NAME
    field, and snapshots without a NAME field skip the token
    check (the intro <p> itself stays required).
    require_table_block (rule 14 only): False for plain-compose cards
    (neutral products with no series -- the whole sizes block is
    optional there, every other block stays required);
    True everywhere else.
    """
    if isinstance(fill_plan, dict):
        raw_items = fill_plan.get("items", [])
    elif isinstance(fill_plan, list):
        raw_items = fill_plan
    else:
        raw_items = []
    if not isinstance(raw_items, list):
        raw_items = []

    index = build_field_index(snapshot, profile)
    # Hallucination basis: exact snapshot field ids (+PROP keys). Skipped
    # only when no snapshot was given at all (nothing to compare against);
    # an empty-but-present snapshot flags every proposal, safely, as review.
    check_hallucinated = isinstance(snapshot, dict)
    snapshot_ids, snapshot_keys = _snapshot_id_sets(snapshot)
    valid_items = []
    stripped_locked = []
    dropped = []
    forced_review = []

    for raw in raw_items:
        if not isinstance(raw, dict):
            dropped.append({"item": raw, "reason": "not_an_object"})
            continue
        item = dict(raw)
        field_id = item.get("field_id")
        if not field_id or not str(field_id).strip():
            dropped.append({"item": raw, "reason": "missing_field_id"})
            continue
        field_id = str(field_id)
        item["field_id"] = field_id

        known = index.get(field_id)
        label = str(item.get("label") or "")
        if known is None and isinstance(snapshot, dict):
            # Unknown to the index: fall back to label-based lock check.
            if is_locked(field_id, label):
                stripped_locked.append(field_id)
                continue
        elif known is not None and known["locked"]:
            stripped_locked.append(field_id)
            continue
        elif known is None and is_locked(field_id, label):
            stripped_locked.append(field_id)
            continue

        if _is_empty_value(item.get("value")):
            dropped.append({"item": raw, "reason": "empty_value"})
            continue

        reasons = []
        if bool(item.get("needs_manual_review")):
            reasons.append("agent_flagged")

        if (check_hallucinated
                and field_id not in snapshot_ids
                and normalize_prop_key(field_id) not in snapshot_keys):
            reasons.append("unknown_field_id")

        sources = _as_list(item.get("source_url"))
        sources = [str(url).strip() for url in sources
                   if str(url).strip()]
        item["source_url"] = sources
        if not sources and not item.get("series_transferred"):
            reasons.append("missing_source")

        if known is not None and known["is_select"]:
            options = [_norm(option) for option in known["options"]]
            values = _as_list(item.get("value"))
            if not options:
                reasons.append("select_options_unknown")
            elif any(_norm(value) not in options for value in values):
                reasons.append("select_value_not_in_options")

        # Rule 6 (soft flag, never a strip/drop): a rich-text features
        # value shaped like a full description (<h2> sections, <table>,
        # or over-length) stays in the output but goes to human review.
        # Genuinely absent values never reach this point (dropped above).
        value = item.get("value")
        if (isinstance(value, str) and is_features_field(field_id, label)
                and known is not None and known.get("is_rich")):
            lowered = value.casefold()
            if ("<h2" in lowered or "<table" in lowered
                    or len(value) > FEATURES_MAX_CHARS):
                _flag_soft(item, reasons, FEATURES_REVIEW_REASON,
                           FEATURES_REVIEW_NOTE)
            # Rule 7 (soft flag): no sizes/dimensions in features.
            if _features_has_sizes(value):
                _flag_soft(item, reasons, FEATURES_SIZE_REVIEW_REASON,
                           FEATURES_SIZE_REVIEW_NOTE)
            # Rule 8 (soft flag): first <li> states the purpose.
            if "<li" in lowered:
                first_li = _features_first_li_text(value)
                if (first_li is not None and not first_li.casefold()
                        .startswith(FEATURES_FIRST_LI_PREFIX.casefold())):
                    _flag_soft(item, reasons,
                               FEATURES_FIRST_LI_REVIEW_REASON,
                               FEATURES_FIRST_LI_REVIEW_NOTE)

        # Rule 9 (soft flags, never a strip/drop): META template
        # trailers. Code-only match — the [INHERITED] checkbox twins
        # (same label, boolean values) never match these guards.
        # Genuinely absent values never reach this point (dropped above).
        if (isinstance(value, str) and value.strip()
                and is_meta_title_field(field_id)
                and not value.strip().casefold().endswith(
                    META_TITLE_SUFFIX.casefold())):
            _flag_soft(item, reasons, META_TITLE_REVIEW_REASON,
                       META_TITLE_REVIEW_NOTE)
        if (isinstance(value, str) and value.strip()
                and is_meta_description_field(field_id)
                and not value.strip().casefold().endswith(
                    META_DESCRIPTION_TRAILER.casefold())):
            _flag_soft(item, reasons, META_DESCRIPTION_REVIEW_REASON,
                       META_DESCRIPTION_REVIEW_NOTE)

        # Rules 10-11 (soft flags, never a strip/drop): DETAIL_TEXT
        # template guards. Field-identity match only (rule-9 style, no
        # is_rich basis) — PROP[468] and every other field never match
        # is_detail_text, so these guards cannot fire on them.
        # Genuinely absent values never reach this point (dropped above).
        if isinstance(value, str) and is_detail_text(field_id, label):
            is_compose = is_compose_snapshot(snapshot)
            # Rule 10 is the plain-card template: a compose snapshot
            # REQUIRES the advantages heading (rule 14 below), so
            # rule 10 never fires for it.
            if (not is_compose
                    and _detail_text_has_advantages(value)):
                _flag_soft(item, reasons,
                           DETAIL_TEXT_ADVANTAGES_REVIEW_REASON,
                           DETAIL_TEXT_ADVANTAGES_REVIEW_NOTE)
            if _spheres_list_has_lowercase(value):
                _flag_soft(item, reasons,
                           DETAIL_TEXT_LIST_CASE_REVIEW_REASON,
                           DETAIL_TEXT_LIST_CASE_REVIEW_NOTE)
            # Rule 14 (soft flag, never a strip/drop): fixed-spec
            # compose blocks (intro + marked note + two ul sections
            # + sizes h2 + table). Genuinely absent values never
            # reach this point (dropped above); non-compose
            # snapshots never match.
            if is_compose:
                name = card_name if card_name is not None \
                    else compose_card_name(snapshot)
                missing = _compose_missing_sections(value,
                                                    require_table_block,
                                                    name)
                if missing:
                    _flag_soft(item, reasons,
                               COMPOSE_SECTIONS_REVIEW_REASON,
                               COMPOSE_SECTIONS_REVIEW_NOTE
                               % ", ".join(missing))

        # Rule 12 (soft flags, never a strip/drop): PROP[506]
        # search-keywords guards. Quality floor only — no upper bar
        # (the owner wants as many sourced phrases as possible). The
        # keep+expand check uses the snapshot current value from the
        # field index (same known-field lookup as rule 6); an unknown
        # or empty current value does not fire. Genuinely absent values
        # never reach this point (dropped above). The META KEYWORDS
        # template row never matches is_keywords_field (pinned by test).
        if isinstance(value, str) and is_keywords_field(field_id, label):
            if len(_split_keywords(value)) < KEYWORDS_MIN_PHRASES:
                _flag_soft(item, reasons,
                           KEYWORDS_TOO_FEW_REVIEW_REASON,
                           KEYWORDS_TOO_FEW_REVIEW_NOTE)
            current = known.get("current") if known is not None else ""
            if isinstance(current, str) and current.strip():
                if _missing_existing_keywords(current, value):
                    _flag_soft(item, reasons,
                               KEYWORDS_MISSING_REVIEW_REASON,
                               KEYWORDS_MISSING_REVIEW_NOTE)

        item["confidence"] = _coerce_confidence(item.get("confidence"))
        if reasons:
            item["needs_manual_review"] = True
            forced_review.append({"field_id": field_id, "reasons": reasons})
        else:
            item["needs_manual_review"] = bool(item.get("needs_manual_review"))
        valid_items.append(item)

    return {
        "items": valid_items,
        "stripped_locked": stripped_locked,
        "dropped": dropped,
        "forced_review": forced_review,
    }
