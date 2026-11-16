"""One-time PHOTOS calibration downloader (committed, safe to commit).

Reads the owner's saved admin pages (materials/Правый.htm,
materials/Левый.htm), extracts the store host AND the three image
relative paths at RUNTIME (nothing host-specific is printed, logged,
or stored — output mentions basenames, byte counts and dimensions
only), then downloads exactly three files into materials/calibration/:

    ri43093.jpg   R product photo (DETAIL_PICTURE, 513x485)
    ri46517.jpg   L product photo (DETAIL_PICTURE, 493x530)
    ri43093-5.jpg drawing (medialibrary embed, alt ends with the
                  drawing marker)

Each download is verified (JPEG magic + Pillow dimensions where
expected). Exit 0 on success, 2 on host/path extraction failure,
3 on download/verification failure.

Network: exactly 3 GETs to the store host (owner-approved calibration
step). Stdlib + Pillow only.
"""

import os
import re
import sys
import urllib.parse
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIGHT_PAGE = os.path.join(REPO_ROOT, "materials", "Правый.htm")
LEFT_PAGE = os.path.join(REPO_ROOT, "materials", "Левый.htm")
CALIB_DIR = os.path.join(REPO_ROOT, "materials", "calibration")

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/126.0.0.0 Safari/537.36")
FETCH_TIMEOUT_S = 30
MAX_IMAGE_BYTES = 8 * 1024 * 1024

# (output basename, source page, expected (width, height) or None)
TARGETS = (
    ("ri43093.jpg", "right", (513, 485)),
    ("ri46517.jpg", "left", (493, 530)),
    ("ri43093-5.jpg", "either", None),
)


def _read_page(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def extract_host(page_html):
    """Store host from the admin 'view element' button (runtime only).

    The saved pages carry one absolute store URL on the
    id="asd_iblock_show_element" anchor ("Посмотреть"); its host is the
    download host. Returns the host string, or None when not found.
    """
    tag = re.search(r"<a\b[^>]*\basd_iblock_show_element\b[^>]*>",
                    page_html, flags=re.IGNORECASE)
    if not tag:
        return None
    href = re.search(r"""\bhref\s*=\s*["']([^"']+)["']""", tag.group(0),
                     flags=re.IGNORECASE)
    if not href:
        return None
    try:
        return urllib.parse.urlparse(href.group(1)).hostname or None
    except ValueError:
        return None


def extract_detail_path(page_html, basename, expected_size):
    """DETAIL_PICTURE real_url for one basename + expected dimensions.

    Parses the Bitrix uploader JSON embedded in the saved page
    (real_url/tmp_url/width/height per fileId) and returns the relative
    path whose basename AND width/height match. None when not found.
    """
    flat = page_html.replace("\\/", "/")
    for match in re.finditer(
            r'"fileId":"(\d+)"(.*?)"width":"(\d+)","height":"(\d+)"',
            flat, flags=re.DOTALL):
        segment = match.group(0)
        url = re.search(r'"real_url":"([^"]+)"', segment)
        if not url:
            continue
        path = url.group(1)
        if not path.startswith("/"):
            continue
        if os.path.basename(path) != basename:
            continue
        size = (int(match.group(3)), int(match.group(4)))
        if expected_size is not None and size != expected_size:
            continue
        return path
    return None


def extract_drawing_path(pages_html, basename):
    """Medialibrary relative path for the drawing basename."""
    for page_html in pages_html:
        flat = page_html.replace("\\/", "/").replace("&quot;", '"')
        for path in re.findall(r'(/upload/medialibrary/[^\s"\'<>&]*)',
                               flat):
            if os.path.basename(path) == basename:
                return path
    return None


def fetch_image_bytes(url):
    """GET one image; return bytes or raise with a host-free message."""
    request = urllib.request.Request(url, headers={"User-Agent":
                                                   BROWSER_UA})
    try:
        with urllib.request.urlopen(request,
                                    timeout=FETCH_TIMEOUT_S) as resp:
            return resp.read(MAX_IMAGE_BYTES + 1)
    except Exception as exc:
        raise RuntimeError("download failed: %s: %s"
                           % (type(exc).__name__, exc))


def verify_jpeg(data, basename, expected_size):
    """JPEG magic (+ Pillow dimensions when expected); raise if bad."""
    if len(data) > MAX_IMAGE_BYTES:
        raise RuntimeError("body exceeds %d bytes" % MAX_IMAGE_BYTES)
    if len(data) < 3 or data[0:2] != b"\xff\xd8":
        raise RuntimeError("not a JPEG body")
    if expected_size is not None:
        try:
            from PIL import Image
        except ImportError:
            raise RuntimeError("Pillow missing, cannot verify dimensions")
        import io
        with Image.open(io.BytesIO(data)) as handle:
            size = handle.size
        if tuple(size) != tuple(expected_size):
            raise RuntimeError("dimensions %dx%d, expected %dx%d"
                               % (size[0], size[1], expected_size[0],
                                  expected_size[1]))
        return size
    return None


def main():
    try:
        right_html = _read_page(RIGHT_PAGE)
    except OSError as exc:
        print("cannot read right page: %s" % exc)
        return 2
    try:
        left_html = _read_page(LEFT_PAGE)
    except OSError as exc:
        print("cannot read left page: %s" % exc)
        return 2
    host_right = extract_host(right_html)
    host_left = extract_host(left_html)
    # Host unified check WITHOUT ever printing the host itself.
    if not host_right or not host_left or host_right != host_left:
        print("store host extraction failed (missing or pages disagree)")
        return 2
    pages = {"right": right_html, "left": left_html}
    wanted = {}
    for basename, side, size in TARGETS:
        if basename.endswith("-5.jpg"):
            path = extract_drawing_path([right_html, left_html], basename)
        else:
            path = extract_detail_path(pages[side], basename, size)
        if not path:
            print("path extraction failed for %s" % basename)
            return 2
        wanted[basename] = (path, size)
    try:
        os.makedirs(CALIB_DIR, exist_ok=True)
    except OSError as exc:
        print("calibration dir unwritable: %s" % exc)
        return 3
    failures = 0
    for basename, (path, size) in wanted.items():
        url = "https://" + host_right + path  # host stays in memory only
        try:
            data = fetch_image_bytes(url)
            actual = verify_jpeg(data, basename, size)
        except RuntimeError as exc:
            print("FAILED %s: %s" % (basename, exc))
            failures += 1
            continue
        dest = os.path.join(CALIB_DIR, basename)
        try:
            with open(dest, "wb") as f:
                f.write(data)
        except OSError as exc:
            print("FAILED %s: cannot save: %s" % (basename, exc))
            failures += 1
            continue
        detail = (" %dx%d" % actual) if actual else ""
        print("saved %s %d bytes%s" % (basename, len(data), detail))
    if failures:
        print("%d of %d downloads failed" % (failures, len(wanted)))
        return 3
    print("calibration complete: %d files" % len(wanted))
    return 0


if __name__ == "__main__":
    sys.exit(main())
