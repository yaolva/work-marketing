"""Compose page-digest tests: slim text extraction from page HTML.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network: pure-function tests, no fetch involved.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402


FIXTURE_HTML = """<html><head><title>Cutter S20R</title>
<style>.x{color:red}</style>
<script>var bx = 1; BX.adminMenu.show("junk");</script>
</head><body>
<header class="site-header">Shop header nav home contacts</header>
<nav class="main-menu"><ul><li>Catalog</li><li>Contacts</li></ul></nav>
<div class="breadcrumb">Home / Catalog / Cutters</div>
<aside class="sidebar">sidebar promo junk, buy now</aside>
<noscript>enable javascript to view</noscript>
<main><h1>Cutter S20R</h1>
<p>Holder for square inserts, designation S20R-SCLCR09.</p>
<p>Diameter 20 mm, length 250 mm, insert CCMT09.</p></main>
<footer class="site-footer">footer contacts copyright 2026</footer>
</body></html>"""


def test_digest_keeps_product_text():
    digest = hx.extract_page_digest(FIXTURE_HTML)
    for keeper in ("Cutter S20R", "S20R-SCLCR09", "Diameter 20 mm",
                   "insert CCMT09"):
        assert keeper in digest


def test_digest_drops_scripts_styles_chrome():
    digest = hx.extract_page_digest(FIXTURE_HTML)
    for junk in ("BX.adminMenu", ".x{color", "enable javascript",
                 "Shop header", "sidebar promo", "copyright",
                 "Home / Catalog"):
        assert junk not in digest


def test_digest_plain_page_passes_through():
    html = ("<html><body><h1>Drill 10mm</h1>"
            "<p>High-speed steel drill, length 120 mm.</p></body></html>")
    digest = hx.extract_page_digest(html)
    assert "Drill 10mm" in digest
    assert "length 120 mm" in digest


def test_digest_empty_input_means_empty():
    assert hx.extract_page_digest("") == ""
    assert hx.extract_page_digest("<html><body></body></html>") == ""


def test_compose_digest_chars_default_is_20000():
    assert hx.COMPOSE_DIGEST_CHARS == 20000


def test_digest_cap_truncates_at_paragraph_boundary(monkeypatch):
    monkeypatch.setattr(hx, "COMPOSE_DIGEST_CHARS", 100)
    paras = ["Paragraph %d carries enough words to exceed the cap." % i
             for i in range(10)]
    html = ("<html><body>"
            + "".join("<p>%s</p>" % text for text in paras)
            + "</body></html>")
    digest = hx.extract_page_digest(html)
    assert len(digest) <= 100
    chunks = digest.split("\n\n")
    assert len(chunks) >= 1
    # Every surviving chunk is a COMPLETE original paragraph (no
    # mid-paragraph cut): the digest ends at a paragraph boundary.
    assert all(chunk in paras for chunk in chunks)
    # And the cap actually bit (the full text is far longer).
    assert len("\n\n".join(paras)) > 100


def test_digest_explicit_cap_word_boundary():
    html = "<html><body><p>%s</p></body></html>" % ("word " * 200)
    digest = hx.extract_page_digest(html, cap=50)
    assert len(digest) <= 50
    assert digest == digest.rstrip()
