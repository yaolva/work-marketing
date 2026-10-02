#!/usr/bin/env python3
"""Extract structured field values from saved Bitrix admin card-edit pages.

Reads raw owner-supplied snapshots from knowledge/bootstrap/ (gitignored,
contains admin tokens) and writes sanitized category profiles to
knowledge/categories/<slug>.json (committed, token-free).

Parsing anchors (stable, per AGENTS.md pitfalls rule):
  - property rows: <tr ... id="tr_PROPERTY_<pid>"> + label in the first <td>
  - controls: input/select/textarea name attributes PROP[...], DETAIL_TEXT,
    IPROPERTY_TEMPLATES[...]; never cosmetic CSS classes.
  - description: <textarea name="DETAIL_TEXT" id="bxed_DETAIL_TEXT"> (HTML-escaped)

Usage:
  python3 tools/extract_cards.py [--raw-out /tmp/...] [--check-only]
"""
import glob
import html as H
import json
import os
import re
import sys
from urllib.parse import urlparse, parse_qs

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOOT15 = os.path.join(REPO, "knowledge", "bootstrap",
                      "база знаний", "15 удачных примеров заполненных карточек")
BOOT5 = os.path.join(REPO, "knowledge", "bootstrap",
                     "база знаний", "5 карточек других категорий")
# Owner-saved clamp card pages (parent + modifications, gitignored admin
# HTML like the bootstrap dirs above): the evidence source for the
# "clamps" profile. Files sit directly in the dir (no per-card subdirs).
CLAMPS_DIR = os.path.join(REPO, "Родитель+модификации")
# Owner-saved twistlock card pages (5 fully-filled cards, gitignored admin
# HTML like the dirs above): the evidence source for the "twistlocks"
# profile. Files sit directly in the dir (no per-card subdirs).
TWISTLOCKS_DIR = os.path.join(REPO, "5 карточек твистлоки")
OUTDIR = os.path.join(REPO, "knowledge", "categories")

# Admin host/tokens must NEVER reach committed artifacts. The admin host is
# derived at runtime from the parsed form action (never written literally
# here), plus generic token/path fragments.
DENY_FRAGMENTS = ["sessid", "phpsessid", "bitrix/admin", "bx_user_id",
                  "bx_user_", "autologin", "password", "clients-cdnnow"]

# ---------------------------------------------------------------- groups
# Matched against the product NAME (from <title>), first hit wins.
GROUPS = [
    ("fasteners", "Крепёж (болты)",
     ["Т-образной головкой", "UNC 1 1/2", "UNC 1 1_2_"]),
    ("drills", "Свёрла и наборы свёрл",
     ["Сверло по металлу 13,8", "Сверло по металлу 2,6", "Набор сверл"]),
    ("cutting", "Резка (пильные диски, полотна)",
     ["Диск пильный", "Полотна по дереву"]),
    ("chemistry", "Химия (клеи, монтажная пена)",
     ["Клей ПВА", "Клей эпоксидный", "Пена монтажная"]),
    ("hand-tools", "Ручной инструмент и измерения",
     ["Заклепочник", "Пистолет скелетный", "Пресс-клещи",
      "Уровень алюминиевый", "Рулетка", "Штангенциркуль"]),
    ("clamps", "Хомуты и зажимы",
     ["хомут", "зажим"]),
    ("twistlocks", "Твистлоки и крепления для контейнеров",
     ["твистлок"]),
    ("misc-consumables", "Разное (расходники, защита, маркировка)",
     ["Корщетка", "Трубка термоусадочная", "Маркер перманентный",
      "Очки монтажника"]),
]

# ---------------------------------------------------------------- owner fields
# kind "prop" matches a property-row label; "special" is a fixed control.
OWNER_FIELDS = [
    {"name": "Бренд", "kind": "prop", "label": "Бренд"},
    {"name": "Длина (мм)", "kind": "prop", "label": "Длина (мм)"},
    {"name": "Рабочая длина (мм)", "kind": "prop", "label": "Рабочая длина (мм)"},
    {"name": "Диаметр (мм)", "kind": "prop", "label": "Диаметр (мм)"},
    {"name": "DIN", "kind": "prop", "label": "DIN"},
    {"name": "ГОСТ", "kind": "prop", "label": "ГОСТ"},
    {"name": "ISO", "kind": "prop", "label": "ISO"},
    {"name": "Шаг резьбы (мм)", "kind": "prop", "label": "Шаг резьбы (мм)"},
    {"name": "Форма головки", "kind": "prop", "label": "Форма головки"},
    {"name": "Единицы измерения", "kind": "prop", "label": "Единицы измерения"},
    {"name": "Вес (г)", "kind": "prop", "label": "Вес (г)"},
    {"name": "Материал", "kind": "prop", "label": "Материал"},
    {"name": "Полное описание", "kind": "special", "code": "DETAIL_TEXT"},
    {"name": "Особенности товара", "kind": "prop", "label": "Особенности товара"},
    {"name": "Шаблон META KEYWORDS", "kind": "special",
     "code": "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]"},
    {"name": "Ключевики для поиска", "kind": "prop", "label": "Ключевики для поиска"},
]

