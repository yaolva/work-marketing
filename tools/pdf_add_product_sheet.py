#!/usr/bin/env python3
"""Append one A4 product-tile sheet to a product-catalog PDF.

Reads product tiles (photo, name, article, relative URL) from a saved
category-listing HTML file, clones the PDF's own header/footer bands onto a
new last page, and lays out a tile grid where every tile is a clickable
link annotation to the product page.

Only dependency: pymupdf. No shop-specific strings live in this file --
base URL, file paths, fonts and layout constants all arrive via CLI args.
Idempotent: the script always opens --pdf read-only and writes a fresh
--out file (never appends to its own output).
"""

import argparse
import hashlib
import os
import re
import sys
import urllib.parse
import urllib.request

import pymupdf

# Requested network behaviour: try the full-size original first, fall back
# to the resized thumbnail URL found in the HTML.
SIZE_SEGMENT_RE = re.compile(r"/resize_cache(/.*?)/\d+_\d+_\d+/")

# Palette sampled from the catalog PDF itself.
NEAR_BLACK = (0x23 / 255, 0x1F / 255, 0x20 / 255)
NEAR_BLACK_INT = 0x231F20  # same color as get_text("dict") reports it
GRAY = (0x58 / 255, 0x5A / 255, 0x5B / 255)
TILE_BORDER = (0.62, 0.64, 0.66)
WHITE = (1, 1, 1)
CHIP_FILL = (0xF8 / 255, 0xFB / 255, 1.0)  # document's light #F8FBFF
CHIP_BORDER = (0xD0 / 255, 0xD2 / 255, 0xD3 / 255)  # faint #D0D2D3 outline

PAGE_W, PAGE_H = 595, 842  # A4 portrait in PDF points.
LEFT_MARGIN = 14

# Cloned bands, in PyMuPDF (top-left origin) coordinates, measured on page 1:
# header drawings occupy y 0..83, footer rule + text y 795..842.
HEADER_CLIP = pymupdf.Rect(0, 0, PAGE_W, 83)
FOOTER_CLIP = pymupdf.Rect(0, 795, PAGE_W, PAGE_H)
# Footer page-number zone: the only footer drawing is a thin gray rule at
# y≈800.4 spanning the full width; the old number glyph sits BELOW it
# (span x 296.5-302.5, y 810.5-824.1, PTSans 11pt #58595b on white page
# background). The cover rect therefore starts below the rule so the rule
# stays continuous, and the new digit is drawn into the old span's box.
NUMBER_COVER = pymupdf.Rect(288, 803, 312, 830)
NUMBER_BOX = pymupdf.Rect(288, 811, 312, 827)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0 Safari/537.36"
)


from html.parser import HTMLParser  # noqa: E402  (kept after docstring on purpose)


