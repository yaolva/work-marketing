"""make_exemplar tool tests: saved admin page -> compose exemplar file.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network, stdlib only. The fixture is a small synthetic saved-admin
page (bridge/tests/fixtures/) reproducing the textarea shape of a real
Ctrl+S card-edit page; the real materials/*.htm pages stay gitignored
and are exercised manually, never committed.
"""

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402  (sanity: tool + executor agree)

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _cand in ("/app/tools", os.path.join(_REPO_ROOT, "tools")):
    if os.path.isdir(_cand) and _cand not in sys.path:
        sys.path.insert(0, _cand)
import make_exemplar as mx  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures",
                       "saved_admin_detail.html")


def read_fixture():
    with open(FIXTURE, "r", encoding="utf-8") as handle:
        return handle.read()


# ---- extraction from the saved-page shape ----

def test_extract_detail_html_from_fixture():
    detail = mx.extract_detail_html(read_fixture())
    assert "<h2" in detail
    assert "Fixture widget series FW-10" in detail
    # Unescaped exactly once (tags are real tags now, not entities).
    assert "&lt;" not in detail


def test_extract_missing_textarea_exits():
    with pytest.raises(SystemExit):
        mx.extract_detail_html("<html><body>no editor here</body></html>")


# ---- cleaning: images out, structure kept ----

def test_clean_drops_images_and_normalizes_slot():
    detail = mx.extract_detail_html(read_fixture())
    cleaned, dropped = mx.clean_exemplar(detail)
    assert dropped == 1
    assert "<img" not in cleaned
    assert "http" not in cleaned.casefold()
    # The image-only centered paragraph becomes the canonical slot.
    assert mx.DRAWING_SLOT in cleaned
    # Structure preserved: marked note, h2s, table all survive.
    assert 'class="marked"' in cleaned
    assert "<table" in cleaned
    assert mx.h2_titles(cleaned) == ["Характеристики", "Размеры"]


def test_clean_leaves_text_centered_paragraph_alone():
    detail = "<p>Intro.</p>" \
        '<p style="text-align: center;">Keep this caption.</p>' \
        "<h2>Размеры</h2><table><tr><td>8</td></tr></table>"
    cleaned, dropped = mx.clean_exemplar(detail)
    assert dropped == 0
    assert "Keep this caption." in cleaned
    assert mx.DRAWING_SLOT not in cleaned


def test_h2_titles_non_string_or_empty():
    assert mx.h2_titles("") == []
    assert mx.h2_titles(None) == []
    assert mx.h2_titles("<p>No headings.</p>") == []


# ---- input resolution ----

def test_find_saved_page_file_and_missing(tmp_path):
    assert mx.find_saved_page(FIXTURE) == FIXTURE
    with pytest.raises(SystemExit):
        mx.find_saved_page(str(tmp_path / "no-such-file.htm"))
    empty = str(tmp_path / "empty-dir")
    os.makedirs(empty)
    with pytest.raises(SystemExit):
        mx.find_saved_page(empty)


def test_find_saved_page_ctrl_s_directory(tmp_path):
    """Ctrl+S layout (page.htm + page_files/): the page file wins."""
    target = str(tmp_path / "card-dir")
    os.makedirs(os.path.join(target, "page_files"))
    shutil.copy(FIXTURE, os.path.join(target, "page.htm"))
    assert mx.find_saved_page(target) == os.path.join(target, "page.htm")


def test_resolve_output_path(tmp_path):
    assert mx.resolve_output_path("drills").endswith(
        os.path.join("compose_exemplars", "drills.html"))
    assert mx.resolve_output_path("drills", "l").endswith(
        os.path.join("compose_exemplars", "drills-L.html"))
    assert mx.resolve_output_path("  ") .endswith(
        os.path.join("compose_exemplars", "unknown.html"))


# ---- end to end: fixture -> exemplar file ----

def test_main_writes_exemplar_file(tmp_path, capsys):
    out = str(tmp_path / "widgets.html")
    assert mx.main([FIXTURE, "--category", "widgets", "--out", out]) == 0
    with open(out, encoding="utf-8") as handle:
        written = handle.read()
    assert "<img" not in written
    assert "http" not in written.casefold()
    assert "<table" in written
    assert mx.h2_titles(written) == ["Характеристики", "Размеры"]
    # Same normalization the executor/validator consume: the written
    # exemplar drives the validator's required h2 set directly.
    assert hx_validator_titles(written) == ["Характеристики", "Размеры"]
    printed = capsys.readouterr().out
    assert "Характеристики" in printed and "Размеры" in printed
    assert "images dropped: 1" in printed


def hx_validator_titles(exemplar_html):
    """Validator-side view of the tool output (shared helper)."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from validator import exemplar_section_titles
    return exemplar_section_titles(exemplar_html)


def test_main_directory_input(tmp_path, capsys):
    target = str(tmp_path / "card-dir")
    os.makedirs(os.path.join(target, "page_files"))
    shutil.copy(FIXTURE, os.path.join(target, "page.htm"))
    out = str(tmp_path / "widgets.html")
    assert mx.main([target, "--category", "widgets",
                    "--out", out]) == 0
    with open(out, encoding="utf-8") as handle:
        assert "<table" in handle.read()
    assert "page.htm" in capsys.readouterr().out


def test_main_bad_category_exits_nonzero(tmp_path):
    with pytest.raises(SystemExit):
        mx.main([FIXTURE, "--category", "widgets",
                 "--variant", "X",
                 "--out", str(tmp_path / "x.html")])