# Dealer plate ("Официальный дилер ...") prepended to the Особенности
# value on some cards (same banner fragment atop every affected card's
# value). Owner decision: profiles must carry ONLY the body text under
# the plate, so the plate is stripped at extraction time for all cards.
DEALER_PLATE_OPEN = '<div style="margin-top:12px;border:1px solid #dcdcdc;'

EX_TRIM = 400  # max chars per committed example


def strip_dealer_plate(html_text):
    """Remove the leading dealer-plate banner, keep the body text under it.

    The plate is a <div> tree (brand line + warranty line + certificate
    links) sitting before the real <ul> body. Inner <div>s nest, so the
    plate end is found by depth-counting div tags from the plate opening
    tag to its matching closer; one following <br> (plate/body separator)
    is dropped too. Text without the plate marker returns unchanged; an
    unbalanced fragment is left untouched rather than guessed at.
    """
    start = html_text.find(DEALER_PLATE_OPEN)
    if start == -1:
        return html_text
    depth = 0
    tag_re = re.compile(r"</?div\b[^>]*>", re.I)
    for m in tag_re.finditer(html_text, start):
        if m.group(0).startswith("</"):
            depth -= 1
        else:
            depth += 1
        if depth == 0:
            tail = re.sub(r"^\s*(<br\s*/?>\s*)*", "", html_text[m.end():])
            return (html_text[:start] + tail).strip()
    return html_text


def clean_label(raw):
    txt = re.sub(r"<[^>]+>", "", raw)
    txt = H.unescape(txt).strip()
    txt = re.sub(r"^.*\u00a0", "", txt)  # strip BX.hint_replace(...); prefix
    return txt.strip().rstrip(":").strip()


def attrs(tag):
    return dict(re.findall(r'(\w[\w\-]*)\s*=\s*"([^"]*)"', tag))


def real_key(pid, name):
    """Return the row key if this PROP input name is a stored row (not a template)."""
    m = re.match(r"PROP\[%s\]\[([^\]]*)\](?:\[VALUE\])?$" % re.escape(pid), name or "")
    if not m:
        return None
    key = m.group(1)
    if not key or ":" not in key:
        return None  # n0 / n'+MV_...' JS templates
    if key.startswith(("n", "+", "'")):
        return None
    return key


