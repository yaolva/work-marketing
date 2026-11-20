"""Compose prompt pins: the FIXED owner-spec block structure.

Owner decision 2026-11-17: the compose block checklist is a fixed
six-block owner spec in BOTH places that carry it (filldraft.md
compose mode + the batch-level parent_composer_instruction) — the
attached exemplar is the STYLE and WORDING reference only, not the
block source. These grep-level tests pin the fixed sentences and
the absence of the exemplar-as-source rule.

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


FIXED_SENTENCES = [
    # The fixed six-block checklist (wording pinned loosely).
    "fixed 6-block owner structure",
    "starting with the product NAME",
    "marked note",
    "with a bulleted",
    "ONE of",
    # The h2 title-choice rule for block 5.
    "pick the title by table",
    # The parent table rule and the plain honest flag.
    "REQUIRED from the family/series data",
    "нет данных для таблицы",
    # Exemplar demoted to style/wording reference.
    "STYLE and WORDING reference only",
    # Search fallback for cards without owner links.
    "When the card carries NO",
    "official manufacturer pages preferred",
]

# The exemplar-as-block-source rule that must NOT appear anymore.
EXEMPLAR_SOURCE_MARKERS = [
    "EVERY <h2> section the exemplar contains",
    "h2 text verbatim as in the exemplar",
    "the attached EXEMPLAR defines the",
    "exemplar blocks MINUS the series",
    "exemplar structure MINUS the series",
]


def test_filldraft_compose_checklist_is_fixed_spec():
    region = compose_region(read_filldraft())
    for sentence in FIXED_SENTENCES:
        assert sentence in region, sentence
    for marker in EXEMPLAR_SOURCE_MARKERS:
        assert marker not in region, marker


# Data-driven series table (owner decision 2026-11-19): no product
# type may hardcode its columns into the compose prompt.
DATA_DRIVEN_SENTENCES = [
    "never a fixed column set",
    "FORMATTING hint only",
    "never invent rows",
    "principal dimension value(s) verbatim",
    "plain bordered table",
    "do not center cells",
]

NINE_COLUMN_MARKERS = [
    "ALL 9 table",
    "Ød, мм",
    "Применяемая пластина",
    "first table row: designation last token",
]


def test_filldraft_compose_table_is_data_driven():
    text = read_filldraft()
    region = compose_region(text)
    for sentence in DATA_DRIVEN_SENTENCES:
        if sentence == "principal dimension value(s) verbatim":
            # Lives in the MOD_TEXT block (past the compose_region end).
            assert sentence in text, sentence
            continue
        assert sentence in region, sentence
    for marker in NINE_COLUMN_MARKERS:
        assert marker not in text, marker


def test_batch_instruction_checklist_is_fixed_spec():
    block = hx.parent_composer_instruction()
    for sentence in ("STYLE and WORDING reference only",
                     "six blocks",
                     "marked note",
                     "with a bulleted",
                     "ONE of",
                     "Размеры",
                     "Технические характеристики",
                     "pick by table",
                     "REQUIRED from the family data",
                     "When a card carries NO owner links",
                     "official manufacturer pages preferred"):
        assert sentence in block, sentence
    for marker in ("EVERY <h2> section the exemplar contains",
                   "h2 text verbatim",
                   "same exemplar blocks",
                   "specifics: the sizes"):
        assert marker not in block, marker


def test_batch_instruction_table_is_data_driven():
    block = hx.parent_composer_instruction()
    for sentence in ("never a fixed column set",
                     "FORMATTING hint only",
                     "never invent rows",
                     "principal dimension value(s) verbatim",
                     "plain bordered table",
                     "do not center cells"):
        assert sentence in block, sentence
    for marker in ("ALL 9 table",
                   "Ød, мм",
                   "Применяемая пластина",
                   "first table row's WxL"):
        assert marker not in block, marker
