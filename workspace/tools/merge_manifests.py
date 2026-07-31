#!/usr/bin/env python3
"""Merge JSONL manifests by content_id without discarding richer records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def richness(record: dict) -> tuple[int, int]:
    populated = sum(value not in (None, "", [], {}) for value in record.values())
    evidence = int(bool(record.get("evidence_card")))
    return evidence, populated


def main() -> int:
    args = parse_args()
    merged: dict[str, dict] = {}
    for path in args.input:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            cid = record["content_id"]
            previous = merged.get(cid)
            if previous is None or richness(record) >= richness(previous):
                merged[cid] = record
    args.output.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
            for record in sorted(merged.values(), key=lambda row: row["content_id"])
        ),
        encoding="utf-8",
    )
    print(json.dumps({
        "records": len(merged),
        "sources": {
            source: sum(record.get("source") == source for record in merged.values())
            for source in sorted({record.get("source") for record in merged.values()})
        },
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
