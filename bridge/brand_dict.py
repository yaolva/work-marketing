"""Brand dictionary: learn owner-entered brand name -> element id pairs.

Goal: eventually fill the element-link "Brand" property (PROP[32] in the
drills contract, value_type element_link) with a numeric element id,
learned from cards where the owner already entered the brand manually.

Real widget layout (proven by the saved AS-1050 DOM, NOT hidden+display
inputs): a visible text input named PROP[32][...] holding ONLY the numeric
element id, a "..." picker button, and a sibling <span id="sp_..."> with
the human-readable brand name. The snapshot captures the id in `value`
(type 'text', note 'linked/search...') and — since userscript v1.2.2 —
the span text in `display_value`.

Harvest rule (server-side at snapshot-accept time): a brand field whose
value is a numeric id != 0 AND whose display_value is non-empty yields an
upsert of name -> id. Wood side: a fill_plan item for a brand field whose
proposed text matches the dictionary (case-insensitive, exact after
strip) gets the numeric id attached as `value_id`, which the userscript
element-link writer already knows how to apply.

Stdlib only (runs both container-side in server.py and host-side in
host_executor.py). Never raises on bad shapes: corrupt/missing dict file
means "empty dict", unparseable fields are skipped.
"""

import json
import os
import re
import tempfile
from datetime import datetime, timezone

BRAND_DICT_FILENAME = "brand_dict.json"

_PROP_NUM_RE = re.compile(r"^PROP\[(\d+)\]")
_NUMERIC_ID_RE = re.compile(r"^\d+$")

# Snapshot key carrying the widget's display name (userscript v1.2.2+).
DISPLAY_VALUE_KEY = "display_value"


def utcnow_iso():
    return datetime.now(timezone.utc).isoformat()


def snapshot_prop_code(field_id):
    """Canonical PROP code: PROP[32][267582:32] -> PROP[32]."""
    if not isinstance(field_id, str) or not field_id:
        return ""
    match = _PROP_NUM_RE.match(field_id)
    if match:
        return "PROP[%s]" % match.group(1)
    return field_id


def is_brand_field(field):
    """True when a snapshot field entry is the Brand element-link field.

    Label-based ('бренд' substring, case-insensitive) so other categories
    with a different brand PROP code still match; PROP[32] exact-code as
    the drills-contract fallback for relabeled snapshots.
    """
    if not isinstance(field, dict):
        return False
    label = str(field.get("label") or "").casefold()
    if "бренд" in label or "brand" in label:
        return True
    return snapshot_prop_code(field.get("field_id")) == "PROP[32]"


def _as_id(raw):
    text = str(raw).strip() if raw is not None else ""
    if _NUMERIC_ID_RE.match(text) and text != "0":
        return int(text)
    return None


def harvest_pairs(fields):
    """Extract [(brand_name, element_id)] from snapshot field entries.

    Needs BOTH halves: numeric id in `value` and non-empty display text
    in `display_value`. Entries with id "0"/"" or empty display text are
    skipped (owner hasn't entered a brand there).
    """
    pairs = []
    if not isinstance(fields, list):
        return pairs
    for field in fields:
        if not isinstance(field, dict):
            continue
        if not is_brand_field(field):
            continue
        element_id = _as_id(field.get("value"))
        if element_id is None:
            continue
        name = str(field.get(DISPLAY_VALUE_KEY) or "").strip()
        if not name:
            continue
        pairs.append((name, element_id))
    return pairs


def _norm_name(name):
    return " ".join(str(name or "").casefold().split())


def find_key(brands, name):
    """Existing dict key matching name case-insensitively, else None."""
    want = _norm_name(name)
    if not want or not isinstance(brands, dict):
        return None
    for key in brands:
        if _norm_name(key) == want:
            return key
    return None


def upsert_brand(brands, name, element_id):
    """Upsert name -> id; returns True when the dict changed.

    First-seen display casing is preserved; a changed id overwrites the
    old one and refreshes updated_at.
    """
    if not isinstance(brands, dict):
        return False
    name = str(name or "").strip()
    if not name or element_id is None:
        return False
    key = find_key(brands, name)
    stamp = utcnow_iso()
    if key is None:
        brands[name] = {"id": element_id, "updated_at": stamp}
        return True
    entry = brands.get(key)
    if not isinstance(entry, dict) or entry.get("id") != element_id:
        brands[key] = {"id": element_id, "updated_at": stamp}
        return True
    return False


