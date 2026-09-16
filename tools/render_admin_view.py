#!/usr/bin/env python3
"""Render Stage 3 knowledge profiles as mock Bitrix admin edit forms.

Reads knowledge/categories/*.json (reviewer-passed, already sanitized) and
writes knowledge/profiles-admin.html — a single self-contained offline page
(inline CSS + tiny inline JS, no external assets, works from file://) that
shows each category "as if the card were open in the admin edit form"
(iblock_element_edit.php): gray toolbar, tab strip, two-column field tables.

Tab placement mirrors the real saved admin page (see knowledge/bootstrap):
  tovar   "Товар"                  (NAME, brand, article, ...),
  props   "Файлы и Характеристики" (characteristic PROP[...] rows),
  descr   "Описание"               (DETAIL_TEXT editor, features),
  seo     "SEO"                    (META templates),
  extra   "Доп. свойства"          (search keywords, barcodes, ...).

  The real form also has a "Реклама" tab, but the owner never fills it,
  so the mock omits it entirely.

Card switcher: each category section has a native <select> listing the
example cards; per-card values are embedded as JSON (verbatim strings from
the profiles) and swapped by tiny inline JS, no network.

Usage:
  python3 tools/render_admin_view.py
"""
import glob
import html as H
import json
import os
import re
from html.parser import HTMLParser

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATDIR = os.path.join(REPO, "knowledge", "categories")
OUTPATH = os.path.join(REPO, "knowledge", "profiles-admin.html")

# Tabs in the order of the real admin page (the real "Реклама" tab is
# omitted: the owner never fills it).
TABS = [
    ("tovar", "Товар"),
    ("props", "Файлы и Характеристики"),
    ("descr", "Описание"),
    ("seo", "SEO"),
    ("extra", "Доп. свойства"),
]

# Owner-field code -> tab id (placement observed in the saved admin page).
FIELD_TAB = {
    "PROP[32]": "tovar",    # Brand sits on the main tab in the real form
    "PROP[30]": "props",
    "PROP[311]": "props",
    "PROP[31]": "props",
    "PROP[28]": "props",
    "PROP[29]": "props",
    "PROP[332]": "props",
    "PROP[80]": "props",
    "PROP[512]": "props",
    "PROP[33]": "props",
    "PROP[49]": "props",
    "PROP[47]": "props",
    "DETAIL_TEXT": "descr",
    "PROP[468]": "descr",
    "IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE]": "seo",
    "PROP[506]": "extra",
}

# Extra-field code -> tab id (verified where the saved page shows the row;
# the rest are characteristic props -> "props", misc props -> "extra").
EXTRA_TAB = {
    "PROP[104]": "tovar",   # Article
    "PROP[344]": "tovar",   # Old price
    "PROP[802]": "tovar",   # In stock (stock-ish row, main tab)
    "PROP[644]": "tovar",   # Stock display (stock-ish row, main tab)
    "PROP[555]": "extra",
    "PROP[359]": "extra",
    "PROP[340]": "extra",
}

CHECKBOX_TRUE = {"Y", "y", "1"}

# Fields the robot must never edit (owner decision). Shown greyed + locked;
# only the presentation is locked here (controls are read-only anyway),
# the fill pipeline must exclude these codes from every fill_plan.
LOCKED_CODES = {
    "PROP[104]",  # Артикул (Товар)
    "PROP[644]",  # Отображение остатков (Товар)
    "PROP[802]",  # В наличии (Товар)
    "PROP[344]",  # Старая цена (Товар)
    "PROP[555]",  # Код товара для поиска (Доп. свойства)
    "PROP[359]",  # Штрих код (Доп. свойства)
    "PROP[340]",  # Менеджер (Доп. свойства)
}
LOCKED_HINT = "заполняется системой / роботу не менять"
LOCKED_TITLE = "роботу не менять"
LOCK_GLYPH = "&#128274;"  # 🔒

# Tags allowed inside rendered html_text examples. Same policy as the
# card-view generator (written independently; that script stays untouched):
# links and embedded objects are dropped, text content is preserved.
ALLOWED_TAGS = {
    "p", "ul", "ol", "li", "br", "b", "strong", "i", "em", "u",
    "div", "span", "h3", "h4", "blockquote",
}
DROP_TAGS = {
    "script", "iframe", "object", "embed", "form", "input", "button",
    "select", "textarea", "style", "link", "meta", "img", "video", "audio",
}
VOID_TAGS = {"br"}


