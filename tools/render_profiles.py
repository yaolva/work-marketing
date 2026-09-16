#!/usr/bin/env python3
"""Render Stage 3 knowledge profiles as an owner-friendly offline HTML page.

Reads knowledge/categories/*.json (reviewer-passed, already sanitized) and
writes knowledge/profiles-card.html — a single self-contained page (inline
CSS only, no external assets, works from file://) that shows each category
"like a product card on the site".

Usage:
  python3 tools/render_profiles.py
"""
import glob
import html as H
import json
import os
import re
from html.parser import HTMLParser

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATDIR = os.path.join(REPO, "knowledge", "categories")
OUTPATH = os.path.join(REPO, "knowledge", "profiles-card.html")

# Tags allowed inside rendered html_text examples. Everything else is
# unwrapped (children kept) or dropped (see DROP_TAGS). No <a href> is kept:
# example fragments must not link anywhere (spec: no links to unknown
# domains); link text itself is preserved.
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
                continue  # strip event handlers
            if name in ("href", "src", "action", "xlink:href",
                        "longdesc", "data", "formaction"):
                continue  # no links / external refs
            if value is not None and "javascript:" in value.lower():
                continue
            if name == "style":
                # inline presentation only; drop url()/expression() payloads
                if re.search(r"url\s*\(|expression\s*\(", value, re.I):
                    continue
                clean.append((name, value))
            elif name in ("title", "lang"):
                clean.append((name, value))
            # all other attributes (class, id, width, ...) are dropped:
            # layout comes from our own stylesheet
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
                # close up to the matching opener (fragments may be cut)
                while self._open:
                    top = self._open.pop()
                    self._out.append("</%s>" % top)
                    if top == tag:
                        break
            # else: stray closer in a truncated fragment — ignore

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
    """Return sanitized rich HTML for one html_text example (content kept)."""
    parser = _Sanitizer()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        return H.escape(raw)
    return parser.result() or H.escape(raw)


def badge(code, value_type):
    return ('<span class="badge">%s</span> '
            '<span class="badge">%s</span>') % (
                H.escape(code), H.escape(value_type))


def render_examples(field):
    """Render example values: rich HTML for html_text, plain list otherwise."""
    examples = field.get("examples", [])
    if not examples:
        return '<p class="noex">— примеров нет —</p>'
    vtype = field.get("value_type", "")
    parts = []
    if vtype == "html_text":
        for ex in examples:
            parts.append('<div class="rich">%s</div>' % sanitize_fragment(ex))
            parts.append(
                '<details class="src"><summary>исходник</summary>'
                '<pre>%s</pre></details>' % H.escape(ex))
    else:
        items = "".join("<li>%s</li>" % H.escape(ex) for ex in examples)
        parts.append('<ul class="plain">%s</ul>' % items)
    return "\n".join(parts)


def render_field(field):
    absent = field.get("absent_for_category", False) or not field.get(
        "examples")
    cls = "field absent" if absent else "field"
    absent_tag = (' <span class="absent-label">нет в категории</span>'
                  if absent else "")
    note = field.get("note")
    note_html = ('<p class="note">%s</p>' % H.escape(note)) if note else ""
    return (
        '<article class="%s">\n'
        '  <h3>%s%s</h3>\n'
        '  <p class="meta">%s <span class="ratio">заполнено: %s</span></p>\n'
        '  %s\n'
        '  %s\n'
        '</article>' % (
            cls, H.escape(field["name"]), absent_tag,
            badge(field["code"], field.get("value_type", "?")),
            H.escape(field.get("filled_in", "?")),
            note_html, render_examples(field)))


def render_extra(extra):
    items = "".join("<li>%s</li>" % H.escape(ex)
                    for ex in extra.get("examples", []))
    ex_html = ('<ul class="plain">%s</ul>' % items) if items else \
        '<p class="noex">— примеров нет —</p>'
    return (
        '<article class="field extra">\n'
        '  <h3>%s</h3>\n'
        '  <p class="meta">%s <span class="ratio">заполнено: %s</span></p>\n'
        '  %s\n'
        '</article>' % (
            H.escape(extra.get("label", "?")),
            badge(extra.get("code", "?"), extra.get("value_type", "?")),
            H.escape(extra.get("filled_in", "?")), ex_html))


