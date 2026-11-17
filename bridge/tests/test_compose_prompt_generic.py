"""Compose prompt generalization pins (exemplar-driven structure).

The compose block checklist is generic: the attached exemplar defines
the required structure (no hardcoded turning-tools block list), and a
compos card without owner links must fall back to websearch. These
grep-level tests pin that the hardcoded list is gone from BOTH places
that carried it (filldraft.md compose mode + the batch-level
parent_composer_instruction) and that the generic rule + search
fallback are present.

Run in Docker: docker compose run --rm bridge python -m pytest /app/tests
No network. filldraft.md reaches the container via the read-only
./.opencode:/app/.opencode mount in docker-compose.yml; on the host it
is the repo .opencode/ dir.
"""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import host_executor as hx  # noqa: E402

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_FILLDRAFT_CANDIDATES = (
    hx.COMPOSE_PROMPT_PATH,  # repo-aware default (host + container mount)
    "/app/.opencode/agents/filldraft.md",
    os.path.join(_REPO_ROOT, ".opencode", "agents", "filldraft.md"),
)


def read_filldraft():
    for path in _FILLDRAFT_CANDIDATES:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return handle.read()
        except OSError:
            continue
    raise AssertionError("filldraft.md not found in any known location")


def compose_region(text):
    """The compose-mode block: parent-composer method .. MOD_TEXT."""
    start = text.index("- Parent composer mode")
    end = text.index("- Parent composer MOD_TEXT")
    return re.sub(r"\s+", " ", text[start:end])


GENERIC_SENTENCES = [
    # The generic checklist rule (must survive paraphrase-free).
    "EVERY <h2> section the exemplar contains",
    "same section titles (h2 text verbatim as in the exemplar",
    "preceded by an empty centered <p>",
    # Search fallback for cards without owner links.
    "When the card carries NO",
    "official manufacturer pages preferred",
]

# Turning-tools-hardcoded leftovers that must NOT appear in the compose
# region anymore (they live on only in the plain-card template and in
# category data, outside this region).
HARDCODED_MARKERS = [
    "Преимущества</h2>",
    "Сферы применения</h2>",
    "Расшифровка обозначения</h2>",
    "(1) 2-4 intro",
]


def test_filldraft_compose_checklist_is_generic():
    region = compose_region(read_filldraft())
    for sentence in GENERIC_SENTENCES:
        assert sentence in region, sentence
    for marker in HARDCODED_MARKERS:
        assert marker not in region, marker


def test_filldraft_compose_no_numbered_block_list():
    """The old (1)..(6) turning-tools block enumeration is gone."""
    region = compose_region(read_filldraft())
    for marker in ("(2) <h2", "(3) <h2", "(4) <h2", "(6) the horizontal"):
        assert marker not in region, marker


def test_batch_instruction_checklist_is_generic():
    block = hx.parent_composer_instruction()
    for sentence in ("EVERY <h2> section the exemplar contains",
                     "h2 text verbatim",
                     "drawing placeholder",
                     "When a card carries NO owner links",
                     "official manufacturer pages preferred"):
        assert sentence in block, sentence
    for marker in ("Преимущества", "Сферы применения", "Расшифровка"):
        assert marker not in block, marker
