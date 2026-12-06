#!/usr/bin/env python3
"""Compare two generated holiday data sets, write a change list and decide if a human must review.

    compare.py --old data --new out [--changes changes.json] [--report report.md]
               [--github-output FILE] [--review-at 3] [--max-changed-ratio 0.3]

Only calendars and years present in BOTH data sets are compared, because the data window moves
forward every year (a whole new year appearing at the end is not a change). A holiday is identified
by its date and English name. A holiday that disappears from one date and appears on another in the
same year under the same name is reported as "moved".

A data set needs manual review (workflow environment `holiday-review`) when, in any one calendar,
- --review-at (default 3) or more new public days off appear (excluding moved ones), or
- more than --max-changed-ratio of its records change, or
- a calendar or a covered year disappears.

Exit code is always 0 on success; the decision is written to GITHUB_OUTPUT (`changed`, `needs_review`).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path


def load(directory: Path) -> dict[tuple[str, str], dict]:
    """Calendars keyed by (country, region) with their years and holiday rows."""
    index = json.loads((directory / "index.json").read_text(encoding="utf-8"))
    calendars = {}
    for entry in index["calendars"]:
        region = entry.get("r", "")
        name = f"{entry['c']}-{region}.json" if region else f"{entry['c']}.json"
        body = json.loads((directory / name).read_text(encoding="utf-8"))
        calendars[(entry["c"], region)] = {"years": set(entry["y"]), "h": body["h"], "w": body.get("w", [])}
    return calendars


def identity(row: list) -> tuple[str, str]:
    """(date, English name); the English name is stored empty when it equals the local one."""
    return row[0], row[2] or row[1]


def compare_calendar(old: dict, new: dict) -> dict:
    years = old["years"] & new["years"]
    old_rows = {identity(r): r for r in old["h"] if int(r[0][:4]) in years}
    new_rows = {identity(r): r for r in new["h"] if int(r[0][:4]) in years}
    removed = {k: old_rows[k] for k in old_rows.keys() - new_rows.keys()}
    added = {k: new_rows[k] for k in new_rows.keys() - old_rows.keys()}

    moved = []
    for (old_date, name), old_row in sorted(removed.items()):
        for (new_date, new_name), new_row in sorted(added.items()):
            if new_name == name and new_date[:4] == old_date[:4]:
                moved.append({"from": old_date, "to": new_date, "row": new_row})
                del added[(new_date, new_name)]
                del removed[(old_date, name)]
                break

    workdays_changed = sorted(set(old["w"]) ^ set(new["w"]))
    return {
        "added": [r for _, r in sorted(added.items())],
        "removed": [r for _, r in sorted(removed.items())],
        "moved": moved,
        "workdays_changed": workdays_changed,
        "old_count": len(old_rows),
        # The window slides forward once a year, so losing the single oldest year is normal.
        "years_lost": sorted(old["years"] - new["years"] - set(sorted(old["years"])[:1])),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--old", type=Path, required=True)
    parser.add_argument("--new", type=Path, required=True)
    parser.add_argument("--changes", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--review-at", type=int, default=3, help="review when this many new public days off appear")
    parser.add_argument("--max-changed-ratio", type=float, default=0.3)
    args = parser.parse_args()

    new = load(args.new)
    if not (args.old / "index.json").is_file():
        # First generation: nothing to compare with, nothing to review.
        changes, reasons, changed = [], [], True
        print("No previous data set; treating this as the initial generation.")
    else:
        old = load(args.old)
        changes, reasons = [], []
        missing = sorted(set(old) - set(new))
        for key in missing:
            reasons.append(f"calendar {'-'.join(filter(None, key))} disappeared")
        for key in sorted(old.keys() & new.keys()):
            diff = compare_calendar(old[key], new[key])
            label = "-".join(filter(None, key))
            if diff["years_lost"]:
                reasons.append(f"{label}: no data any more for {diff['years_lost']}")
            added_public = [r for r in diff["added"] if r[3] == "p"]
            touched = len(diff["added"]) + len(diff["removed"]) + len(diff["moved"])
            if len(added_public) >= args.review_at:
                reasons.append(f"{label}: {len(added_public)} new public days off (review from {args.review_at})")
            if diff["old_count"] and touched / diff["old_count"] > args.max_changed_ratio:
                reasons.append(f"{label}: {touched} of {diff['old_count']} records changed")
            for kind in ("added", "removed"):
                for row in diff[kind]:
                    changes.append({"calendar": label, "kind": kind, "date": row[0], "name": row[1],
                                    "nameEn": row[2] or row[1], "type": row[3], "estimated": bool(row[4])})
            for move in diff["moved"]:
                row = move["row"]
                changes.append({"calendar": label, "kind": "moved", "date": move["to"], "from": move["from"],
                                "name": row[1], "nameEn": row[2] or row[1], "type": row[3], "estimated": bool(row[4])})
            for day in diff["workdays_changed"]:
                changes.append({"calendar": label, "kind": "workday", "date": day})
        # Any difference at all (including a window that moved forward by a year) means the
        # published data must be replaced, even when the list of changed holidays is empty.
        changed = old != new

    changes.sort(key=lambda c: (c["calendar"], c["date"], c["kind"]))
    needs_review = bool(reasons)

    if args.changes:
        args.changes.write_text(
            json.dumps({"changes": changes}, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    lines = [f"# Holiday data changes: {len(changes)} record(s)", ""]
    if reasons:
        lines += ["## Needs manual review", *[f"- {r}" for r in reasons], ""]
    by_calendar: dict[str, list[dict]] = defaultdict(list)
    for change in changes:
        by_calendar[change["calendar"]].append(change)
    for calendar, items in sorted(by_calendar.items()):
        lines.append(f"## {calendar}")
        for c in items:
            extra = f" (from {c['from']})" if c["kind"] == "moved" else ""
            lines.append(f"- {c['kind']}: {c['date']} {c.get('nameEn', '')}{extra}".rstrip())
        lines.append("")
    report = "\n".join(lines) + "\n"
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    print(report)

    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as out:
            out.write(f"changed={'true' if changed else 'false'}\n")
            out.write(f"needs_review={'true' if needs_review else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