CSS = """
:root { color-scheme: light dark; }
body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  max-width: 900px; margin: 0 auto; padding: 1.2em;
  background: #fff; color: #1a1a1a; line-height: 1.5; }
@media (prefers-color-scheme: dark) {
  body { background: #161616; color: #e2e2e2; }
}
h1 { font-size: 1.5em; }
h2.cat { font-size: 1.25em; margin-top: 2em;
  border-top: 2px solid #888; padding-top: 0.8em; }
.check { border: 1px solid #888; border-radius: 8px; padding: 0.8em 1em; }
.check li { margin: 0.4em 0; list-style: none; }
.check ul { padding-left: 0.5em; }
nav.toc a { margin-right: 0.8em; }
.field { border: 1px solid #888; border-radius: 8px;
  padding: 0.7em 1em; margin: 0.8em 0; }
.field h3 { margin: 0 0 0.2em; font-size: 1.1em; }
.field.extra h3 { font-size: 1em; }
.meta { margin: 0.1em 0 0.6em; font-size: 0.85em; }
.badge { display: inline-block; border: 1px solid #888; border-radius: 999px;
  padding: 0 0.6em; font-size: 0.8em; font-family: monospace;
  white-space: nowrap; }
.ratio { margin-left: 0.6em; }
.absent { opacity: 0.55; }
.absent-label { font-size: 0.75em; font-weight: normal;
  border: 1px dashed #888; border-radius: 4px; padding: 0 0.5em;
  margin-left: 0.6em; white-space: nowrap; }
.rich { border-left: 3px solid #888; padding: 0.2em 0 0.2em 0.8em;
  margin: 0.5em 0; }
.rich p, .rich ul { margin: 0.4em 0; }
ul.plain { margin: 0.4em 0; padding-left: 1.4em; }
ul.plain li { margin: 0.25em 0; }
.noex { font-style: italic; opacity: 0.7; }
.note { font-size: 0.85em; font-style: italic; }
details.src { font-size: 0.8em; opacity: 0.85; }
details.src pre { white-space: pre-wrap; word-break: break-word;
  font-size: 0.85em; }
.cards { font-size: 0.85em; }
footer { margin-top: 2.5em; font-size: 0.8em; opacity: 0.7; }
"""

CHECKLIST = """<section class="check">
<h2>Что проверить</h2>
<ul>
<li>☐ <b>Путаница Ураган/Стайер в профиле «Резка»</b> — у полотна Uragan бренд
подтянулся как Stayer? Исправить бренд у полотен по дереву на Uragan.</li>
<li>☐ <b>Поле ISO нигде не заполнено</b> — удалить из списка заполняемых
или оставить на будущее?</li>
<li>☐ <b>Дополнительные поля</b> (артикул, штрих-код, старая цена,
менеджер, код товара для поиска и др.) — оставить в профилях или убрать?</li>
</ul>
</section>"""

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Профили категорий — проверка</title>
<style>%s</style>
</head>
<body>
<h1>Профили категорий — проверка</h1>
<p>Значения показаны как есть из заполненных карточек (дословно).
Поля HTML-текста отображены как в карточке товара; полный исходник —
под спойлером «исходник». Бледные поля с пометкой «нет в категории»
в этой категории не заполняются.</p>
%s
<nav class="toc"><p>%s</p></nav>
%s
<footer>Сгенерировано скриптом tools/render_profiles.py из
knowledge/categories/*.json. Только локальные данные, внешних запросов нет.</footer>
</body>
</html>
"""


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
    n_fields = 0
    n_extra = 0
    for prof in profiles:
        slug = prof["slug"]
        toc.append('<a href="#%s">%s</a>' % (H.escape(slug),
                                            H.escape(prof["category"])))
        cards = "".join("<li>%s</li>" % H.escape(c)
                        for c in prof.get("cards", []))
        body = "\n".join(render_field(f) for f in prof["fields"])
        n_fields += len(prof["fields"])
        extra = ""
        if prof.get("extra_fields"):
            extra = ("<h3>Дополнительные поля "
                     "(часто заполняются в этой категории)</h3>\n"
                     + "\n".join(render_extra(e)
                                  for e in prof["extra_fields"]))
            n_extra += len(prof["extra_fields"])
        sections.append(
            '<section id="%s">\n<h2 class="cat">%s '
            '<small>(%s, карточек: %d)</small></h2>\n'
            '<ul class="cards">%s</ul>\n%s\n%s\n</section>' % (
                H.escape(slug), H.escape(prof["category"]),
                H.escape(slug), prof.get("card_count", 0),
                cards, body, extra))
    page = PAGE % (CSS, CHECKLIST, " · ".join(toc), "\n".join(sections))
    # offline guarantee: no external refs may sneak in (we emit none)
    assert "http://" not in page and "https://" not in page, \
        "external URL leaked into page"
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