def load_brand_dict(path):
    """Load {"brands": {...}}; missing/corrupt file -> empty dict."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {"brands": {}}
    if not isinstance(data, dict):
        return {"brands": {}}
    brands = data.get("brands")
    if not isinstance(brands, dict):
        return {"brands": {}}
    clean = {}
    for key, entry in brands.items():
        if not isinstance(key, str) or not key.strip():
            continue
        if isinstance(entry, dict):
            element_id = _as_id(entry.get("id"))
        else:  # tolerate the flat {"RUKO": 123} shape too
            element_id = _as_id(entry)
        if element_id is None:
            continue
        stamp = entry.get("updated_at") if isinstance(entry, dict) else None
        clean[key] = {"id": element_id,
                      "updated_at": stamp or utcnow_iso()}
    return {"brands": clean}


def save_brand_dict(path, data):
    """Atomic write (tmp + replace); creates parent dirs as needed."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".tmp-",
                                    suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def harvest_payload(payload, dict_path):
    """Harvest brand pairs from a snapshot payload into the dict file.

    Returns {"added": n, "updated": m, "pairs": [(name, id)]}. Saves the
    file only when something changed (no empty-file churn). Never raises:
    any OSError degrades to a zero-change report.
    """
    fields = payload.get("fields", []) if isinstance(payload, dict) else []
    pairs = harvest_pairs(fields)
    if not pairs:
        return {"added": 0, "updated": 0, "pairs": []}
    try:
        data = load_brand_dict(dict_path)
    except Exception:
        data = {"brands": {}}
    brands = data["brands"]
    added, updated = 0, 0
    for name, element_id in pairs:
        key = find_key(brands, name)
        is_new = key is None
        try:
            changed = upsert_brand(brands, name, element_id)
        except Exception:
            continue
        if changed:
            if is_new:
                added += 1
            else:
                updated += 1
    if added or updated:
        try:
            save_brand_dict(dict_path, data)
        except OSError:
            return {"added": 0, "updated": 0, "pairs": pairs}
    return {"added": added, "updated": updated, "pairs": pairs}


def brand_id_for(name, data):
    """Numeric element id for a brand name (case-insensitive), else None."""
    brands = data.get("brands") if isinstance(data, dict) else None
    if not isinstance(brands, dict):
        return None
    key = find_key(brands, name)
    if key is None:
        return None
    entry = brands.get(key)
    if not isinstance(entry, dict):
        return None
    element_id = _as_id(entry.get("id"))
    return element_id


def snapshot_field_by_id(fields, field_id):
    for field in fields or []:
        if isinstance(field, dict) and field.get("field_id") == field_id:
            return field
    return None


def attach_brand_ids(items, snapshot_fields, data):
    """Attach value_id to brand-field items whose text matches the dict.

    Returns (new_items, attached_count). Items are copied, never mutated;
    an item that already carries a usable value_id keeps it. Non-brand
    fields and names absent from the dictionary pass through untouched,
    so behavior without a dictionary entry stays exactly as today.
    """
    brands = data.get("brands") if isinstance(data, dict) else None
    if not isinstance(brands, dict) or not brands:
        return list(items or []), 0
    out, attached = [], 0
    for item in items or []:
        if not isinstance(item, dict):
            out.append(item)
            continue
        new_item = dict(item)
        snap_field = snapshot_field_by_id(snapshot_fields,
                                          new_item.get("field_id"))
        if snap_field is not None and is_brand_field(snap_field):
            if _as_id(new_item.get("value_id")) is None:
                proposed = new_item.get("value")
                if isinstance(proposed, list):
                    proposed = proposed[0] if proposed else ""
                element_id = brand_id_for(
                    str(proposed or "").strip(), data)
                if element_id is not None:
                    new_item["value_id"] = element_id
                    attached += 1
        out.append(new_item)
    return out, attached
