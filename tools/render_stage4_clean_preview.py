#!/usr/bin/env python3
"""Render Stage-4 clean-card run (330998, 331000) as an owner-facing digest.

Reads the CLEAN RUN snapshots (knowledge/pipeline/requests/330998-*.json,
331000-*.json: card_id + fields[] with field_id/label/type/tab/value/options)
and the matching fill plans (knowledge/pipeline/results/<request_id>.json:
items with field_id/value/source_url/confidence/needs_manual_review/note,
plus validation.dropped for fields the agent deliberately left empty) and
writes docs/stage4-clean-preview.html — a single self-contained offline page
(inline CSS + tiny inline tab JS, no external assets, works from file://)
that shows each of the 2 clean drills cards "as if open in the admin edit
form", with the FULL AI proposal values inline (no truncation).

Layout reuses the Stage-3 admin mock (tools/render_admin_view.py CSS/JS:
breadcrumb, toolbar, tab strip, two-column field tables) and the Stage-4
proposal-row structure (tools/render_stage4_preview.py helpers: clean_label,
render_current/render_proposed, esc_sources). Differences from the live-run
preview: only the curated rows are shown per tab (identity + proposals +
deliberately-empty fields, in snapshot tab order), and proposal cells are
light-GREEN (proposed new value) instead of yellow.

Row policy:
  - NAME + article: as they exist in the card (locked, grey, read-only).
  - proposal rows: green cell; "Сейчас" current control on top,
    "Предложение" block below (Stage-5-style checkbox, checked unless
    needs_manual_review; blue "AI" badge + confidence; yellow
    "ручная проверка" badge when needs_manual_review; inline clickable
    source links; agent note). Select proposals additionally show the
    resolved option text AND the admin value code.
  - deliberately-empty rows (agent proposed nothing): neutral cell, empty
    input-like box labeled as in admin, "без предложения" badge + the
    agent's reason.
All controls are read-only/disabled: pure visual mock. Buttons
Save/Apply/Cancel do nothing.

The generated HTML is a local artifact (contains live public source URLs)
and stays untracked (see .gitignore); only this script may be kept.

Usage:
  python3 tools/render_stage4_clean_preview.py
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
)
from render_stage4_preview import (  # noqa: E402
    CSS_EXTRA as PREVIEW_CSS,
    clean_label,
    esc_sources,
    is_locked,
    option_text,
    render_current,
    render_plain_row,
    render_proposed,
    sanitize_fragment,
)

REPO = os.path.dirname(TOOLS)
REQDIR = os.path.join(REPO, "knowledge", "pipeline", "requests")
RESDIR = os.path.join(REPO, "knowledge", "pipeline", "results")
OUTPATH = os.path.join(REPO, "docs", "stage4-clean-preview.html")

CARDS = ("330998", "331000")

# Curated rows per card, in snapshot tab order. "ARTICLE" is resolved to the
# PROP[104][<card>:104] snapshot field (its field_id embeds the card id).
ORDER = [
    "NAME", "ARTICLE",
    "CAT_BASE_WEIGHT", "CAT_BASE_LENGTH",
    "PROP[32][n0]", "PROP[31][n0]", "PROP[30][n0]", "PROP[311][n0]",
    "PROP[49][n0]", "PROP[299][]", "PROP[317][]", "PROP[316][]",
    "PROP[47][n0]",
    "DETAIL_TEXT", "PROP_468__n0__VALUE__TEXT_",
    "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]",
    "PROP_506__n0__VALUE__TEXT_",
]

TAB_ORDER = ["Товар", "Файлы и Характеристики", "Описание", "SEO",
             "Доп. свойства"]

# Verified per-card review hints (Russian, owner-facing; every fact below is
# backed by the result JSON notes / dropped reasons, not by guessing).
ATTENTION = {
    "330998": [
        "<b>Материал</b> («Материал сверла» и «Материал/покрытие», пометка "
        "«ручная проверка»): производитель подтверждает сталь Р6М5, но в "
        "названии товара заявлено покрытие NiT. Если покрытие "
        "подтверждается — выбрать вариант с TiN (код 1857), иначе оставить "
        "предложенное.",
        "<b>Вес, длина (общая и рабочая), диаметр, хвостовик</b> — в "
        "открытых источниках этих цифр для 29673-4-22 нет, поля оставлены "
        "пустыми (см. строки «без предложения»).",
    ],
    "331000": [
        "<b>Рабочая длина 47 мм</b> взята из заводской таблицы как L2 из "
        "тройки 95/47/15 — проверить, что L2 правильно ложится в смысл поля "
        "«Рабочая длина».",
        "<b>Тип хвостовика «Цилиндрический»</b> (таблица производителя, "
        "D3=11 мм) — подтвердить перед применением.",
        "<b>Материал HSS-XE отсутствует в справочнике</b> значений "
        "(ближайший — HSS) — решение за человеком; поле оставлено пустым.",
        "<b>Диаметр и вес — на человеке:</b> у товара два диаметра (пилот "
        "6,6 мм и зенковка 11 мм), а вес производитель не публикует.",
    ],
}


def blank_html(value):
    """True when an html_text current value carries no visible text."""
    text = re.sub(r"<[^>]+>", "", str(value or ""))
    text = H.unescape(text).strip()
    return not text


def render_empty_row(field, reason):
    """Neutral row: empty input-like box + 'no proposal' badge + reason."""
    fid = str(field.get("field_id", "?"))
    label = clean_label(field.get("label"), fid)
    code = re.sub(r"\[\w+\]$", "", fid)
    locked = is_locked(field, code)
    lock = ""  # curated fields are never locked; no lock pile-up
    return (
        '<tr class="fld noprop">'
        '<td class="c-l" width="40%%"><label title="%s">%s%s</label></td>'
        '<td class="c-r" width="60%%">'
        '<div class="cur-cap">Сейчас:</div>%s'
        '<div class="ai-prop empty-prop">'
        '<span class="badge empty-badge">без предложения</span> '
        '<span class="empty-cap">поле оставлено пустым намеренно — '
        "заполнить вручную</span>"
        "%s"
        "</div></td></tr>"
        % (H.escape(fid, quote=True), H.escape(label), lock,
           render_current(field),
           '<div class="ai-note">Причина: %s</div>' % H.escape(str(reason))
           if reason else ""))


def render_proposal_row(field, item):
    """Green proposal row: full value in an input-like box + meta."""
    fid = str(item["field_id"])
    conf = item.get("confidence", 0.0)
    try:
        conf = float(conf)
    except (TypeError, ValueError):
        conf = 0.0
    review = bool(item.get("needs_manual_review"))
    note = item.get("note") or ""
    label = clean_label(field.get("label"), fid)
    checked = "" if review else " checked"
    badges = ('<span class="badge ai-badge">AI</span> '
              '<span class="conf" title="уверенность предложения">%.2f</span>'
              % conf)
    if review:
        badges += ' <span class="badge review-badge">ручная проверка</span>'
    ftype = field.get("type")
    code_html = ""
    if ftype in ("select", "select-multiple"):
        vals = item.get("value")
        vals = vals if isinstance(vals, (list, tuple)) else [vals]
        bits = []
        for v in vals:
            if v is None or not str(v).strip():
                continue
            shown = option_text(field, v)
            if shown != str(v):
                bits.append("%s (код %s)" % (shown, v))
            else:
                bits.append(str(v))
        if bits:
            code_html = ('<div class="ai-code">Значение для админки: %s</div>'
                         % H.escape("; ".join(bits)))
    if ftype == "textarea" and blank_html(field.get("value")):
        cur_html = '<span class="nofile">(пусто — заготовка шаблона)</span>'
    else:
        cur_html = render_current(field)
    return (
        '<tr class="fld prop">'
        '<td class="c-l" width="40%%"><label title="%s">%s</label></td>'
        '<td class="c-r" width="60%%">'
        '<div class="cur-cap">Сейчас:</div>%s'
        '<div class="ai-prop">'
        '<div class="ai-head"><label class="ai-check">'
        '<input type="checkbox" disabled%s> принять</label> %s</div>'
        '<div class="cur-cap">Предложение:</div>%s%s'
        '<div class="ai-src">Источники: %s</div>'
        "%s"
        "</div></td></tr>"
        % (H.escape(fid, quote=True), H.escape(label),
           cur_html, checked, badges,
           render_proposed(field, item), code_html, esc_sources(item),
           '<div class="ai-note">Примечание агента: %s</div>'
           % H.escape(str(note)) if note else ""))


CSS_CLEAN = """
/* clean-run digest: proposals are GREEN (new value), empties neutral */
tr.prop td.c-r { background: #eaf7ea; }
tr.prop td.c-l { background: #dff0df; }
.ai-prop { border-top-color: #4caf50; }
.bx-editor.ai-ed { border-color: #4caf50; }
.ai-code { font-size: 12px; color: #2e7d32; margin-top: 4px; }
tr.noprop td.c-r { background: #fafafa; }
.empty-badge { background: #e0e0e0; border: 1px solid #bdbdbd; color: #333;
  font-weight: normal; }
.empty-cap { font-size: 12px; color: #666; font-style: italic; }
.empty-prop { border-top-color: #bdbdbd; }
.attn { background: #fffbe6; border: 1px solid #d9c66a; border-radius: 4px;
  padding: 8px 12px; margin: 10px 0; font-size: 13px; }
.attn li { margin: 0.3em 0; }
.topswitch { margin: 12px 0; }
.topswitch input { margin-right: 8px; padding: 5px 18px; font-size: 14px; }
.topswitch input.on { font-weight: bold; background: #fff;
  border: 2px solid #1a73e8; border-radius: 4px; }
.cardsec { margin-bottom: 2em; }
"""

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stage 4 — чистые карточки: предпросмотр заполнения (прогон 2026-09-20)</title>
<style>%s</style>
</head>
<body>
<div class="page">
<h1>Stage 4 — чистые карточки: предпросмотр заполнения (прогон 2026-09-20)</h1>
<div class="legend">Каждая карточка показана как форма редактирования товара
(значения — как в админке, названия полей — как в админке).
Строки с <b style="background:#eaf7ea">зелёным фоном</b> — предложения AI:
значение показано <b>полностью</b>, рядом уверенность и кликабельные
источники; пометка «ручная проверка» = посмотреть человеку перед применением
(галочка «принять» — заготовка под Stage 5, никуда не отправляется).
Строки с пометкой «без предложения» агент намеренно оставил пустыми
(причина указана). Серые строки с замком &#128274; — как есть в карточке,
роботу не менять. Кнопки Сохранить/Применить/Отмена не работают — это
картинка для проверки.</div>
<h2>Сводка</h2>
<table class="sum">
<tr><th>Карточка</th><th>Товар</th><th>Предложений</th><th>На проверку</th><th>Без предложения</th></tr>
%s
<tr><td><b>Итого</b></td><td></td><td><b>%d</b></td>
<td><b>%d</b></td><td><b>%d</b></td></tr>
</table>
<div class="topswitch">
<input type="button" id="sw-330998" class="on" value="Карточка 330998 (ЗУБР)" onclick="cleanSwitch('330998')">
<input type="button" id="sw-331000" value="Карточка 331000 (Karnasch)" onclick="cleanSwitch('331000')">
</div>
%s
</div>
<footer>Сгенерировано скриптом tools/render_stage4_clean_preview.py из
knowledge/pipeline/requests/330998-*.json + 331000-*.json и
knowledge/pipeline/results/330998-*.json + 331000-*.json (прогон 2026-09-20).
Локальный файл; внешние ссылки — только публичные источники предложений.</footer>
<script>%s
function cleanSwitch(card) {
  for (var i = 0; i < %s.length; i++) {
    var c = %s[i];
    document.getElementById('card-' + c).style.display =
      (c === card ? '' : 'none');
    document.getElementById('sw-' + c).className =
      (c === card ? 'on' : '');
  }
}
</script>
</body>
</html>
"""


def load_pair(card_id):
    req_paths = sorted(glob.glob(os.path.join(REQDIR, card_id + "-*.json")))
    if not req_paths:
        raise SystemExit("no request file for card %s" % card_id)
    req_path = req_paths[0]
    request_id = os.path.splitext(os.path.basename(req_path))[0]
    res_path = os.path.join(RESDIR, request_id + ".json")
    if not os.path.exists(res_path):
        raise SystemExit("no result file %s" % res_path)
    with open(req_path, encoding="utf-8") as fh:
        req = json.load(fh)
    with open(res_path, encoding="utf-8") as fh:
        res = json.load(fh)
    payload = req.get("payload", req)
    fields = payload.get("fields") or []
    plan = res.get("fill_plan", {}) or {}
    items = [it for it in plan.get("items", []) if isinstance(it, dict)]
    validation = res.get("validation", {}) or {}
    dropped = {(d.get("item") or {}).get("field_id"): (d.get("item") or {})
               for d in validation.get("dropped", []) if isinstance(d, dict)}
    return fields, items, dropped


def build_card(card_id):
    fields, items, dropped = load_pair(card_id)
    by_id = {}
    for field in fields:
        by_id.setdefault(str(field.get("field_id")), field)
    article_fid = next((k for k in by_id if k.startswith("PROP[104]")), None)
    name = str(by_id.get("NAME", {}).get("value") or card_id)
    article = str((by_id.get(article_fid) or {}).get("value") or "")
    prop_by_id = {str(it.get("field_id")): it for it in items}
    n_review = sum(1 for it in items if it.get("needs_manual_review"))

    buckets = {tab: [] for tab in TAB_ORDER}
    n_empty = 0
    for fid in ORDER:
        if fid == "ARTICLE":
            field = by_id.get(article_fid)
            if field is None:
                continue
            buckets["Товар"].append(render_plain_row(field))
            continue
        field = by_id.get(fid)
        if field is None:
            continue  # validated plans never reference unknown fields
        tab = field.get("tab") or "Товар"
        if tab not in buckets:
            continue  # curated set only uses the real admin tabs above
        item = prop_by_id.get(fid)
        if item is not None:
            buckets[tab].append(render_proposal_row(field, item))
        elif fid in dropped:
            buckets[tab].append(
                render_empty_row(field, dropped[fid].get("note") or ""))
            n_empty += 1
        # fields neither proposed nor dropped are out of digest scope

    tabbar = "".join(
        '<span class="bx-tab%s" data-cat="%s" data-tab="%s" '
        'onclick="avTab(this)">%s</span>'
        % (" on" if i == 0 else "", H.escape(card_id), H.escape(tab),
           H.escape(tab))
        for i, tab in enumerate(TAB_ORDER))
    pages = []
    for i, tab in enumerate(TAB_ORDER):
        rows = buckets[tab]
        body = ('<table class="adm">\n%s\n</table>' % "\n".join(rows)
                if rows else '<div class="bx-note">— пусто —</div>')
        pages.append('<div class="bx-page" data-tab="%s"%s>%s</div>'
                     % (H.escape(tab, quote=True),
                        "" if i == 0 else ' style="display:none"', body))
    brand = "ЗУБР" if card_id == "330998" else "Karnasch"
    attn = "".join("<li>%s</li>" % b for b in ATTENTION[card_id])
    # Outer section id "card-<id>" drives the top switcher; inner div
    # id "av-<id>" is the root the reused Stage-3 ADMIN_JS avTab() resolves
    # via document.getElementById('av-' + cat).
    section = (
        '<section class="cardsec" id="card-%s"%s>\n'
        '<h2 class="cat">Карточка %s — %s '
        '<small>(артикул %s; предложений: %d, на проверку: %d, '
        "без предложения: %d)</small></h2>\n"
        '<div class="attn"><b>На что обратить внимание при проверке:</b>'
        "<ul>%s</ul></div>\n"
        '<div class="bx-admin" id="av-%s">\n'
        '<div class="bx-crumb">Продукция: Товар: <b>%s</b> '
        '— Редактирование</div>\n'
        '<div class="bx-toolbar">'
        '<input type="button" value="Сохранить" disabled> '
        '<input type="button" value="Применить" disabled> '
        '<input type="button" value="Отмена" disabled></div>\n'
        '<div class="bx-tabs">%s</div>\n%s\n</div>\n</section>'
        % (H.escape(card_id), "" if card_id == CARDS[0] else
           ' style="display:none"',
           H.escape(card_id), H.escape(name), H.escape(article),
           len(prop_by_id), n_review, n_empty, attn,
           H.escape(card_id), H.escape(name), tabbar, "\n".join(pages)))
    return section, name, len(prop_by_id), n_review, n_empty, brand


def main():
    rows = []
    sections = []
    total_items = 0
    total_review = 0
    total_empty = 0
    for card_id in CARDS:
        section, name, n_items, n_review, n_empty, brand = build_card(card_id)
        sections.append(section)
        rows.append(
            '<tr><td>%s (%s)</td><td>%s</td><td>%d</td>'
            "<td>%d</td><td>%d</td></tr>"
            % (H.escape(card_id), H.escape(brand), H.escape(name),
               n_items, n_review, n_empty))
        total_items += n_items
        total_review += n_review
        total_empty += n_empty
        print("card %s: proposals=%d review=%d empty=%d" % (
            card_id, n_items, n_review, n_empty))
    cards_js = json.dumps(list(CARDS), ensure_ascii=False)
    page = PAGE % (ADMIN_CSS + PREVIEW_CSS + CSS_CLEAN, "\n".join(rows),
                   total_items, total_review, total_empty,
                   "\n".join(sections), ADMIN_JS, cards_js, cards_js)
    # Secret guarantee: admin session material must never land in the file.
    # Public http(s) source links are the point of this page, so only
    # session/token/admin-path patterns are forbidden here.
    for pat in ("sessid", "phpsessid", "bitrix/admin"):
        if pat in page.lower():
            print("forbidden string in output: %r" % pat)
            raise SystemExit(1)
    with open(OUTPATH, "w", encoding="utf-8") as fh:
        fh.write(page)
    size = os.path.getsize(OUTPATH)
    print("cards: %d, proposals: %d, review: %d, empty: %d" % (
        len(CARDS), total_items, total_review, total_empty))
    print("wrote %s (%d bytes)" % (OUTPATH, size))


if __name__ == "__main__":
    main()