class ProductCardParser(HTMLParser):
    """Collect article.product-card blocks in document order."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cards = []
        self._cur = None
        self._capture_title = False
        self._capture_sku = False
        self._capture_tag = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "")
        if tag == "article" and "product-card" in cls.split():
            self._cur = {"img": None, "href": None,
                         "title": "", "sku": "", "icons": [],
                         "tags": []}
        if self._cur is None:
            return
        if tag == "img" and "product-card__image" in cls.split():
            if self._cur["img"] is None and a.get("src"):
                self._cur["img"] = a["src"].strip()
        if tag == "img" and "product-card__icon-img" in cls.split():
            if a.get("src"):
                self._cur["icons"].append(
                    {"src": a["src"].strip(),
                     "title": (a.get("title") or "").strip()})
        if tag == "a" and "product-card__title" in cls.split():
            self._cur["href"] = (a.get("href") or "").strip()
        if tag == "span" and "product-card__title-text" in cls.split():
            self._capture_title = True
        if tag == "div" and "product-card__sku" in cls.split():
            self._capture_sku = True
        if tag == "span" and "product-card__tag" in cls.split():
            self._capture_tag = True

    def handle_endtag(self, tag):
        if self._cur is None:
            return
        if tag == "article":
            self._cur["title"] = re.sub(r"\s+", " ",
                                        self._cur["title"]).strip()
            self._cur["sku"] = re.sub(r"\s+", " ",
                                      self._cur["sku"]).strip()
            tags = [re.sub(r"\s+", " ", t).strip()
                    for t in self._cur["tags"]]
            self._cur["material"] = " · ".join(t for t in tags if t)
            if self._cur["title"] and self._cur["href"]:
                self.cards.append(self._cur)
            self._cur = None
        if tag == "span":
            self._capture_title = False
            self._capture_tag = False
        if tag == "div":
            self._capture_sku = False

    def handle_data(self, data):
        if self._cur is None:
            return
        if self._capture_title:
            self._cur["title"] += data
        if self._capture_sku:
            self._cur["sku"] += data
        if self._capture_tag:
            self._cur["tags"].append(data)


def original_size_url(thumb_url):
    """Map a resized-cached CDN URL back to the original upload URL."""
    return SIZE_SEGMENT_RE.sub(r"\1/", thumb_url)


def fetch_bytes(url, timeout=25):
    # Quote path segments (some asset names contain spaces) without
    # touching the scheme/host/query delimiters.
    url = urllib.parse.quote(url, safe=":/%?#=&")
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise ValueError("HTTP %s" % resp.status)
        return resp.read()


def absolutize(raw_src, base_url):
    """Turn protocol-relative/relative image URLs into absolute https URLs."""
    if raw_src.startswith("//"):
        return "https:" + raw_src
    return urllib.parse.urljoin(base_url, raw_src)


def download_photo(card, cache_dir, stats):
    """Return (path_or_None, source_tag). Never raises: placeholder on fail."""
    thumb = absolutize(card["img"], stats["base_url"]) if card["img"] else None
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", card["sku"] or "tile")[-40:]
    # Reuse a previously downloaded file so reruns are byte-deterministic
    # (and avoid refetching). Delete the cache dir for a fresh download.
    for tag in ("original", "fallback"):
        ext = ".png" if (thumb or "").lower().endswith(".png") else ".jpg"
        cached = os.path.join(cache_dir, "%s_%s%s" % (safe, tag, ext))
        if os.path.isfile(cached) and os.path.getsize(cached) > 200:
            stats[tag] += 1
            return cached, tag
    candidates = []
    if thumb:
        candidates.append((original_size_url(thumb), "original"))
        if original_size_url(thumb) != thumb:
            candidates.append((thumb, "fallback"))
        else:
            candidates.append((thumb, "original"))
    for url, tag in candidates:
        try:
            data = fetch_bytes(url)
            if len(data) < 200:
                raise ValueError("suspiciously small file")
            ext = ".png" if url.lower().endswith(".png") else ".jpg"
            path = os.path.join(cache_dir, "%s_%s%s" % (safe, tag, ext))
            with open(path, "wb") as fh:
                fh.write(data)
            stats[tag] += 1
            return path, tag
        except Exception as exc:  # noqa: BLE001 -- any failure -> next source
            stats["errors"].append("%s: %s: %s" % (card["sku"], tag, exc))
    stats["placeholder"] += 1
    return None, "placeholder"


def download_badges(cards, cache_dir, stats):
    """Download badge SVGs; return {url: local_path}. Never raises."""
    by_url = {}
    for card in cards:
        for icon in card["icons"]:
            by_url.setdefault(icon["src"], icon["title"])
    paths = {}
    for raw_src, title in by_url.items():
        url = absolutize(raw_src, stats["base_url"])
        key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
        cached = os.path.join(cache_dir, "badge_%s.svg" % key)
        if os.path.isfile(cached) and os.path.getsize(cached) > 100:
            stats["badges_cached"] += 1
            paths[raw_src] = cached
            continue
        try:
            data = fetch_bytes(url)
            if len(data) < 100 or b"<svg" not in data[:2000].lower():
                raise ValueError("not an SVG document")
            # Validate that the vector path works before caching.
            probe = pymupdf.open(stream=data, filetype="svg")
            assert len(probe) == 1
            probe.close()
            with open(cached, "wb") as fh:
                fh.write(data)
            stats["badges_dl"] += 1
            paths[raw_src] = cached
        except Exception as exc:  # noqa: BLE001 -- skip badge, keep tile
            stats["badges_failed"] += 1
            stats["errors"].append("badge %r: %s" % (title or raw_src, exc))
    return paths


def wrap_text(text, measure, fontsize, max_width):
    """Greedy word wrap using real font metrics; returns list of lines."""
    words, lines, current = text.split(), [], ""
    for word in words:
        trial = (current + " " + word).strip()
        if measure.text_length(trial, fontsize=fontsize) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
            while measure.text_length(current, fontsize=fontsize) > max_width:
                current = current[:-1]
            if not current:
                current = word[:1]
    if current:
        lines.append(current)
    return lines


def normalize_trailer_id(path):
    """Pin the trailer /ID's random second half to a fixed value.

    PyMuPDF generates a fresh random file ID on every save, which would
    break byte-identical reruns. The replacement is the same length, so
    byte offsets and the xref table stay valid.
    """
    with open(path, "rb") as fh:
        data = fh.read()
    fixed = b"0" * 32
    new_data, count = re.subn(rb"/ID\[<([0-9A-Fa-f]+)><([0-9A-Fa-f]+)>\]",
                              lambda m: b"/ID[<%s><%s>]"
                              % (m.group(1), fixed),
                              data)
    assert count == 1, "expected exactly one trailer /ID, found %d" % count
    with open(path, "wb") as fh:
        fh.write(new_data)


def build(args):
    if not os.path.isfile(args.pdf):
        sys.exit("input PDF not found: %s" % args.pdf)
    with open(args.html, encoding="utf-8") as fh:
        html_src = fh.read()
    parser = ProductCardParser()
    parser.feed(html_src)
    if not parser.cards:
        sys.exit("no article.product-card blocks found in HTML")
    cards = parser.cards[:args.max_tiles]
    print("parsed %d product cards, using first %d"
          % (len(parser.cards), len(cards)))

    os.makedirs(args.img_cache_dir, exist_ok=True)
    stats = {"base_url": args.base_url, "original": 0, "fallback": 0,
             "placeholder": 0, "badges_dl": 0, "badges_cached": 0,
             "badges_failed": 0, "errors": []}
    photos = [download_photo(c, args.img_cache_dir, stats) for c in cards]
    print("photos: %d original / %d fallback / %d placeholder"
          % (stats["original"], stats["fallback"], stats["placeholder"]))
    badge_paths = download_badges(cards, args.img_cache_dir, stats)
    print("badges: %d unique SVGs (%d downloaded, %d cached, %d failed)"
          % (len(badge_paths), stats["badges_dl"],
             stats["badges_cached"], stats["badges_failed"]))
    for err in stats["errors"]:
        print("  asset note: %s" % err[:160])
    for i, c in enumerate(cards):
        titles = [ic["title"] or "(untitled)" for ic in c["icons"]]
        print("  tile %d badges: %s" % (i + 1, "; ".join(titles) or "none"))

    src = pymupdf.open(args.pdf)
    assert abs(src[0].rect.width - PAGE_W) < 1
    assert abs(src[0].rect.height - PAGE_H) < 1
    # A second read-only handle: show_pdf_page refuses src == dst document.
    hotel = pymupdf.open(args.pdf)

    page = src.new_page(pno=len(src), width=PAGE_W, height=PAGE_H)
    # 1:1 clone of the catalog's own header and footer bands.
    page.show_pdf_page(HEADER_CLIP, hotel, 0, clip=HEADER_CLIP)
    page.show_pdf_page(FOOTER_CLIP, hotel, 0, clip=FOOTER_CLIP)
    hotel.close()
    # Cover the cloned footer page number (rule line above stays intact),
    # draw the new one into the old span's box.
    page.draw_rect(NUMBER_COVER, color=None, fill=WHITE)
    reg = page.insert_font(fontname="tile-reg", fontfile=args.font_regular)
    head = page.insert_font(fontname="tile-head", fontfile=args.font_heading)
    hint = page.insert_font(fontname="tile-hint", fontfile=args.font_hint)
    measure = pymupdf.Font(fontfile=args.font_regular)
    page.insert_textbox(NUMBER_BOX, "6", fontname="tile-reg", fontsize=11,
                        color=GRAY, align=1)

    # Section heading, continuing the document's own numbering (1..5).
    heading = args.heading_text
    hp = pymupdf.Point(LEFT_MARGIN, 118)
    page.insert_text(hp, heading, fontname="tile-head",
                     fontsize=args.heading_size, color=NEAR_BLACK)
    sub = args.subheading_text
    if sub:
        page.insert_text(pymupdf.Point(LEFT_MARGIN, 133), sub,
                         fontname="tile-hint", fontsize=args.hint_size,
                         color=GRAY)

    across, rows = args.tiles_across, (len(cards) + args.tiles_across - 1) \
        // args.tiles_across
    gap, top, bottom = 8, 146, 786
    col_w = (PAGE_W - 2 * LEFT_MARGIN - (across - 1) * gap) / across
    row_h = (bottom - top) / rows
    name_size, art_size, mat_size = 8, 7.5, 7.5
    name_leading, art_leading, mat_leading = 10, 10, 10
    text_gap = 3
    chip_pad_h, chip_pad_v = 3.0, 1.5
    # Gap between the last name baseline and the chip top must clear the
    # descenders (Cyrillic у/д/р/ф/ц reach ~1.9pt below baseline at 8pt)
    # plus a visible air gap: desc + 2.5pt + chip top padding.
    mat_gap = -measure.descender * name_size + 2.5 + chip_pad_v
    print("mat_gap (baseline->chip-text-top): %.2fpt" % mat_gap)
    max_name_lines = 5
    badge_h = args.badge_height
    badge_gap = 3

    # Convert each unique badge SVG to a one-page PDF once (vector path,
    # deterministic across runs), kept open for show_pdf_page embedding.
    badge_docs = {}
    for raw_src, path in badge_paths.items():
        with open(path, "rb") as fh:
            svg_doc = pymupdf.open(stream=fh.read(), filetype="svg")
        pdf_doc = pymupdf.open(stream=svg_doc.convert_to_pdf(),
                               filetype="pdf")
        svg_doc.close()
        badge_docs[raw_src] = pdf_doc

    check_rects = []
    tile_links = []
    for idx, (card, (photo_path, _tag)) in enumerate(zip(cards, photos)):
        row, col = divmod(idx, across)
        x0 = LEFT_MARGIN + col * (col_w + gap)
        y0 = top + row * row_h
        tile = pymupdf.Rect(x0, y0, x0 + col_w, y0 + row_h - 6)
        assert tile.x1 <= PAGE_W - LEFT_MARGIN + 0.01
        assert tile.y1 <= bottom + 0.01, "tile overruns footer zone"
        page.draw_rect(tile, color=TILE_BORDER, fill=None, width=0.5)

        inner_x0, inner_x1 = tile.x0 + 6, tile.x1 - 6
        # Site-faithful order: photo -> art -> name -> material. The name
        # wraps first so the photo takes the leftover space.
        lines = wrap_text(card["title"], measure, name_size,
                          inner_x1 - inner_x0)
        if len(lines) > max_name_lines:
            lines = lines[:max_name_lines]
            lines[-1] = lines[-1].rstrip()
            while measure.text_length(lines[-1] + "…",
                                      fontsize=name_size) > inner_x1 - inner_x0:
                lines[-1] = lines[-1][:-1]
            lines[-1] += "…"
        material = card.get("material", "")
        if material:
            # One gray line inside the chip; trim with ellipsis if it
            # ever overflows the chip's inner width.
            max_w = (inner_x1 - inner_x0) - 2 * chip_pad_h
            while measure.text_length(material, fontsize=mat_size) \
                    > max_w and len(material) > 1:
                material = material[:-1]
            if material != card["material"]:
                material = material.rstrip() + "…"
        name_h = len(lines) * name_leading
        text_block = art_leading + text_gap + name_h + \
            (mat_gap + mat_leading if material else 0)
        art_top = tile.y1 - 4 - text_block
        photo_top = tile.y0 + 4
        photo_h = art_top - 4 - photo_top
        assert photo_h >= 30, "tile too short for photo: %s" % card["sku"]

        if photo_path:
            try:
                with open(photo_path, "rb") as fh:
                    blob = fh.read()
                pix = pymupdf.Pixmap(blob)
                iw, ih = pix.w, pix.h
                scale = min((inner_x1 - inner_x0) / iw, photo_h / ih)
                dw, dh = iw * scale, ih * scale
                cx = (inner_x0 + inner_x1) / 2
                r = pymupdf.Rect(cx - dw / 2, photo_top,
                                 cx + dw / 2, photo_top + dh)
                page.insert_image(r, stream=blob)
                check_rects.append(("img", r))
            except Exception as exc:  # noqa: BLE001 -- placeholder instead
                print("  image insert failed %s: %s" % (card["sku"], exc))
                photo_path = None
        if not photo_path:
            page.draw_rect(pymupdf.Rect(inner_x0, photo_top,
                                        inner_x1, photo_top + photo_h),
                           color=(0.8, 0.8, 0.8), fill=(0.94, 0.94, 0.94),
                           width=0.4)

        # All three text lines left-aligned at the content edge.
        order_y = []
        page.insert_text(
            pymupdf.Point(inner_x0, art_top + art_size), card["sku"],
            fontname="tile-reg", fontsize=art_size, color=GRAY)
        order_y.append(("art", art_top + art_size))
        name_base = art_top + art_leading + text_gap + name_size
        for li, line in enumerate(lines):
            y = name_base + li * name_leading
            page.insert_text(pymupdf.Point(inner_x0, y), line,
                             fontname="tile-reg",
                             fontsize=name_size, color=NEAR_BLACK)
            order_y.append(("name", y))
        if material:
            mat_y = (name_base + (len(lines) - 1) * name_leading
                     + mat_gap + mat_size)
            mat_w = measure.text_length(material, fontsize=mat_size)
            # Site tag-chip look in the document's own palette:
            # light #F8FBFF fill, faint light-gray border, left-aligned.
            chip = pymupdf.Rect(inner_x0, mat_y - mat_size - chip_pad_v,
                                inner_x0 + mat_w + 2 * chip_pad_h,
                                mat_y + chip_pad_v + 1.0)
            assert chip in tile, "chip outside tile: %s" % chip
            page.draw_rect(chip, color=CHIP_BORDER, fill=CHIP_FILL,
                           width=0.4)
            # NOTE: Rect.intersect() mutates in place in this PyMuPDF
            # version, so snapshot a copy for later diagnostics.
            check_rects.append(("chip", pymupdf.Rect(chip)))
            page.insert_text(pymupdf.Point(inner_x0 + chip_pad_h, mat_y),
                             material, fontname="tile-reg",
                             fontsize=mat_size, color=GRAY)
            order_y.append(("mat", mat_y))
            check_rects.append(("matx", round(inner_x0 + chip_pad_h, 3)))
        check_rects.append(("textx", (round(inner_x0, 3), len(lines))))
        # AC-G3: vertical order photo -> art -> name -> material.
        kinds = [k for k, _y in order_y]
        assert kinds[0] == "art" and kinds[1] == "name", kinds
        assert not material or kinds[-1] == "mat", kinds
        ys = [y for _k, y in order_y]
        assert all(b > a for a, b in zip(ys, ys[1:])), order_y
        text_zone = pymupdf.Rect(inner_x0, art_top,
                                 inner_x1, ys[-1] + 2)
        photo_rect = pymupdf.Rect(inner_x0, photo_top,
                                  inner_x1, photo_top + photo_h)
        # Badge icons: vector overlay at the top-left of the photo area,
        # in site order, one compact row. Never touches text zones.
        bx = inner_x0 + 2
        for icon in card["icons"]:
            bdoc = badge_docs.get(icon["src"])
            if bdoc is None:
                continue  # download/convert failed; tile keeps no badge
            srect = bdoc[0].rect
            bw = badge_h * (srect.width / srect.height)
            brect = pymupdf.Rect(bx, photo_top + 2, bx + bw,
                                 photo_top + 2 + badge_h)
            assert brect in photo_rect, \
                "badge outside photo area: %s" % brect
            assert brect in tile, "badge outside tile: %s" % brect
            page.show_pdf_page(brect, bdoc, 0, clip=srect,
                               keep_proportion=True)
            check_rects.append(("badge", brect))
            assert brect.intersect(text_zone).is_empty, \
                "badge touches text: %s" % brect
            bx = brect.x1 + badge_gap
        check_rects.append(("tile", tile))
        check_rects.append(("nametext", text_zone))
        check_rects.append(("photoh", round(photo_h, 2)))
        if material:
            upper = pymupdf.Rect(inner_x0, art_top,
                                 inner_x1, mat_y - mat_size - chip_pad_v - 1)
            assert chip.intersect(upper).is_empty, \
                "chip touches name/art: %s" % chip
            assert chip.intersect(photo_rect).is_empty, \
                "chip touches photo: %s" % chip

        full_url = urllib.parse.urljoin(args.base_url, card["href"])
        tile_links.append((tile, full_url))

    # Whole-tile LINK_URI annotations go on AFTER all content so the
    # annotation area wins clicks over the embedded artwork.
    for tile, full_url in tile_links:
        page.insert_link({"kind": 2, "from": tile, "uri": full_url})

    # Geometry self-check: everything inside the page, tiles disjoint.
    bounds = pymupdf.Rect(0, 0, PAGE_W, PAGE_H)
    assert bounds.contains(HEADER_CLIP) and bounds.contains(FOOTER_CLIP)
    tiles = [r for kind, r in check_rects if kind == "tile"]
    for t in tiles:
        assert t in bounds, "tile outside page: %s" % t
    # Art/name text starts at the tile content left edge; material text
    # sits inside the chip's left padding when the chip is on.
    textx = [v for kind, v in check_rects if kind == "textx"]
    assert len(textx) == len(tiles)
    for (x, _nlines), t in zip(textx, tiles):
        assert abs(x - (t.x0 + 6)) < 0.01, "text misaligned: %s in %s" % (x, t)
    print("text left-x values (tile content edge): %s"
          % sorted(set(x for x, _n in textx)))
    matx = [v for kind, v in check_rects if kind == "matx"]
    print("material text left-x values: %s" % sorted(set(matx)))
    chips = [r for kind, r in check_rects if kind == "chip"]
    print("chips drawn: %d; sample chip rect: %s" % (
        len(chips), chips[0] if chips else None))
    heights = [v for kind, v in check_rects if kind == "photoh"]
    print("photo heights: min=%.1f max=%.1f (floor 30)" % (min(heights),
                                                          max(heights)))
    for i in range(len(tiles)):
        for j in range(i + 1, len(tiles)):
            # Copies: Rect.intersect() mutates in place in this version.
            assert tiles[i].is_empty or tiles[j].is_empty \
                or pymupdf.Rect(tiles[i]).intersect(tiles[j]).is_empty, \
                "tiles overlap: %s %s" % (tiles[i], tiles[j])

    for bdoc in badge_docs.values():
        bdoc.close()

    src.save(args.out, garbage=4, deflate=True)
    src.close()
    normalize_trailer_id(args.out)

    # Verify on the saved file (note: in this PyMuPDF version freshly
    # inserted links only materialize after save + reopen).
    doc = pymupdf.open(args.out)
    assert len(doc) == len(pymupdf.open(args.pdf)) + 1
    last = doc[-1]
    links = [ln for ln in last.get_links() if ln["kind"] == 2]
    assert len(links) == len(cards), \
        "links %d != tiles %d" % (len(links), len(cards))
    print("tiles: %d (%d across x %d rows)" % (len(cards), across, rows))
    for ln in links[:3]:
        print("link: %s" % ln["uri"])
    for c in cards[:3]:
        print("name: %s | %s | %s" % (c["title"][:80], c["sku"],
                                      c.get("material", "")))
    print("materials:")
    for i, c in enumerate(cards):
        print("  tile %d material: %s" % (i + 1, c.get("material") or "none"))
    last.get_pixmap(matrix=pymupdf.Matrix(150 / 72, 150 / 72)) \
        .save(args.out_preview)
    # Measured overlap guard (replaces the old predicted name-zone rect,
    # which missed descenders): real rendered name-span bottoms vs chip
    # tops, per tile, gap >= 2pt everywhere.
    dd = last.get_text("dict")
    name_spans = []
    for b in dd["blocks"]:
        if b.get("type", 0) != 0:
            continue
        for l in b["lines"]:
            for s in l["spans"]:
                if abs(s["size"] - name_size) < 0.05 and \
                        s["color"] == NEAR_BLACK_INT:
                    name_spans.append(pymupdf.Rect(s["bbox"]))
    gaps = []
    for ti, (t, chip) in enumerate(zip(tiles, chips)):
        bottoms = [r.y1 for r in name_spans
                   if r.x0 >= t.x0 - 1 and r.x1 <= t.x1 + 1
                   and r.y0 >= t.y0 and r.y1 <= t.y1]
        assert bottoms, "no name spans found in tile %d" % (ti + 1)
        gap = chip.y0 - max(bottoms)
        gaps.append(gap)
        assert gap >= 2.0, \
            "tile %d: name/chip gap %.2fpt < 2pt" % (ti + 1, gap)
        for r in name_spans:
            if r.x0 >= t.x0 - 1 and r.x1 <= t.x1 + 1 and \
                    r.y0 >= t.y0 and r.y1 <= t.y1:
                # Copy: Rect.intersect() mutates in place here.
                assert pymupdf.Rect(chip).intersect(r).is_empty, \
                    "tile %d: chip touches name text" % (ti + 1)
    print("measured name-bottom -> chip-top gaps: min=%.2fpt "
          "(tile %d), all >= 2pt, no intersections"
          % (min(gaps), gaps.index(min(gaps)) + 1))
    text = last.get_text()
    flat = re.sub(r"\s+", " ", text)
    missing = [c["title"][:30] for c in cards
               if c["title"][:30] not in flat]
    assert not missing, "names missing from text layer: %s" % missing[:3]
    print("preview: %s" % args.out_preview)
    print("text excerpt:")
    for line in [ln for ln in text.split("\n") if ln.strip()][:5]:
        print("  %s" % line[:100])
    doc.close()
    print("wrote %s" % args.out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--html", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--tiles-across", type=int, default=3)
    ap.add_argument("--max-tiles", type=int, default=15)
    ap.add_argument("--out-preview", default=None)
    ap.add_argument("--img-cache-dir", default=None)
    ap.add_argument("--font-regular",
                    default="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    ap.add_argument("--font-bold",
                    default="/usr/share/fonts/truetype/dejavu/"
                            "DejaVuSans-Bold.ttf")
    ap.add_argument("--badge-height", type=float, default=15.0,
                    help="badge icon height in pt")
    ap.add_argument("--font-heading",
                    default="/usr/share/fonts/truetype/dejavu/"
                            "DejaVuSansCondensed-Bold.ttf",
                    help="section-heading face: static condensed bold, "
                         "rendered extent matched to the original DemiCond "
                         "headings")
    ap.add_argument("--heading-size", type=float, default=13.0)
    ap.add_argument("--font-hint",
                    default="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                    help="hint-line face: page-5 reference sentence runs "
                         "Franklin Medium 10.8pt (commercial face, not "
                         "installed); closest installed regular face")
    ap.add_argument("--hint-size", type=float, default=10.8)
    ap.add_argument("--heading-text",
                    default="6. Товары раздела на сайте")
    ap.add_argument("--subheading-text",
                    default="Нажмите на плитку, чтобы открыть товар на сайте")
    args = ap.parse_args(argv)
    if not args.out_preview:
        args.out_preview = os.path.join(os.path.dirname(args.out) or ".",
                                        "preview_page6.png")
    if not args.img_cache_dir:
        args.img_cache_dir = os.path.join(
            os.path.dirname(args.out) or ".", "img_cache_pdf_tiles")
    build(args)


if __name__ == "__main__":
    main()
