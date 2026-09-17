#!/usr/bin/env python3
"""Render Stage-4 live-run results as mock Bitrix admin edit forms.

Reads the LIVE RUN snapshots (knowledge/pipeline/requests/<request_id>.json,
payload: card_id + fields[] with field_id/label/type/value/locked/options)
and the matching fill plans (knowledge/pipeline/results/<request_id>.json,
same request_id prefix; items with field_id/value/source_url/confidence/
needs_manual_review/note) and writes docs/stage4-preview.html — a single
self-contained offline page (inline CSS + tiny inline tab JS, no external
assets) that shows each of the 10 real drills cards "as if open in the admin
edit form", with the AI proposals inline.

Layout reuses the Stage-3 admin mock (tools/render_admin_view.py: tab order,
two-column field tables, lock glyph, rich-text sanitizer); only cards with
full snapshots are included (MIN_FIELDS filter drops synthetic/empty
requests such as 286506/90010x/nocard without hardcoding card ids).

Row policy per card and tab:
  - plain (non-proposal) fields first in snapshot order, proposals last;
  - proposal rows: light-yellow cell, current value control on top,
    proposal block below (Stage-5-style checkbox, checked unless
    needs_manual_review; blue "AI" badge + confidence; yellow
    "ручная проверка" badge when needs_manual_review; inline source
    links; agent note);
  - already-filled plain rows: light-green cell;
  - locked rows: grey + lock glyph, controls disabled.
All controls are read-only/disabled: pure visual mock, like Stage 3.

The generated HTML is a local artifact (contains live public source URLs)
and stays gitignored; only this script is committed.

Usage:
  python3 tools/render_stage4_preview.py
"""
import glob
import html as H
import json
import os
import re
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
from render_admin_view import (  # noqa: E402
    CSS as ADMIN_CSS,
    JS as ADMIN_JS,
    LOCKED_CODES,
    LOCKED_HINT,
    LOCKED_TITLE,
    LOCK_GLYPH,
    sanitize_fragment,
)

REPO = os.path.dirname(TOOLS)
REQDIR = os.path.join(REPO, "knowledge", "pipeline", "requests")
RESDIR = os.path.join(REPO, "knowledge", "pipeline", "results")
OUTPATH = os.path.join(REPO, "docs", "stage4-preview.html")

# Full card snapshots carry hundreds of fields; synthetic/empty requests
# (286506, 90010x, nocard) carry <= 15. Threshold, not an id list.
MIN_FIELDS = 50

TAB_ORDER = ["Товар", "Файлы и Характеристики", "Описание", "SEO",
             "Доп. свойства"]
OTHER_TAB = "Прочее"  # snapshot fields with tab=None land here

CHECKED = {"y", "1", "true"}
# Plain-text currents treated as "not filled" for green highlighting
# (zero weight/length placeholders the agent was asked to fill).
EMPTY_VALUES = {"", "0", "0.00", "0.0"}

FALLBACK_LABELS = {
    "DETAIL_TEXT": "Детальное описание:",
    "DETAIL_TEXT_TYPE": "Тип детального описания:",
    "PREVIEW_TEXT": "Текст анонса:",
    "PREVIEW_TEXT_TYPE": "Тип текста анонса:",
}


def clean_label(label, field_id):
    """Snapshot label as seen in the real admin.

    The userscript captures the raw cell HTML, so characteristic labels
    carry a BX.hint_replace(...) prefix; the visible admin text is what
    follows the last ');'. A few editor/hidden fields captured a stray
    <script> instead — those get a fixed fallback by field_id.
    """
    text = str(label or "").strip()
    if text.startswith("BX.hint_replace"):
        text = text.rsplit(");", 1)[-1].strip()
    if text.startswith("BX.") or not text:
        text = FALLBACK_LABELS.get(field_id, field_id)
    return text


