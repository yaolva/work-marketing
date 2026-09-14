# work-marketing — Bitrix AI card fill

AI-assisted product-card filling for a content manager (Bitrix admin).

## What this repo holds
- `userscript/` — Tampermonkey script (Chrome) that snapshots the Bitrix card edit form, shows a diff-preview with checkboxes, fills fields. NEVER presses Save. Committed `@match` is path-based, domain-agnostic; the real admin domain lives ONLY in a gitignored local config.
- `bridge/` — Python websocket bridge in Docker (compose file in root): relay + queue + validation. Pain: bridge→opencode hop is DECIDED BY PROBE at Stage 4 start (see MAP.md Decision #7 continuation).
- `knowledge/` — category profiles, well-filled card examples, corrections log (the self-learning loop). Committed, lives inside the project.
- `materials/` — raw owner-provided pages (gitignored; contains the admin domain — never commit, never paste into prompts).
- Support files `AGENTS.md`, `MAP.md`, `LOG.md`, `LOG-ARCHIVE.md` are gitignored on purpose: they are the project's working memory, NOT distribution artifacts. Read them from disk, never expect them here.

## Where the truth lives
- MAP.md = full approved plan (Stages 0→1→2→3→4→5→5b→6), key decisions #1–#7.
- LOG.md = session log; read "Current" first every session.
- AGENTS.md = hard rules (permissions, secrets, pitfalls, checks).
- This file = orientation for a fresh repo clone — intentionally minimal.

## Immutable safety rules
1. The script never presses Save in Bitrix; the owner saves manually.
2. Every value application goes through a diff-preview with per-field checkboxes; low-confidence items unchecked by default.
3. No value without a source_url; failures go to needs_manual_review, never invented.
4. locked_fields (NAME, ARTICLE, BARCODE, CODE, STOCK) are never touched.
5. Never bypass antibot/captcha; never copy manufacturer text verbatim.

## Current status
- Bootstrap done: plan approved by owner (2026-09-14), no stage started yet. Fresh sessions: read LOG.md "Current", then MAP.md §0.
- Most recent tag-style marker: commit message is the version line ("V 0.1").
