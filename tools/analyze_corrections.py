#!/usr/bin/env python3
"""Self-learning analyzer: aggregate apply feedback from corrections logs.

Reads knowledge/corrections/*.jsonl (one line per field event written by
bridge/server.py on every userscript apply_result: {timestamp, card_id,
field_id, event: approved|rejected|corrected, proposed, final}) and
prints a text report: per (category, field_id) totals plus flags for
fields worth an owner look (never approved, or repeatedly corrected
with owner final values).

REPORT ONLY: this tool never mutates category profiles. Structural
profile changes need the owner's approval (AGENTS.md); she decides
from the report what (if anything) to change.

Usage:
  python3 tools/analyze_corrections.py [--dir knowledge/corrections]
                                       [--out knowledge/corrections/report-<date>.txt]
Stdlib only.
"""
import argparse
import glob
import json
import os
from datetime import date

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DIR = os.path.join(REPO, "knowledge", "corrections")

# A field with no approval at all and at least this many events is
# worth an owner look (systematically rejected or never proposed well).
ZERO_APPROVAL_MIN_EVENTS = 3


def aggregate(corrections_dir=None):
    """Fold every *.jsonl into {(category, field_id): counters}.

    Returns {"categories": {slug: {"events": n, "cards": sorted,
    "fields": {field_id: {"total": n, "approved": n, "rejected": n,
    "corrected": n, "finals": [owner final values...]}}}},
    "files": n, "lines": n}. Bad lines are skipped, never fatal.
    """
    target = corrections_dir or DEFAULT_DIR
    stats = {"categories": {}, "files": 0, "lines": 0}
    try:
        paths = sorted(glob.glob(os.path.join(target, "*.jsonl")))
    except OSError:
        return stats
    for path in paths:
        slug = os.path.splitext(os.path.basename(path))[0]
        bucket = stats["categories"].setdefault(
            slug, {"events": 0, "cards": set(), "fields": {}})
        stats["files"] += 1
        try:
            with open(path, "r", encoding="utf-8") as f:
                rows = f.readlines()
        except OSError:
            continue
        for row in rows:
            row = row.strip()
            if not row:
                continue
            try:
                entry = json.loads(row)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            field_id = entry.get("field_id")
            event = entry.get("event")
            if not field_id or event not in ("approved", "rejected",
                                             "corrected"):
                continue
            field_id = str(field_id)
            stats["lines"] += 1
            bucket["events"] += 1
            if entry.get("card_id"):
                bucket["cards"].add(str(entry["card_id"]))
            cell = bucket["fields"].setdefault(
                field_id, {"total": 0, "approved": 0, "rejected": 0,
                           "corrected": 0, "finals": []})
            cell["total"] += 1
            cell[event] += 1
            if event == "corrected":
                final = entry.get("final")
                if final not in (None, "") and final not in cell["finals"]:
                    if len(cell["finals"]) < 5:
                        cell["finals"].append(final)
    for bucket in stats["categories"].values():
        bucket["cards"] = sorted(bucket["cards"])
    return stats


def flagged(fields):
    """Split a category's field cells into review flags.

    Returns {"zero_approval": [field_id, ...] (0 approved and >=
    ZERO_APPROVAL_MIN_EVENTS events), "with_corrections": [(field_id,
    cell), ...] (corrected events carrying owner final values)}.
    """
    zero, corrected = [], []
    for field_id in sorted(fields):
        cell = fields[field_id]
        if cell["approved"] == 0 and cell["total"] >= ZERO_APPROVAL_MIN_EVENTS:
            zero.append(field_id)
        if cell["corrected"] > 0 and cell["finals"]:
            corrected.append((field_id, cell))
    return {"zero_approval": zero, "with_corrections": corrected}


def render_report(stats):
    """Bilingual-lite text report; the owner-visible summary is Russian."""
    lines = []
    lines.append("Самообучение: отчёт по подтверждениям (corrections)")
    lines.append("Файлов: %d, событий: %d"
                 % (stats["files"], stats["lines"]))
    lines.append("")
    if not stats["categories"]:
        lines.append("Нет данных: corrections/*.jsonl пустые или отсутствуют. "
                     "Применяйте fill_plan в карточках — скрипт записывает "
                     "результат каждого применения автоматически.")
        return "\n".join(lines) + "\n"
    for slug in sorted(stats["categories"]):
        bucket = stats["categories"][slug]
        cells = bucket["fields"]
        approved = sum(c["approved"] for c in cells.values())
        rejected = sum(c["rejected"] for c in cells.values())
        corrected = sum(c["corrected"] for c in cells.values())
        flags = flagged(cells)
        lines.append("== Категория %s: событий %d (карт %d): "
                     "принято %d, отклонено %d, исправлено %d"
                     % (slug, bucket["events"], len(bucket["cards"]),
                        approved, rejected, corrected))
        for field_id in sorted(cells):
            cell = cells[field_id]
            lines.append("  %s: всего %d (принято %d, отклонено %d, "
                         "исправлено %d)"
                         % (field_id, cell["total"], cell["approved"],
                            cell["rejected"], cell["corrected"]))
        if flags["zero_approval"]:
            lines.append("  ВНИМАНИЕ — ни разу не приняты (>= %d событий): %s"
                         % (ZERO_APPROVAL_MIN_EVENTS,
                            ", ".join(flags["zero_approval"])))
            lines.append("  (проверьте: поле лишнее для категории, предложение "
                         "агента слабое, или владелица заполняет сама)")
        for field_id, cell in flags["with_corrections"]:
            finals = "; ".join(str(v)[:80] for v in cell["finals"])
            lines.append("  Исправления владельца %s (%d): %s"
                         % (field_id, cell["corrected"], finals))
        if not flags["zero_approval"] and not flags["with_corrections"]:
            lines.append("  Флагов нет: все поля хотя бы раз приняты, "
                         "исправлений с финальными значениями нет.")
        lines.append("")
    lines.append("Профили НЕ менялись автоматически: структурные правки "
                 "категорий — только с вашего согласия.")
    return "\n".join(lines) + "\n"


def default_report_path(corrections_dir=None):
    target = corrections_dir or DEFAULT_DIR
    return os.path.join(target,
                        "report-%s.txt" % date.today().isoformat())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", default=DEFAULT_DIR,
                        help="corrections dir with *.jsonl files")
    parser.add_argument("--out", default=None,
                        help="report file path "
                             "(default: <dir>/report-<YYYY-MM-DD>.txt)")
    args = parser.parse_args(argv)
    stats = aggregate(args.dir)
    report = render_report(stats)
    out_path = args.out or default_report_path(args.dir)
    try:
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(report)
    except OSError as exc:
        print("cannot write report %s: %s" % (out_path, exc))
        print(report)
        return 1
    print(report)
    print("report written to %s" % out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
