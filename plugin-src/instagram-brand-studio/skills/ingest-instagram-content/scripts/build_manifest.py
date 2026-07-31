#!/usr/bin/env python3
"""Build an idempotent privacy-safe JSONL manifest for local Instagram media."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
TEXT_EXTENSIONS = {".json", ".html", ".htm", ".txt", ".csv"}
CAPTION_KEYS = {"caption", "title", "text", "description"}
DATE_KEYS = {
    "creation_timestamp",
    "timestamp",
    "taken_at",
    "taken_at_timestamp",
    "published_at",
    "date",
}
MEDIA_URI_KEYS = {"uri", "media_uri", "path"}
STATUSES = {"analyzed", "partial", "blocked", "needs-user"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Index local Instagram exports/media into a stable JSONL manifest."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        required=True,
        help="Project root used to store privacy-safe relative locators.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        action="append",
        required=True,
        help="Input directory or file. Repeat for multiple inputs.",
    )
    parser.add_argument("--output", type=Path, required=True, help="Manifest JSONL path.")
    parser.add_argument(
        "--source",
        choices=("export", "manual"),
        help="Override inferred source for all input files.",
    )
    return parser.parse_args()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def iter_files(inputs: Iterable[Path]) -> list[Path]:
    found: list[Path] = []
    for item in inputs:
        if item.is_file() and not item.is_symlink():
            found.append(item)
        elif item.is_dir():
            found.extend(
                path
                for path in item.rglob("*")
                if path.is_file()
                and not path.is_symlink()
                and not any(part.startswith(".") for part in path.parts)
            )
    return sorted({path.resolve() for path in found}, key=lambda p: str(p).lower())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_locator(path: Path, project_root: Path) -> str:
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        digest = hashlib.sha256(str(path.parent).encode("utf-8")).hexdigest()[:8]
        return f"external/{digest}/{path.name}"


def infer_source(path: Path, override: str | None) -> str:
    if override:
        return override
    lowered = {part.lower() for part in path.parts}
    if "manual-media" in lowered:
        return "manual"
    return "export"


def find_caption(value: Any) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            if key.lower() in CAPTION_KEYS and isinstance(child, str) and child.strip():
                return True
            if find_caption(child):
                return True
    elif isinstance(value, list):
        return any(find_caption(child) for child in value)
    return False


def find_values(value: Any, keys: set[str]) -> list[Any]:
    found: list[Any] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key.lower() in keys:
                found.append(child)
            found.extend(find_values(child, keys))
    elif isinstance(value, list):
        for child in value:
            found.extend(find_values(child, keys))
    return found


def read_json(path: Path) -> Any | None:
    if path.suffix.lower() != ".json":
        return None
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def caption_available(path: Path) -> bool:
    try:
        if path.suffix.lower() == ".json":
            data = read_json(path)
            return find_caption(data) if data is not None else False
        if path.suffix.lower() in {".html", ".htm", ".txt", ".csv"}:
            return bool(path.read_text(encoding="utf-8-sig", errors="replace").strip())
    except (OSError, ValueError, json.JSONDecodeError):
        return False
    return False


def normalize_published_at(raw: Any) -> str | None:
    if isinstance(raw, (int, float)):
        try:
            return datetime.fromtimestamp(raw, timezone.utc).replace(microsecond=0).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(raw, str) and raw.strip():
        value = raw.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()
        except ValueError:
            return None
    return None


def json_metadata(path: Path, search_roots: Iterable[Path]) -> tuple[str | None, list[str]]:
    data = read_json(path)
    if data is None:
        return None, []
    published_at = next(
        (
            normalized
            for raw in find_values(data, DATE_KEYS)
            if (normalized := normalize_published_at(raw)) is not None
        ),
        None,
    )
    missing_media: list[str] = []
    roots = [root.resolve() for root in search_roots if root.exists()]
    for raw in find_values(data, MEDIA_URI_KEYS):
        if not isinstance(raw, str) or Path(raw).suffix.lower() not in (
            IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
        ):
            continue
        relative = Path(raw.replace("\\", "/"))
        candidates = [path.parent / relative]
        candidates.extend(root / relative for root in roots if root.is_dir())
        if not any(candidate.exists() for candidate in candidates):
            missing_media.append(relative.as_posix())
    return published_at, sorted(set(missing_media))


def media_type(path: Path) -> str:
    extension = path.suffix.lower()
    if extension in VIDEO_EXTENSIONS:
        return "video"
    if extension in IMAGE_EXTENSIONS:
        return "photo"
    if extension in TEXT_EXTENSIONS:
        return "caption"
    return "unknown"


def probe_duration(path: Path) -> tuple[float | None, str | None]:
    executable = shutil.which("ffprobe")
    if not executable:
        return None, "ffprobe недоступен; длительность не извлечена."
    try:
        result = subprocess.run(
            [
                executable,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        raw = json.loads(result.stdout).get("format", {}).get("duration")
        return (round(float(raw), 3), None) if raw is not None else (None, None)
    except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError):
        return None, "ffprobe не смог прочитать видео; исходник не изменён."


def has_video_signature(path: Path) -> bool:
    try:
        header = path.read_bytes()[:16]
    except OSError:
        return False
    extension = path.suffix.lower()
    if extension in {".mp4", ".mov", ".m4v"}:
        return b"ftyp" in header
    if extension in {".webm", ".mkv"}:
        return header.startswith(bytes.fromhex("1a45dfa3"))
    if extension == ".avi":
        return header.startswith(b"RIFF") and header[8:12] == b"AVI "
    return bool(header)


def base_record(
    path: Path,
    digest: str,
    project_root: Path,
    source_override: str | None,
    search_roots: Iterable[Path],
) -> dict[str, Any]:
    kind = media_type(path)
    limitations: list[str] = []
    duration: float | None = None
    has_caption = caption_available(path)
    published_at, missing_media = json_metadata(path, search_roots)

    if kind == "video" and not has_video_signature(path):
        transcript_status = "missing"
        visual_status = "missing"
        analysis_status = "needs-user"
        limitations.append(
            "Расширение указывает на видео, но сигнатура контейнера не распознана."
        )
    elif kind == "video":
        duration, probe_error = probe_duration(path)
        if probe_error:
            limitations.append(probe_error)
        limitations.extend(
            [
                "Полная транскрипция отсутствует.",
                "Визуальный разбор видео ещё не выполнен.",
            ]
        )
        transcript_status = "missing"
        visual_status = "missing"
        analysis_status = "partial"
    elif kind == "photo":
        transcript_status = "not-applicable"
        visual_status = "missing"
        analysis_status = "partial"
        limitations.append("Визуальный разбор изображения ещё не выполнен.")
    elif kind == "caption":
        transcript_status = "not-applicable"
        visual_status = "not-applicable"
        analysis_status = "analyzed" if has_caption and not missing_media else "needs-user"
        if not has_caption:
            limitations.append("Текстовый источник не содержит распознанного caption.")
        if missing_media:
            analysis_status = "partial"
            limitations.append(
                "Связанные media-файлы не найдены: " + ", ".join(missing_media)
            )
    else:
        transcript_status = "not-applicable"
        visual_status = "missing"
        analysis_status = "needs-user"
        limitations.append("Неизвестный формат требует решения пользователя.")

    return {
        "content_id": f"ig-local-{digest[:12]}",
        "source": infer_source(path, source_override),
        "source_locator": safe_locator(path, project_root),
        "media_type": kind,
        "published_at": published_at,
        "duration_seconds": duration,
        "caption_available": has_caption,
        "transcript_status": transcript_status,
        "visual_review_status": visual_status,
        "analysis_status": analysis_status,
        "analysis_limitations": limitations,
        "evidence_card": None,
        "sha256": digest,
        "duplicate_locators": [],
        "last_checked_at": utc_now(),
    }


def load_existing(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    records: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                records[record["content_id"]] = record
    return records


def comparable(record: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key != "last_checked_at"}


def merge_preserved(
    generated: dict[str, Any], previous: dict[str, Any] | None
) -> dict[str, Any]:
    if not previous:
        return generated
    if previous.get("evidence_card"):
        generated["evidence_card"] = previous["evidence_card"]
    if generated["analysis_status"] not in {"needs-user", "blocked"}:
        if previous.get("transcript_status") in {"complete", "partial"}:
            generated["transcript_status"] = previous["transcript_status"]
        if previous.get("visual_review_status") in {"complete", "sampled"}:
            generated["visual_review_status"] = previous["visual_review_status"]
    safe_to_preserve_analysis = (
        generated["analysis_status"] not in {"needs-user", "blocked"}
        and previous.get("evidence_card")
        and previous.get("analysis_status") == "analyzed"
        and (
            generated["media_type"] == "caption"
            or (
                previous.get("visual_review_status") == "complete"
                and previous.get("transcript_status") in {"complete", "not-applicable"}
            )
        )
    )
    if safe_to_preserve_analysis:
        generated["analysis_status"] = "analyzed"
        generated["analysis_limitations"] = previous.get("analysis_limitations", [])
    if generated["duration_seconds"] is None and previous.get("duration_seconds") is not None:
        generated["duration_seconds"] = previous["duration_seconds"]
    return generated


def build_manifest(args: argparse.Namespace) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    project_root = args.project_root.resolve()
    files = iter_files(args.input)
    previous = load_existing(args.output)
    unique: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, str]] = []

    for path in files:
        locator = safe_locator(path, project_root)
        try:
            digest = sha256_file(path)
            content_id = f"ig-local-{digest[:12]}"
            if content_id in unique:
                unique[content_id]["duplicate_locators"].append(locator)
                continue
            record = base_record(path, digest, project_root, args.source, args.input)
            record = merge_preserved(record, previous.get(content_id))
            unique[content_id] = record
        except OSError as exc:
            errors.append({"source_locator": locator, "error": str(exc)})

    records = sorted(unique.values(), key=lambda item: item["content_id"])
    for record in records:
        record["duplicate_locators"] = sorted(set(record["duplicate_locators"]))
        prior = previous.get(record["content_id"])
        if prior and comparable(record) == comparable(prior):
            record["last_checked_at"] = prior.get(
                "last_checked_at", record["last_checked_at"]
            )

    status_counts = {status: 0 for status in sorted(STATUSES)}
    for record in records:
        status_counts[record["analysis_status"]] += 1
    summary = {
        "discovered_locators": len(files),
        "unique_materials": len(records),
        "duplicates": sum(len(item["duplicate_locators"]) for item in records),
        "statuses": status_counts,
        "errors": errors,
    }
    return records, summary


def write_manifest(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records
    )
    path.write_text(content, encoding="utf-8")


def main() -> int:
    args = parse_args()
    records, summary = build_manifest(args)
    write_manifest(args.output, records)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not summary["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