def parse_card(path):
    raw = open(path, encoding="utf-8", errors="replace").read()
    card = {"file": os.path.basename(os.path.dirname(path)), "props": {}}

    m = re.search(r"<title>(.*?)</title>", raw, re.S)
    title = H.unescape(m.group(1)).strip() if m else ""
    name = re.sub(r"^Продукция:\s*Товар:\s*", "", title)
    name = re.sub(r"\s*-\s*Редактирование\s*-\s*.*$", "", name)
    card["product_name"] = name

    m = re.search(r'<input[^>]*name="ID"[^>]*>', raw)
    card["card_id"] = H.unescape(attrs(m.group(0)).get("value", "")) if m else ""
    m = re.search(r'<form[^>]*action="([^"]+)"', raw)
    card["iblock"] = {"id": None, "type": None}
    if m:
        # domain stripped on purpose: only the numeric iblock id + type are kept
        qs = parse_qs(urlparse(H.unescape(m.group(1))).query)
        card["iblock"] = {"id": qs.get("IBLOCK_ID", [None])[0],
                          "type": qs.get("type", [None])[0]}
    for fld, code in (("element_name", "NAME"), ("symbolic_code", "CODE"),
                      ("tags", "TAGS")):
        m = re.search(r'<input[^>]*name="%s"[^>]*>' % code, raw)
        card[fld] = H.unescape(attrs(m.group(0)).get("value", "")) if m else ""

    m = re.search(r'<textarea[^>]*name="DETAIL_TEXT"[^>]*>(.*?)</textarea>',
                  raw, re.S)
    card["detail_text_html"] = H.unescape(m.group(1)).strip() if m else ""

    m = re.search(r'<textarea[^>]*name="IPROPERTY_TEMPLATES\[ELEMENT_META_KEYWORDS\]\[TEMPLATE\]"[^>]*>(.*?)</textarea>', raw, re.S)
    card["meta_keywords_template"] = H.unescape(m.group(1)).strip() if m else ""
    m = re.search(r'<div id="result_IPROPERTY_TEMPLATES_ELEMENT_META_KEYWORDS">(.*?)</div>', raw, re.S)
    card["meta_keywords_rendered"] = H.unescape(
        re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""

    # ---- property rows
    starts = [(m.group(1), m.start())
              for m in re.finditer(r'<tr[^>]*id="tr_PROPERTY_(\d+)"', raw)]
    for idx, (pid, pos) in enumerate(starts):
        end = starts[idx + 1][1] if idx + 1 < len(starts) else len(raw)
        chunk = raw[pos:end]
        m = re.search(r'<td[^>]*adm-detail-content-cell-l"[^>]*>(.*?)</td>',
                      chunk, re.S)
        label = clean_label(m.group(1)) if m else ("?" + pid)
        prop = {"pid": pid, "label": label, "values": [], "control": None,
                "options": []}

        spans = {}
        for m in re.finditer(r'<span id="sp_[0-9a-f]+_([^"]+)">([^<]*)</span>',
                             chunk):
            if m.group(2).strip():
                spans[H.unescape(m.group(1))] = H.unescape(m.group(2)).strip()

        for m in re.finditer(r"<input[^>]*>", chunk):
            a = attrs(m.group(0))
            nm = H.unescape(a.get("name", ""))
            if not nm.startswith("PROP[%s]" % pid):
                continue
            key = real_key(pid, nm)
            if key is None:
                continue
            val = H.unescape(a.get("value", ""))
            if a.get("type") == "checkbox":
                if "checked" in m.group(0):
                    prop["control"] = "checkbox"
                    prop["values"].append(
                        {"key": key, "value": val, "via": "checkbox"})
            elif a.get("type") == "hidden" and nm.endswith("[VALUE]"):
                continue  # editor carrier, real text is in the textarea
            elif val != "":
                if key in spans:
                    prop["control"] = "element_link"
                    prop["values"].append(
                        {"key": key, "value": spans[key],
                         "element_id": val, "via": "element_link"})
                else:
                    prop["control"] = prop["control"] or "text"
                    prop["values"].append(
                        {"key": key, "value": val, "via": "text"})

        for m in re.finditer(r'<select[^>]*name="PROP\[%s\][^"]*"[^>]*>(.*?)</select>' % re.escape(pid), chunk, re.S):
            prop["control"] = "select"
            for o in re.finditer(
                    r'<option value="([^"]*)"([^>]*)>(.*?)</option>',
                    m.group(1), re.S):
                txt = H.unescape(re.sub(r"<[^>]+>", "", o.group(3))).strip()
                prop["options"].append(txt)
                if "selected" in o.group(2) and o.group(1) != "":
                    prop["values"].append({"key": "selected", "value": txt,
                                           "via": "select"})

        m = re.search(r'<textarea[^>]*name="PROP_%s__[^"]*"[^>]*>(.*?)</textarea>' % re.escape(pid), chunk, re.S)
        if m:
            txt = H.unescape(m.group(1)).strip()
            if label == "Особенности товара":
                # root-cause fix: drop the dealer-plate banner, keep only
                # the body text under it (owner decision, all cards)
                txt = strip_dealer_plate(txt)
            if txt:
                prop["control"] = "html_text"
                prop["values"].append({"key": "text", "value": txt,
                                       "via": "html_text"})

        if re.search(r"Только числовые значения", chunk) and prop["control"] == "text":
            prop["control"] = "number"
        card["props"].setdefault(pid, prop)
    return card, raw


def trim(val):
    val = re.sub(r"\s+", " ", val).strip()
    if len(val) > EX_TRIM:
        return {"example": val[:EX_TRIM].rstrip() + " …", "truncated": True}
    return {"example": val, "truncated": False}


def build_profiles(cards):
    assisted = []
    for slug, category, needles in GROUPS:
        members = [c for c in cards
                   if any(ndl.casefold() in c["product_name"].casefold()
                          for ndl in needles)]
        assisted.append((slug, category, members))
    assigned = [id(c) for _, _, ms in assisted for c in ms]
    unassigned = [c["product_name"] for c in cards if id(c) not in assigned]
    if unassigned:
        print("UNASSIGNED:", unassigned)
        sys.exit(1)
    if len(assigned) != len(set(assigned)):
        print("DOUBLE ASSIGNMENT"); sys.exit(1)

    profiles = []
    # global label -> pid fallback (a group's pages may not render a row at
    # all: Bitrix shows different property subsets per section)
    global_pid = {}
    for c in cards:
        for pid, p in c["props"].items():
            global_pid.setdefault(p["label"], pid)
    for slug, category, members in assisted:
        by_label = {}
        for c in members:
            for pid, p in c["props"].items():
                by_label.setdefault(p["label"], []).append((c, p))
        fields = []
        for spec in OWNER_FIELDS:
            if spec["kind"] == "special":
                if spec["code"] == "DETAIL_TEXT":
                    vals = [(c, c["detail_text_html"]) for c in members
                            if c["detail_text_html"]]
                    f = {"name": spec["name"], "code": "DETAIL_TEXT",
                         "value_type": "html_text",
                         "filled_in": "%d/%d" % (len(vals), len(members))}
                else:
                    vals = [(c, c["meta_keywords_template"]) for c in members
                            if c["meta_keywords_template"]]
                    f = {"name": spec["name"], "code": spec["code"],
                         "value_type": "template_text",
                         "filled_in": "%d/%d" % (len(vals), len(members))}
                    if any("{=" in v for _, v in vals):
                        f["note"] = ("One or more cards still carry the "
                                     "unedited default template placeholder "
                                     "({=...}); not real keywords.")
                seen, exs = set(), []
                for _, v in vals:
                    t = trim(v)
                    if t["example"] not in seen:
                        seen.add(t["example"])
                        exs.append(t["example"])
                    if len(exs) == 5:
                        break
                f["examples"] = exs
                if not vals:
                    f["absent_for_category"] = True
                fields.append(f)
                continue
            hits = by_label.get(spec["label"], [])
            filled = [(c, p) for c, p in hits if p["values"]]
            pids = sorted({p["pid"] for _, p in hits})
            if not pids and spec["label"] in global_pid:
                pids = [global_pid[spec["label"]]]
            ctrls = sorted({p["control"] for _, p in filled if p["control"]})
            f = {"name": spec["name"],
                 "code": "PROP[%s]" % (pids[0] if pids else "?"),
                 "value_type": ctrls[0] if ctrls else "unknown",
                 "filled_in": "%d/%d" % (len(filled), len(members))}
            seen, exs = set(), []
            for _, p in filled:
                for v in p["values"]:
                    t = trim(v["value"])
                    if t["example"] not in seen:
                        seen.add(t["example"])
                        exs.append(t["example"])
                    if len(exs) == 5:
                        break
                if len(exs) == 5:
                    break
            f["examples"] = exs
            if not filled:
                f["absent_for_category"] = True
            fields.append(f)

        # extra structured fields filled in >= half of the group cards
        owner_labels = {s["label"] for s in OWNER_FIELDS if s["kind"] == "prop"}
        extra = []
        for label, hits in sorted(by_label.items()):
            if label in owner_labels:
                continue
            filled = [(c, p) for c, p in hits if p["values"]]
            if len(filled) * 2 < len(members):
                continue
            p = hits[0][1]
            seen, exs = set(), []
            for _, pp in filled:
                for v in pp["values"]:
                    t = trim(v["value"])
                    if t["example"] not in seen:
                        seen.add(t["example"])
                        exs.append(t["example"])
                    if len(exs) == 3:
                        break
                if len(exs) == 3:
                    break
            ctrl = filled[0][1]["control"] if filled else p["control"]
            extra.append({"label": label, "code": "PROP[%s]" % p["pid"],
                          "value_type": ctrl or "unknown",
                          "filled_in": "%d/%d" % (len(filled), len(members)),
                          "examples": exs})
        profiles.append({
            "slug": slug, "category": category,
            "card_count": len(members),
            "cards": [c["product_name"] for c in members],
            "iblock": {"id": members[0]["iblock"]["id"],
                       "type": members[0]["iblock"]["type"]},
            "fields": fields,
            "extra_fields": extra,
            "source_hints": {
                "discovery": "Search engines (mostly Google) — per owner note; "
                             "she finds her sources via web search.",
                "domains_in_pages": [],
                "note": "No supplier/manufacturer/source URLs appear in the "
                        "saved admin pages (checked DETAIL_TEXT, features and "
                        "search-keyword fields of all cards); the only URL "
                        "found is a CDN image host, not a data source, and is "
                        "deliberately not recorded here.",
            },
        })
    return profiles


def sanitize_check(obj, extra=()):
    blob = json.dumps(obj, ensure_ascii=False).lower()
    bad = [d for d in list(DENY_FRAGMENTS) + [e.lower() for e in extra]
           if d and d in blob]
    return bad


def main():
    check_only = "--check-only" in sys.argv
    files = []
    for base in (BOOT15, BOOT5):
        files += sorted(glob.glob(os.path.join(base, "*", "*.html")))
    # Clamp evidence pages live directly in CLAMPS_DIR (no per-card
    # subdirs); skipped silently when the gitignored dir is absent so
    # behavior on the bootstrap dirs stays identical.
    if os.path.isdir(CLAMPS_DIR):
        files += sorted(glob.glob(os.path.join(CLAMPS_DIR, "*.html")))
    # Twistlock evidence pages live directly in TWISTLOCKS_DIR (no
    # per-card subdirs); skipped silently when the gitignored dir is
    # absent so behavior on the other dirs stays identical.
    if os.path.isdir(TWISTLOCKS_DIR):
        files += sorted(glob.glob(os.path.join(TWISTLOCKS_DIR, "*.html")))
    print("pages found: %d" % len(files))
    cards, raws = [], {}
    for path in files:
        card, raw = parse_card(path)
        cards.append(card)
        raws[card["product_name"]] = raw
        nfilled = sum(1 for p in card["props"].values() if p["values"])
        print("  id=%s props_filled=%d :: %s"
              % (card["card_id"], nfilled, card["product_name"][:70]))
    print("iblocks seen: %s"
          % sorted({(c["iblock"]["id"], c["iblock"]["type"]) for c in cards}))

    profiles = build_profiles(cards)

    # ---- sanity: 16 owner fields in every profile; examples verbatim
    errors = []
    for prof in profiles:
        names = [f["name"] for f in prof["fields"]]
        if len(names) != 16 or set(names) != {s["name"] for s in OWNER_FIELDS}:
            errors.append("%s: owner-field set mismatch" % prof["slug"])
        members = [c for c in cards if c["product_name"] in prof["cards"]]
        pool = " ".join(
            re.sub(r"\s+", " ", H.unescape(r)) for r in
            [raws[c["product_name"]] for c in members])
        for f in prof["fields"] + prof["extra_fields"]:
            for ex in f.get("examples", []):
                probe = ex[:-2].strip() if ex.endswith(" …") else ex
                if probe and probe not in pool:
                    errors.append("%s/%s: example not verbatim: %.60s"
                                  % (prof["slug"], f.get("name",
                                                         f.get("label")), ex))
    # extra = admin hosts seen in the raw pages (runtime-derived, never literal)
    hosts = set()
    for path in files:
        m = re.search(r'<form[^>]*action="(https?://[^"]+)"',
                      open(path, encoding="utf-8", errors="replace").read())
        if m:
            hosts.add(urlparse(H.unescape(m.group(1))).netloc)
    bad = sanitize_check(profiles, extra=hosts)
    if bad:
        errors.append("DENYLIST hit in profiles: %s" % bad)

    total_ex = sum(len(f.get("examples", []))
                   for p in profiles for f in p["fields"])
    print("profiles: %d, owner-field examples total: %d" % (len(profiles),
                                                            total_ex))
    if errors:
        print("CHECK FAIL:")
        for e in errors:
            print("  " + e)
        sys.exit(2)
    print("CHECK PASS: 16 fields/profile present-or-absent, "
          "examples verbatim, denylist clean")

    if check_only:
        return
    os.makedirs(OUTDIR, exist_ok=True)
    for prof in profiles:
        path = os.path.join(OUTDIR, prof["slug"] + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(prof, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("wrote", path)


if __name__ == "__main__":
    main()