def is_checked(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in CHECKED


def is_filled(field):
    """True when the snapshot field already carries a real current value."""
    value = field.get("value")
    ftype = field.get("type")
    if ftype == "checkbox":
        return is_checked(value)
    if value is None or isinstance(value, bool):
        return bool(value)
    if isinstance(value, (list, tuple)):
        return len(value) > 0
    text = str(value).strip()
    if ftype in ("radio", "hidden", "file"):
        return bool(text)
    return text not in EMPTY_VALUES


def option_text(field, value):
    """Resolve a select option value to its visible text (fallback: value)."""
    for opt in field.get("options") or []:
        if isinstance(opt, dict):
            if str(opt.get("value")) == str(value):
                return str(opt.get("text") or value)
        elif str(opt) == str(value):
            return str(opt)
    return str(value)


def selected_texts(field):
    value = field.get("value")
    vals = value if isinstance(value, (list, tuple)) else [value]
    return [option_text(field, v) for v in vals
            if v is not None and str(v).strip()]


def render_current(field):
    """Read-only admin-style control carrying the snapshot current value."""
    ftype = field.get("type")
    value = field.get("value")
    if ftype == "checkbox":
        checked = " checked" if is_checked(value) else ""
        return '<input type="checkbox" disabled%s>' % checked
    if ftype == "select":
        shown = ", ".join(selected_texts(field)) or "(не установлено)"
        return ('<select disabled><option selected>%s</option></select>'
                % H.escape(shown))
    if ftype == "select-multiple":
        shown = ", ".join(selected_texts(field)) or "(не установлено)"
        return ('<select disabled><option selected>%s</option></select>'
                % H.escape(shown))
    if ftype == "file":
        if value is None or not str(value).strip():
            return '<span class="nofile">(нет файла)</span>'
        return ('<span class="havefile">прикреплён файл (ID %s)</span>'
                % H.escape(str(value)))
    if ftype == "radio":
        shown = str(value).strip() if value else "(не выбрано)"
        return '<span class="radioval">%s</span>' % H.escape(shown)
    text = "" if value is None else str(value)
    if ftype == "textarea" or len(text) > 90:
        if text.lstrip().startswith("<"):
            return ('<div class="bx-editor"><div class="bx-ed-body">%s'
                    '</div></div>' % sanitize_fragment(text))
        return '<textarea rows="2" readonly>%s</textarea>' % H.escape(text)
    return '<input type="text" size="30" readonly value="%s">' % H.escape(
        text, quote=True)


def render_proposed(field, item):
    """Read-only control carrying the AI proposal value."""
    ftype = (field or {}).get("type")
    value = item.get("value")
    text = "" if value is None else str(value)
    if ftype == "checkbox":
        checked = " checked" if is_checked(value) else ""
        return ('<span class="radioval">предложено: %s</span> '
                '<input type="checkbox" disabled%s>'
                % ("да" if checked else "нет", checked))
    if ftype in ("select", "select-multiple"):
        vals = value if isinstance(value, (list, tuple)) else [value]
        shown = ", ".join(option_text(field, v) for v in vals)
        return ('<select disabled><option selected>%s</option></select>'
                % H.escape(shown))
    if text.lstrip().startswith("<"):
        return ('<div class="bx-editor ai-ed"><div class="bx-ed-body">%s'
                '</div></div>' % sanitize_fragment(text))
    if len(text) > 90:
        return '<textarea rows="3" readonly>%s</textarea>' % H.escape(text)
    return '<input type="text" size="30" readonly value="%s">' % H.escape(
        text, quote=True)


def esc_sources(item):
    """Inline source links; empty list renders as an explicit no-source note."""
    urls = item.get("source_url") or []
    if isinstance(urls, str):
        urls = [urls]
    urls = [u for u in (str(u).strip() for u in urls) if u]
    if not urls:
        return '<span class="nosrc">без источника</span>'
    return " ".join(
        '<a href="%s" target="_blank" rel="noopener" title="%s">[%d]</a>'
        % (H.escape(u, quote=True), H.escape(u, quote=True), i)
        for i, u in enumerate(urls, 1))


def render_proposal_row(card, field, item):
    fid = item["field_id"]
    conf = item.get("confidence", 0.0)
    try:
        conf = float(conf)
    except (TypeError, ValueError):
        conf = 0.0
    review = bool(item.get("needs_manual_review"))
    note = item.get("note") or "; ".join(item.get("reasons") or [])
    cur = "" if field.get("value") is None else str(field.get("value"))
    same = cur.strip() == str(item.get("value")).strip() and cur.strip()
    label = clean_label(field.get("label"), fid)
    checked = "" if review else " checked"
    badges = ('<span class="badge ai-badge">AI</span> '
              '<span class="conf" title="уверенность предложения">%.2f</span>'
              % conf)
    if review:
        badges += ' <span class="badge review-badge">ручная проверка</span>'
    same_html = ('<div class="ai-same">совпадает с текущим значением</div>'
                 if same else "")
    code = re.sub(r"\[\w+\]$", "", fid)  # PROP[30][n0] -> PROP[30]
    locked = is_locked(field, code)
    lock = (' <span class="lock" title="%s">%s</span>'
            % (H.escape(LOCKED_TITLE), LOCK_GLYPH)) if locked else ""
    return (
        '<tr class="fld prop">'
        '<td class="c-l" width="40%%"><label title="%s">%s%s</label></td>'
        '<td class="c-r" width="60%%">'
        '<div class="cur-cap">Сейчас:</div>%s'
        '<div class="ai-prop">'
        '<div class="ai-head"><label class="ai-check">'
        '<input type="checkbox" disabled%s> принять</label> %s</div>'
        '<div class="cur-cap">Предложение:</div>%s%s'
        '<div class="ai-src">Источники: %s</div>'
        '%s'
        '</div></td></tr>'
        % (H.escape(fid, quote=True), H.escape(label), lock,
           render_current(field), checked, badges,
           render_proposed(field, item), same_html, esc_sources(item),
           '<div class="ai-note">%s</div>' % H.escape(str(note))
           if note else ""))


def is_locked(field, prop_code):
    if isinstance(field.get("locked"), bool):
        if field["locked"]:
            return True
    elif str(field.get("locked")).casefold() == "true":
        return True
    return prop_code in LOCKED_CODES


def render_plain_row(field):
    fid = str(field.get("field_id", "?"))
    label = clean_label(field.get("label"), fid)
    code = re.sub(r"\[\w+\]$", "", fid)
    locked = is_locked(field, code)
    cls = "fld"
    if locked:
        cls += " locked"
    elif is_filled(field):
        cls += " filled"
    lock = (' <span class="lock" title="%s">%s</span>'
            % (H.escape(LOCKED_TITLE), LOCK_GLYPH)) if locked else ""
    hint = ('<div class="lock-hint">%s</div>' % H.escape(LOCKED_HINT)
            if locked else "")
    return (
        '<tr class="%s"><td class="c-l" width="40%%">'
        '<label title="%s">%s%s</label></td>'
        '<td class="c-r" width="60%%">%s%s</td></tr>'
        % (cls, H.escape(fid, quote=True), H.escape(label), lock,
           render_current(field), hint))


CSS_EXTRA = """
table.sum { border-collapse: collapse; background: #fff; margin: 10px 0; }
table.sum th, table.sum td { border: 1px solid #c6ccd1; padding: 5px 12px;
  text-align: left; }
table.sum th { background: #e3e8ec; }
tr.prop td.c-r { background: #fff8e1; }
tr.prop td.c-l { background: #fff3cf; }
tr.filled td { background: #eef7ee; }
.ai-prop { margin-top: 6px; border-top: 1px dashed #c9a227; padding-top: 6px; }
.ai-head { margin-bottom: 4px; }
.ai-check { font-weight: bold; }
.badge { display: inline-block; border-radius: 3px; padding: 1px 7px;
  font-size: 11px; font-weight: bold; }
.ai-badge { background: #1a73e8; color: #fff; }
.review-badge { background: #fff3cd; border: 1px solid #d9c66a;
  color: #7a5b00; font-weight: normal; }
.conf { font-weight: bold; }
.ai-src { font-size: 12px; margin-top: 4px; }
.ai-src a { margin-right: 4px; }
.nosrc { color: #a00; font-style: italic; }
.ai-note { font-size: 11px; color: #555; font-style: italic; margin-top: 3px; }
.ai-same { font-size: 11px; color: #2e7d32; margin-top: 3px; }
.cur-cap { font-size: 11px; color: #777; margin: 2px 0; }
.bx-editor.ai-ed { border-color: #c9a227; }
.nofile { color: #888; font-style: italic; }
.havefile { color: #333; }
.radioval { color: #222; }
.fld input[type=text], .fld textarea, .fld select {
  border: 1px solid #b9bcbe; border-radius: 2px; padding: 3px 5px;
  background: #f5f6f7; color: #222; max-width: 100%; font-size: 13px; }
.fld textarea { width: 95%; }
.prop input[type=text], .prop textarea, .prop select { background: #fff; }
"""

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stage 4 — предпросмотр заполнения (прогон 2026-09-17)</title>
<style>%s</style>
</head>
<body>
<div class="page">
<h1>Stage 4 — предпросмотр заполнения (10 карточек «Свёрла», прогон 2026-09-17)</h1>
<div class="legend">Каждая карточка показана как форма редактирования товара:
текущие значения — как в админке. Строки с жёлтым фоном — предложения AI:
галочка «принять» стоит по умолчанию, кроме полей с пометкой
«ручная проверка» (стиль заготовки под Stage 5, никуда не отправляется).
Зелёные строки — поля, уже заполненные в карточке. Серые строки с замком
&#128274; — роботу не менять. Внутри вкладки сначала обычные поля, потом
предложения. Кнопки Сохранить/Применить/Отмена не работают — это картинка
для проверки перед Stage 5.</div>
<h2>Сводка</h2>
<table class="sum">
<tr><th>Карточка</th><th>Товар</th><th>Предложений</th><th>На проверку</th></tr>
%s
<tr><td><b>Итого</b></td><td>%s полей показано</td><td><b>%d</b></td>
<td><b>%d</b></td></tr>
</table>
%s
</div>
<footer>Сгенерировано скриптом tools/render_stage4_preview.py из
knowledge/pipeline/requests/*.json + knowledge/pipeline/results/*.json
(прогон 2026-09-17). Локальный файл; внешние ссылки — только публичные
источники предложений.</footer>
<script>%s</script>
</body>
</html>
"""


def collapse_radios(fields):
    """Merge consecutive same-id radio inputs (TYPE_ triples) into one row.

    The snapshot stores each radio button as a separate field entry with the
    same field_id; the admin form shows one group. Keep the checked value
    (non-empty), drop the unchecked duplicates.
    """
    out = []
    i = 0
    while i < len(fields):
        field = fields[i]
        if field.get("type") == "radio":
            group = [field]
            j = i + 1
            while (j < len(fields)
                   and fields[j].get("type") == "radio"
                   and fields[j].get("field_id") == field.get("field_id")):
                group.append(fields[j])
                j += 1
            picked = next((g for g in group
                           if g.get("value")
                           and str(g.get("value")).strip()), dict(group[0]))
            merged = dict(group[0])
            merged["value"] = picked.get("value")
            out.append(merged)
            i = j
        else:
            out.append(field)
            i += 1
    return out


def build_card(card_id, name, fields, items):
    by_id = {}
    for field in fields:
        by_id.setdefault(str(field.get("field_id")), field)
    prop_ids = [str(it["field_id"]) for it in items
                if str(it.get("field_id")) in by_id]
    prop_set = set(prop_ids)
    n_review = sum(1 for it in items if it.get("needs_manual_review"))

    buckets = {}
    order = []

    def bucket(tab):
        if tab not in buckets:
            buckets[tab] = {"plain": [], "prop": []}
            order.append(tab)
        return buckets[tab]

    for tab in TAB_ORDER:
        bucket(tab)
    bucket(OTHER_TAB)

    fields = collapse_radios(fields)
    for field in fields:
        fid = str(field.get("field_id"))
        tab = field.get("tab") or OTHER_TAB
        if tab not in buckets:
            bucket(tab)
        if fid in prop_set:
            continue  # rendered in the proposal block, after plain rows
        buckets[tab]["plain"].append(render_plain_row(field))
    for it in items:
        fid = str(it["field_id"])
        field = by_id.get(fid)
        if field is None:
            continue  # validated plans never reference unknown fields
        tab = field.get("tab") or OTHER_TAB
        buckets[tab]["prop"].append(render_proposal_row(card_id, field, it))

    tabbar = "".join(
        '<span class="bx-tab%s" data-cat="%s" data-tab="%s" '
        'onclick="avTab(this)">%s</span>'
        % (" on" if i == 0 else "", H.escape(card_id), H.escape(tab),
           H.escape(tab))
        for i, tab in enumerate(order))
    pages = []
    for i, tab in enumerate(order):
        rows = buckets[tab]["plain"] + buckets[tab]["prop"]
        body = ('<table class="adm">\n%s\n</table>' % "\n".join(rows)
                if rows else '<div class="bx-note">— пусто —</div>')
        pages.append('<div class="bx-page" data-tab="%s"%s>%s</div>'
                     % (H.escape(tab, quote=True),
                        "" if i == 0 else ' style="display:none"', body))
    # Section id MUST be "av-<card_id>": the reused Stage-3 ADMIN_JS avTab()
    # resolves the card root via document.getElementById('av-' + cat) where
    # cat comes from the tab button's data-cat. ("card-<id>" broke all tabs.)
    section = (
        '<section id="av-%s" data-proposals="%d" data-review="%d">\n'
        '<h2 class="cat">Карточка %s — %s '
        '<small>(предложений: %d, на проверку: %d)</small></h2>\n'
        '<div class="bx-admin">\n'
        '<div class="bx-crumb">Продукция: Товар: <b>%s</b> '
        '— Редактирование</div>\n'
        '<div class="bx-toolbar">'
        '<input type="button" value="Сохранить" disabled> '
        '<input type="button" value="Применить" disabled> '
        '<input type="button" value="Отмена" disabled></div>\n'
        '<div class="bx-tabs">%s</div>\n%s\n</div>\n</section>'
        % (H.escape(card_id), len(prop_ids), n_review,
           H.escape(card_id), H.escape(name),
           len(prop_ids), n_review, H.escape(name), tabbar,
           "\n".join(pages)))
    return section, len(prop_ids), n_review


def load_pairs():
    pairs = []
    for req_path in sorted(glob.glob(os.path.join(REQDIR, "*.json"))):
        request_id = os.path.splitext(os.path.basename(req_path))[0]
        res_path = os.path.join(RESDIR, request_id + ".json")
        if not os.path.exists(res_path):
            continue
        with open(req_path, encoding="utf-8") as fh:
            req = json.load(fh)
        with open(res_path, encoding="utf-8") as fh:
            res = json.load(fh)
        payload = req.get("payload", req)
        card_id = str(payload.get("card_id") or res.get("card_id") or "")
        fields = payload.get("fields") or []
        if not card_id or len(fields) < MIN_FIELDS:
            continue  # synthetic/empty requests (286506, 90010x, nocard)
        plan = res.get("fill_plan", {}) or {}
        items = [it for it in plan.get("items", []) if isinstance(it, dict)]
        name = next((str(f.get("value")) for f in fields
                     if f.get("field_id") == "NAME"
                     and str(f.get("value") or "").strip()), card_id)
        pairs.append((card_id, name, fields, items))
    return pairs


def main():
    pairs = load_pairs()
    if not pairs:
        print("no full card pairs found in %s + %s" % (REQDIR, RESDIR))
        raise SystemExit(1)
    rows = []
    sections = []
    total_fields = 0
    total_items = 0
    total_review = 0
    for card_id, name, fields, items in pairs:
        section, n_items, n_review = build_card(card_id, name, fields, items)
        sections.append(section)
        rows.append(
            '<tr><td><a href="#av-%s">%s</a></td><td>%s</td><td>%d</td>'
            '<td>%d</td></tr>'
            % (H.escape(card_id), H.escape(card_id), H.escape(name),
               n_items, n_review))
        total_fields += len(fields)
        total_items += n_items
        total_review += n_review
        print("card %s: fields=%d proposals=%d review=%d" % (
            card_id, len(fields), n_items, n_review))
    page = PAGE % (ADMIN_CSS + CSS_EXTRA, "\n".join(rows), total_fields,
                   total_items, total_review, "\n".join(sections), ADMIN_JS)
    # Secret guarantee: admin session material must never land in the file.
    # Public http(s) source links are the point of this page, so unlike the
    # Stage-3 viewer only session/token patterns are forbidden here.
    for pat in ("sessid", "phpsessid", "bitrix/admin"):
        if pat in page.lower():
            print("forbidden string in output: %r" % pat)
            raise SystemExit(1)
    with open(OUTPATH, "w", encoding="utf-8") as fh:
        fh.write(page)
    size = os.path.getsize(OUTPATH)
    print("cards: %d, fields shown: %d, proposals: %d, review: %d" % (
        len(pairs), total_fields, total_items, total_review))
    print("wrote %s (%d bytes)" % (OUTPATH, size))


if __name__ == "__main__":
    main()
