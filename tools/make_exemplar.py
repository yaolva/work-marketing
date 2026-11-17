#!/usr/bin/env python3
"""Build a compose exemplar from a saved Bitrix admin card-edit page.

The owner saves a real filled card page (Ctrl+S, "Webpage, Complete")
into materials/ (gitignored); this tool extracts the DETAIL_TEXT editor
content from that saved admin page - the same textarea the exemplars in
knowledge/compose_exemplars/ were originally taken from - drops image
tags (exemplars carry no image bytes/URLs), normalizes the empty
centered drawing slot, and writes
knowledge/compose_exemplars/<category>[-R|-L].html.

Usage:
    python3 tools/make_exemplar.py <saved-page-or-dir> --category <slug>
        [--variant R|L] [--out PATH]

saved-page-or-dir is either a single .htm/.html file or a Ctrl+S
directory (the page file inside it is picked automatically). The tool
prints the extracted <h2> block titles as a summary and never prints
the admin host (the saved page's host is irrelevant to the output).

Stdlib only. Never raises on bad shapes: usage errors exit 2,
extraction/content errors exit 1 with a message.
"""

import argparse
import html
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_EXEMPLAR_DIR = os.path.join(REPO_ROOT, "knowledge",
                                    "compose_exemplars")

# The visual-editor textarea of the admin card-edit page. The id is
# stable Bitrix editor chrome (bxed_<FIELD>); matching is on the id
# attribute, never on cosmetic classes.
TEXTAREA_RE = re.compile(
    r'<textarea\b[^>]*\bid\s*=\s*["\']?bxed_DETAIL_TEXT["\']?[^>]*>'
    r"(.*?)</textarea\s*>",
    flags=re.IGNORECASE | re.DOTALL)
IMG_RE = re.compile(r"<img\b[^>]*>", flags=re.IGNORECASE)
H2_RE = re.compile(r"<h2\b[^>]*>(.*?)</h2\s*>",
                   flags=re.IGNORECASE | re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")
COMMENT_RE = re.compile(r"<!--.*?-->", flags=re.DOTALL)
CENTERED_P_RE = re.compile(
    r"<p\b[^>]*style\s*=\s*[\"'][^\"']*text-align\s*:\s*center[^\"']*"
    r"[\"'][^>]*>\s*(?:<!--.*?-->\s*)?</p\s*>",
    flags=re.IGNORECASE | re.DOTALL)

# Canonical empty drawing slot (the owner pastes the product drawing
# image here): matches the committed turning-tools exemplar convention.
DRAWING_SLOT = ("<p style=\"text-align: center;\">\n"
                " <!-- drawing image inserted by owner -->\n"
                "</p>")


def sanitize_slug(text):
    """Filesystem-safe category slug (same rule as the executor)."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_",
                  str(text or "")).strip("_") or "unknown"


def find_saved_page(path):
    """Resolve the saved-page file from a file path or a Ctrl+S dir."""
    if os.path.isfile(path):
        return path
    if os.path.isdir(path):
        candidates = [
            os.path.join(path, name) for name in sorted(os.listdir(path))
            if os.path.isfile(os.path.join(path, name))
            and name.lower().endswith((".htm", ".html"))]
        if not candidates:
            raise SystemExit(
                "error: no .htm/.html page file inside %s"
                % os.path.basename(path))
        if len(candidates) > 1:
            # The page file dwarfs any resource stub: largest wins.
            candidates.sort(key=lambda item: os.path.getsize(item),
                            reverse=True)
        return candidates[0]
    raise SystemExit("error: no such file or directory: %s" % path)


def extract_detail_html(page_text):
    """Unescaped DETAIL_TEXT editor content of a saved admin page."""
    match = TEXTAREA_RE.search(page_text)
    if match is None:
        raise SystemExit(
            "error: DETAIL_TEXT editor textarea (id bxed_DETAIL_TEXT) "
            "not found in the saved page")
    return html.unescape(match.group(1))


def _slot_replacement(match):
    """Canonical drawing slot for an image-only centered paragraph."""
    text = TAG_RE.sub(" ", COMMENT_RE.sub(" ", match.group(0)))
    if re.sub(r"\s+", "", html.unescape(text)):
        return match.group(0)  # carries real text: leave alone
    return DRAWING_SLOT


def clean_exemplar(detail_html):
    """Drop images, normalize the drawing slot.

    Returns (cleaned_html, images_dropped_count). Image tags are
    removed entirely (exemplars carry 0 image bytes/URLs); a centered
    paragraph left empty by the removal becomes the canonical drawing
    slot. h2/p/table structure is preserved untouched.
    """
    dropped = len(IMG_RE.findall(detail_html))
    cleaned = IMG_RE.sub("", detail_html)
    cleaned = CENTERED_P_RE.sub(_slot_replacement, cleaned)
    return cleaned, dropped


def h2_titles(cleaned_html):
    """Tag-free <h2> block titles of exemplar HTML, in order."""
    if not isinstance(cleaned_html, str) or not cleaned_html:
        return []
    titles = []
    for match in H2_RE.finditer(cleaned_html):
        text = re.sub(r"\s+", " ",
                      html.unescape(TAG_RE.sub(" ", match.group(1)))).strip()
        if text:
            titles.append(text)
    return titles


def resolve_output_path(category, variant=None):
    """Default exemplar path for a category (+ optional R/L variant)."""
    slug = sanitize_slug(category)
    if variant:
        slug += "-" + variant.upper()
    return os.path.join(DEFAULT_EXEMPLAR_DIR, slug + ".html")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saved_page",
                        help="saved admin page (.htm/.html) or its "
                             "Ctrl+S directory")
    parser.add_argument("--category", required=True,
                        help="category slug (exemplar file stem)")
    parser.add_argument("--variant", choices=("R", "L", "r", "l"),
                        default=None,
                        help="execution variant suffix (-R/-L)")
    parser.add_argument("--out", default=None,
                        help="output path override (default: "
                             "knowledge/compose_exemplars/<category>[-R|-L].html)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    page_file = find_saved_page(args.saved_page)
    with open(page_file, "r", encoding="utf-8",
              errors="replace") as handle:
        page_text = handle.read()
    detail_html = extract_detail_html(page_text)
    cleaned, dropped = clean_exemplar(detail_html)
    if "http" in cleaned.casefold():
        raise SystemExit(
            "error: output still contains a URL ('http') after image "
            "stripping - refusing to write; inspect the saved page")
    titles = h2_titles(cleaned)
    out_path = args.out or resolve_output_path(args.category,
                                               args.variant)
    parent = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(cleaned.strip())
    repo_rel = os.path.relpath(os.path.abspath(out_path), REPO_ROOT)
    shown = repo_rel if not repo_rel.startswith("..") \
        else os.path.abspath(out_path)
    print("exemplar input: %s" % os.path.basename(page_file))
    print("exemplar written: %s (%d chars)" % (shown, len(cleaned)))
    print("images dropped: %d" % dropped)
    print("h2 blocks (%d): %s" % (len(titles), " | ".join(titles)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
