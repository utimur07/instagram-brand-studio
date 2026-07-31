#!/usr/bin/env python3
"""Validate the Instagram Brand Studio JSONL manifest contract."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

REQUIRED = {
    "content_id",
    "source",
    "source_locator",
    "media_type",
    "published_at",
    "duration_seconds",
    "caption_available",
    "transcript_status",
    "visual_review_status",
    "analysis_status",
    "analysis_limitations",
    "evidence_card",
    "sha256",
    "last_checked_at",
}
ENUMS = {
    "source": {"export", "manual", "browser"},
    "media_type": {
        "reel",
        "video",
        "photo",
        "carousel",
        "story",
        "highlight",
        "caption",
        "unknown",
    },
    "transcript_status": {"complete", "partial", "missing", "not-applicable"},
    "visual_review_status": {"complete", "sampled", "missing", "not-applicable"},
    "analysis_status": {"analyzed", "partial", "blocked", "needs-user"},
}
LOCAL_ID = re.compile(r"^ig-local-[0-9a-f]{12}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate a media-manifest.jsonl file.")
    parser.add_argument("manifest", type=Path, help="Manifest JSONL path.")
    return parser.parse_args()


def validate_record(record: dict[str, Any], line_number: int) -> list[str]:
    errors: list[str] = []
    prefix = f"line {line_number}"
    missing = sorted(REQUIRED - record.keys())
    if missing:
        errors.append(f"{prefix}: missing fields: {', '.join(missing)}")
    for field, allowed in ENUMS.items():
        if field in record and record[field] not in allowed:
            errors.append(f"{prefix}: invalid {field}: {record[field]!r}")
    if record.get("source") in {"export", "manual"}:
        content_id = record.get("content_id", "")
        digest = record.get("sha256", "")
        if not LOCAL_ID.fullmatch(content_id):
            errors.append(f"{prefix}: invalid local content_id")
        if not SHA256.fullmatch(digest):
            errors.append(f"{prefix}: invalid sha256")
        elif content_id != f"ig-local-{digest[:12]}":
            errors.append(f"{prefix}: content_id does not match sha256")
    locator = record.get("source_locator")
    if isinstance(locator, str):
        posix = PurePosixPath(locator.replace("\\", "/"))
        if posix.is_absolute() or re.match(r"^[A-Za-z]:", locator):
            errors.append(f"{prefix}: source_locator must be relative")
    else:
        errors.append(f"{prefix}: source_locator must be a string")
    limitations = record.get("analysis_limitations")
    if not isinstance(limitations, list):
        errors.append(f"{prefix}: analysis_limitations must be a list")
    elif record.get("analysis_status") in {"partial", "blocked"} and not limitations:
        errors.append(f"{prefix}: partial/blocked requires limitations")
    duplicates = record.get("duplicate_locators", [])
    if not isinstance(duplicates, list) or any(not isinstance(item, str) for item in duplicates):
        errors.append(f"{prefix}: duplicate_locators must be a string list")
    return errors


def validate_manifest(path: Path) -> list[str]:
    errors: list[str] = []
    seen_ids: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return [f"cannot read manifest: {exc}"]
    for index, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {index}: invalid JSON: {exc}")
            continue
        if not isinstance(record, dict):
            errors.append(f"line {index}: record must be an object")
            continue
        errors.extend(validate_record(record, index))
        content_id = record.get("content_id")
        if content_id in seen_ids:
            errors.append(f"line {index}: duplicate content_id {content_id}")
        if isinstance(content_id, str):
            seen_ids.add(content_id)
    return errors


def main() -> int:
    args = parse_args()
    errors = validate_manifest(args.manifest)
    if errors:
        for error in errors:
            print(error)
        return 1
    print(f"Manifest valid: {args.manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
