"""Stage 4 hard validator for fill_plan items (stdlib only).

Rules (MAP.md Stage 4):
  1. Every non-empty fill_plan item MUST carry >= 1 source_url,
     otherwise the item is forced into needs_manual_review=true.
  2. Every select-field value MUST be one of that field's known options
     (snapshot <select> options first, category-profile examples as
     fallback), otherwise the item is forced into needs_manual_review=true.
  3. Locked fields (NAME, ARTICLE, BARCODE, CODE, STOCK) MUST never appear
     in a fill_plan: such items are stripped from the output entirely.
  4. Items with an empty value carry no proposal and are dropped.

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

# Locked by Russian label fragment (ARTICLE and BARCODE have no fixed input
# names on this site; STOCK matches quantity/remnant labels).
LOCKED_LABEL_SUBSTRINGS = (
    "артикул",
    "штрих",
    "barcode",
    "остаток",
    "количеств",
)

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


def is_locked(field_id, label="", snapshot_locked=False):
    """True when the field is a locked field (Decision #2)."""
    if snapshot_locked:
        return True
    if isinstance(field_id, str) and field_id in LOCKED_FIELD_IDS:
        return True
    low_label = _norm(label or "")
    return any(fragment in low_label for fragment in LOCKED_LABEL_SUBSTRINGS)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def build_field_index(snapshot=None, profile=None):
    """Index fillable fields by snapshot field_id.

    Returns {field_id: {"locked": bool, "is_select": bool,
                        "options": [raw option strings]}}.
    Option sources: snapshot <select> options (value + text) first,
    category-profile examples as fallback.
    """
    index = {}

    def ensure(field_id):
        return index.setdefault(field_id, {"locked": False,
                                           "is_select": False,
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
        field_type = str(field.get("type") or "")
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


def validate_fill_plan(fill_plan, snapshot=None, profile=None):
    """Validate a fill_plan dict (or bare item list).

    Returns {"items": [...], "stripped_locked": [...],
             "dropped": [{"item":..., "reason":...}],
             "forced_review": [{"field_id":..., "reasons":[...]}]}.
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

        sources = _as_list(item.get("source_url"))
        sources = [str(url).strip() for url in sources
                   if str(url).strip()]
        item["source_url"] = sources
        if not sources:
            reasons.append("missing_source")

        if known is not None and known["is_select"]:
            options = [_norm(option) for option in known["options"]]
            values = _as_list(item.get("value"))
            if not options:
                reasons.append("select_options_unknown")
            elif any(_norm(value) not in options for value in values):
                reasons.append("select_value_not_in_options")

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