class _Sanitizer(HTMLParser):
    """Allowlist sanitizer for html_text example fragments (stdlib only)."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self._out = []
        self._open = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_TAGS:
            if tag not in VOID_TAGS and tag != "img":
                self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag not in ALLOWED_TAGS:
            return  # unwrap: keep children, drop the tag itself
        clean = []
        for name, value in attrs:
            name = name.lower()
            if name.startswith("on"):
                continue
            if name in ("href", "src", "action", "xlink:href",
                        "longdesc", "data", "formaction"):
                continue
            if value is not None and "javascript:" in value.lower():
                continue
            if name == "style":
                if re.search(r"url\s*\(|expression\s*\(", value, re.I):
                    continue
                clean.append((name, value))
            elif name in ("title", "lang"):
                clean.append((name, value))
            # other attributes dropped: layout comes from our stylesheet
        attr_s = "".join(' %s="%s"' % (n, H.escape(v, quote=True))
                         for n, v in clean)
        self._out.append("<%s%s>" % (tag, attr_s))
        if tag not in VOID_TAGS:
            self._open.append(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag in ALLOWED_TAGS and tag not in VOID_TAGS:
            if tag in self._open:
                while self._open:
                    top = self._open.pop()
                    self._out.append("</%s>" % top)
                    if top == tag:
                        break

    def handle_data(self, data):
        if not self._skip_depth:
            self._out.append(H.escape(data))

    def handle_entityref(self, name):
        if not self._skip_depth:
            self._out.append("&%s;" % name)

    def handle_charref(self, name):
        if not self._skip_depth:
            self._out.append("&#%s;" % name)

    def result(self):
        while self._open:
            self._out.append("</%s>" % self._open.pop())
        return "".join(self._out)


def sanitize_fragment(raw):
    """Return sanitized rich HTML for one html_text example."""
    parser = _Sanitizer()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        return H.escape(raw)
    return parser.result() or H.escape(raw)


def card_value(examples, idx):
    """Verbatim example for card idx; "" when none recorded for that card."""
    if idx < len(examples):
        return examples[idx]
    return ""


def render_control(slug, key, value, vtype, rich_html=None):
    """Read-only admin-style control carrying the value."""
    dat = 'data-avcat="%s" data-avkey="%s"' % (H.escape(slug), H.escape(key))
    if vtype == "checkbox":
        checked = " checked" if value in CHECKBOX_TRUE else ""
        return ('<input type="checkbox" disabled%s %s value="Y">'
                % (checked, dat))
    if vtype == "select" or vtype == "element_link":
        return ('<select disabled %s><option selected>%s</option></select>'
                % (dat, H.escape(value)))
    if rich_html is not None:
        return ('<div class="bx-editor"><div class="bx-ed-bar" title="Панель '
                'редактора упрощена">B <i>I</i> <u>U</u> <s>S</s> &#8226; '
                '&#8801; &#8803; &#9783;</div><div class="bx-ed-body av-rich" '
                '%s>%s</div></div>' % (dat, rich_html))
    if vtype == "template_text" or len(value) > 90:
        return ('<textarea rows="2" readonly %s>%s</textarea>'
                % (dat, H.escape(value)))
    size = "10" if vtype == "number" else "30"
    return ('<input type="text" size="%s" readonly value="%s" %s>'
            % (size, H.escape(value, quote=True), dat))


def render_row(slug, label, code, filled_in, value, vtype,
               absent=False, extra=False, rich_html=None, note=None,
               locked=False):
    cls = "fld"
    if absent:
        cls += " absent"
    if extra:
        cls += " is-extra"
    if locked:
        cls += " locked"
    if absent:
        control = ('<input type="text" size="30" disabled value=""> '
                   '<span class="absent-hint">нет в категории</span>')
    else:
        control = render_control(slug, code, value, vtype, rich_html)
    ratio = ('<span class="ratio" title="заполнено в карточках">%s</span>'
             % H.escape(filled_in)) if filled_in else ""
    note_html = ('<div class="fnote">%s</div>' % H.escape(note)) if note else ""
    if locked:
        lock = (' <span class="lock" title="%s">%s</span>'
                % (H.escape(LOCKED_TITLE), LOCK_GLYPH))
        hint = ('<div class="lock-hint" title="%s">%s</div>'
                % (H.escape(LOCKED_TITLE), H.escape(LOCKED_HINT)))
    else:
        lock, hint = "", ""
    return (
        '<tr class="%s"><td class="c-l" width="40%%">'
        '<label title="%s">%s:%s</label> %s</td>'
        '<td class="c-r" width="60%%">%s%s%s</td></tr>'
        % (cls, H.escape(code, quote=True), H.escape(label),
           lock, ratio, control, hint, note_html))


CSS = """
body { font-family: Tahoma, Verdana, Arial, sans-serif; font-size: 13px;
  background: #edf0f3; color: #1a1a1a; margin: 0; padding: 0 0 3em; }
.page { max-width: 1000px; margin: 0 auto; padding: 0 12px; }
h1 { font-size: 20px; padding: 14px 4px 4px; }
h2.cat { font-size: 16px; margin: 26px 0 8px; }
.legend { background: #fffbe6; border: 1px solid #d9c66a; border-radius: 4px;
  padding: 8px 12px; margin: 10px 0; }
nav.toc { padding: 4px; }
nav.toc a { margin-right: 10px; }
/* mock admin form */
.bx-admin { background: #f5f7f8; border: 1px solid #b8c0c7;
  border-radius: 4px; overflow: hidden; }
.bx-crumb { background: #e3e8ec; border-bottom: 1px solid #c6ccd1;
  padding: 6px 12px; color: #333; font-size: 12px; }
.bx-crumb b { color: #000; }
.bx-toolbar { background: #dde2e6; border-bottom: 1px solid #c6ccd1;
  padding: 8px 12px; }
.bx-toolbar input { margin-right: 8px; padding: 3px 14px; }
.bx-switch { background: #fff; border-bottom: 1px solid #c6ccd1;
  padding: 8px 12px; }
.bx-tabs { background: #d4dade; padding: 6px 8px 0; white-space: nowrap;
  overflow-x: auto; }
.bx-tab { display: inline-block; border: 1px solid #aeb6bd;
  border-bottom: none; border-radius: 4px 4px 0 0; background: #eef1f3;
  padding: 5px 14px; margin-right: 3px; cursor: pointer; color: #333; }
.bx-tab.on { background: #fff; font-weight: bold; color: #000; }
.bx-page { background: #fff; border-top: 1px solid #aeb6bd; padding: 4px 0; }
table.adm { border-collapse: collapse; width: 100%; }
table.adm td { border-bottom: 1px solid #e3e6e8; padding: 6px 10px;
  vertical-align: top; }
td.c-l { text-align: right; color: #555; }
td.c-l label { color: #333; }
.ratio { font-size: 11px; color: #888; margin-left: 6px; white-space: nowrap; }
.fld input[type=text], .fld textarea, .fld select {
  border: 1px solid #b9bcbe; border-radius: 2px; padding: 3px 5px;
  background: #f5f6f7; color: #222; max-width: 100%; font-size: 13px; }
.fld textarea { width: 95%; }
.fld input[type=checkbox] { width: 15px; height: 15px; }
tr.absent td { background: #f1f2f3; }
tr.absent input[type=text] { background: #eceeef; color: #999; }
.absent-hint { font-size: 11px; color: #888; font-style: italic;
  margin-left: 8px; }
tr.is-extra td.c-l label { color: #6a7076; }
tr.is-extra td { background: #fafbfc; }
tr.locked td { background: #e8e9eb; color: #777; }
tr.locked td.c-l label { color: #777; }
tr.locked input[type=text], tr.locked textarea, tr.locked select {
  background: #e0e2e4; color: #777; }
.lock { margin-left: 4px; cursor: help; }
.lock-hint { font-size: 11px; color: #777; font-style: italic;
  margin-top: 3px; }
.fnote { font-size: 11px; color: #777; font-style: italic; margin-top: 3px; }
.bx-editor { border: 1px solid #b9bcbe; border-radius: 2px; max-width: 640px; }
.bx-ed-bar { background: #eef1f3; border-bottom: 1px solid #d4d8db;
  padding: 3px 8px; font-size: 12px; color: #555; }
.bx-ed-body { padding: 6px 10px; background: #fbfcfc; min-height: 2em; }
.bx-ed-body p, .bx-ed-body ul { margin: 0.4em 0; }
.bx-note { padding: 10px 14px; color: #666; font-style: italic; }
footer { max-width: 1000px; margin: 2em auto 0; padding: 0 12px;
  font-size: 11px; color: #777; }
"""

JS = """
function avTab(btn) {
  var cat = btn.getAttribute('data-cat'), tab = btn.getAttribute('data-tab');
  var root = document.getElementById('av-' + cat);
  var tabs = root.querySelectorAll('.bx-tab'), pages = root.querySelectorAll('.bx-page');
  for (var i = 0; i < tabs.length; i++)
    tabs[i].className = 'bx-tab' + (tabs[i].getAttribute('data-tab') === tab ? ' on' : '');
  for (var j = 0; j < pages.length; j++)
    pages[j].style.display = pages[j].getAttribute('data-tab') === tab ? '' : 'none';
}
function avSwitch(sel) {
  var cat = sel.getAttribute('data-cat'), idx = sel.selectedIndex;
  var d = AVDATA[cat];
  var els = document.querySelectorAll('[data-avcat="' + cat + '"][data-avkey]');
  for (var i = 0; i < els.length; i++) {
    var el = els[i], key = el.getAttribute('data-avkey');
    var arr = d.vals[key] || [], v = idx < arr.length ? arr[idx] : '';
    if (el.className.indexOf('av-rich') >= 0) {
      var hr = d.html[key] || [];
      el.innerHTML = idx < hr.length ? hr[idx] : '';
    } else if (el.type === 'checkbox') {
      el.checked = (v === 'Y' || v === 'y' || v === '1');
    } else if (el.tagName === 'SELECT') {
      el.options[0].text = v;
    } else {
      el.value = v;
    }
  }
  var t = document.getElementById('av-title-' + cat);
  if (t) t.textContent = d.cards[idx];
  var ni = document.getElementById('av-name-' + cat);
  if (ni) ni.value = d.cards[idx];
}
"""

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Профили категорий — вид админки</title>
<style>%s</style>
</head>
<body>
<div class="page">
<h1>Профили категорий — вид админки</h1>
<div class="legend">Так поля выглядели бы в форме редактирования товара
(значения — дословно из заполненных карточек). Бледные строки с пометкой
«нет в категории» в этой категории не заполняются. Слегка приглушённые
строки — дополнительные поля (тип диска, назначение и др.). Серые строки
с замком &#128274; — заполняется системой, роботу не менять (артикул,
остатки, наличие, старая цена, код для поиска, штрих-код, менеджер).
Переключатель «Карточка» показывает значения каждого
примера; пустое поле при переключении = для этой карточки пример не записан.
Кнопки Сохранить/Применить/Отмена не работают — это картинка для проверки.
Код свойства виден при наведении на название поля.</div>
<nav class="toc"><p>%s</p></nav>
%s
</div>
<footer>Сгенерировано скриптом tools/render_admin_view.py из
knowledge/categories/*.json. Только локальные данные, внешних запросов нет.
Панель редактора и вкладки упрощены.</footer>
<script>var AVDATA = %s;
%s</script>
</body>
</html>
"""


def build_category(prof):
    """Return (section_html, data_entry) for one category profile."""
    slug = prof["slug"]
    cards = prof.get("cards", [])
    n = prof.get("card_count", len(cards)) or max(len(cards), 1)
    vals = {}   # key -> [per-card plain values]
    rich = {}   # key -> [per-card sanitized html]

    def per_card(examples):
        return [card_value(examples, i) for i in range(n)]

    # bucket rows per tab
    buckets = {tid: [] for tid, _ in TABS}
    # NAME row lives on the main tab (toolbar title mirrors it)
    buckets["tovar"].append(
        '<tr class="fld"><td class="c-l" width="40%%">'
        '<label title="NAME">Название:</label></td>'
        '<td class="c-r" width="60%%">'
        '<input type="text" size="70" readonly id="av-name-%s" value="%s">'
        '</td></tr>' % (H.escape(slug),
                        H.escape(cards[0] if cards else "", quote=True)))

    for field in prof["fields"]:
        code = field["code"]
        vtype = field.get("value_type", "")
        examples = field.get("examples", [])
        absent = field.get("absent_for_category", False) or not examples
        tab = FIELD_TAB.get(code, "extra")
        if vtype == "html_text" and not absent:
            rich[code] = [sanitize_fragment(card_value(examples, i))
                          for i in range(n)]
            vals[code] = [""] * n  # switcher uses html bucket for these
            first_rich = rich[code][0]
        else:
            vals[code] = per_card(examples)
            first_rich = None
        buckets[tab].append(render_row(
            slug, field["name"], code, field.get("filled_in", ""),
            vals[code][0] if vals[code] else "", vtype,
            absent=absent, rich_html=first_rich, note=field.get("note"),
            locked=code in LOCKED_CODES))

    for extra in prof.get("extra_fields", []):
        code = extra.get("code", "?")
        vtype = extra.get("value_type", "")
        examples = extra.get("examples", [])
        if code in EXTRA_TAB:
            tab = EXTRA_TAB[code]
        elif vtype in ("select", "number") or code in ("PROP[287]",
                                                      "PROP[200]"):
            tab = "props"  # characteristic-like extra (drill/cutter types)
        else:
            tab = "extra"  # identifiers, flags, misc props
        vals[code] = per_card(examples)
        buckets[tab].append(render_row(
            slug, extra.get("label", "?"), code, extra.get("filled_in", ""),
            vals[code][0] if vals[code] else "", vtype, extra=True,
            locked=code in LOCKED_CODES))

    tabbar = "".join(
        '<span class="bx-tab%s" data-cat="%s" data-tab="%s" '
        'onclick="avTab(this)">%s</span>'
        % (" on" if i == 0 else "", H.escape(slug), tid, label)
        for i, (tid, label) in enumerate(TABS))
    pages = []
    for i, (tid, _label) in enumerate(TABS):
        rows = buckets[tid]
        if rows:
            body = ('<table class="adm">\n%s\n</table>' % "\n".join(rows))
        else:
            body = '<div class="bx-note">— пусто —</div>'
        pages.append('<div class="bx-page" data-tab="%s"%s>%s</div>'
                     % (tid, "" if i == 0 else ' style="display:none"',
                        body))
    options = "".join("<option>%s</option>" % H.escape(c) for c in cards)
    section = (
        '<section id="av-%s">\n<h2 class="cat">%s '
        '<small>(%s, карточек: %d)</small></h2>\n'
        '<div class="bx-admin">\n'
        '<div class="bx-crumb">Продукция: Товар: <b id="av-title-%s">%s</b> '
        '— Редактирование</div>\n'
        '<div class="bx-toolbar">'
        '<input type="button" value="Сохранить" disabled> '
        '<input type="button" value="Применить" disabled> '
        '<input type="button" value="Отмена" disabled></div>\n'
        '<div class="bx-switch">Карточка: '
        '<select data-cat="%s" onchange="avSwitch(this)">%s</select></div>\n'
        '<div class="bx-tabs">%s</div>\n%s\n</div>\n</section>'
        % (H.escape(slug), H.escape(prof["category"]), H.escape(slug), n,
           H.escape(slug), H.escape(cards[0] if cards else ""),
           H.escape(slug), options, tabbar, "\n".join(pages)))
    return section, {"cards": cards, "vals": vals, "html": rich}


def main():
    files = sorted(glob.glob(os.path.join(CATDIR, "*.json")))
    if not files:
        print("no profiles found in %s" % CATDIR)
        raise SystemExit(1)
    profiles = []
    for path in files:
        with open(path, encoding="utf-8") as fh:
            profiles.append(json.load(fh))
    toc = []
    sections = []
    data = {}
    n_fields = 0
    n_extra = 0
    for prof in profiles:
        toc.append('<a href="#av-%s">%s</a>' % (H.escape(prof["slug"]),
                                               H.escape(prof["category"])))
        section, entry = build_category(prof)
        sections.append(section)
        data[prof["slug"]] = entry
        n_fields += len(prof["fields"])
        n_extra += len(prof.get("extra_fields", []))
    js_data = json.dumps(data, ensure_ascii=False, sort_keys=True)
    js_data = js_data.replace("</", "<\\/")
    page = PAGE % (CSS, " · ".join(toc), "\n".join(sections), js_data, JS)
    # offline + secret guarantees: no external refs or session material
    for pat in ("http://", "https://", "sessid", "phpsessid", "token",
                "cookie"):
        if pat in page.lower():
            print("forbidden string in output: %r" % pat)
            raise SystemExit(1)
    with open(OUTPATH, "w", encoding="utf-8") as fh:
        fh.write(page)
    size = os.path.getsize(OUTPATH)
    print("categories: %d (%s)" % (
        len(profiles), ", ".join(p["slug"] for p in profiles)))
    print("owner fields rendered: %d, extra fields rendered: %d" % (
        n_fields, n_extra))
    print("wrote %s (%d bytes)" % (OUTPATH, size))


if __name__ == "__main__":
    main()
