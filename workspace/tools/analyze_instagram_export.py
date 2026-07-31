#!/usr/bin/env python3
"""Create privacy-safe analytical derivatives from a local Instagram export.

The script never edits the export. It repairs Meta's mojibake in memory, links
captions/SRT files to media, enriches the project manifest, and creates one
evidence card per manifest record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


MEDIA_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic",
                    ".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
TEXT_EXTENSIONS = {".srt", ".json", ".html", ".htm", ".txt", ".csv"}
SENSITIVE_LABEL_FRAGMENTS = {
    "электронн", "телефон", "адрес", "парол", "вход", "device", "устройств",
    "местополож", "ip ", "контакт", "дата рождения", "пол",
}
STOPWORDS = {
    "это", "как", "что", "вот", "для", "или", "так", "уже", "еще", "ещё",
    "был", "была", "были", "будет", "есть", "нет", "меня", "мне", "мой",
    "моя", "мои", "мы", "вы", "они", "она", "оно", "его", "ее", "её",
    "на", "по", "из", "за", "до", "от", "под", "над", "при", "без", "про",
    "же", "бы", "ли", "не", "ни", "но", "а", "и", "с", "в", "к", "у", "о",
    "то", "там", "тут", "этот", "эта", "эти", "когда", "если", "потому",
    "просто", "очень", "можно", "нужно", "только", "тоже", "сейчас",
    "который", "которая", "которые", "чтобы", "себя", "свой", "свои",
}

TOPIC_RULES = {
    "IT, карьера и работа": (
        "it ", "айти", "разработ", "програм", "код", "карьер", "работ",
        "собесед", "зарплат", "компан", "тимлид", "джун", "офис",
        "backend", "frontend", "java", "python", "бизнес",
    ),
    "Личный бренд и контент": (
        "личн бренд", "контент", "блог", "рилс", "reels", "instagram",
        "инстаграм", "подписчик", "охват", "сторис", "публикац",
    ),
    "Спорт, тело и дисциплина": (
        "трен", "спорт", "зал", "фитнес", "мышц", "бег", "вес", "тело",
        "питани", "упражнен", "дисциплин",
    ),
    "Отношения, семья и окружение": (
        "отношен", "семь", "жен", "муж", "сын", "доч", "родител", "мама",
        "папа", "друг", "друж", "люд", "окружен",
    ),
    "Саморазвитие и внутренняя опора": (
        "страх", "уверен", "самооцен", "мотивац", "цель", "мечт",
        "привыч", "выбор", "ответствен", "ошиб", "опыт", "счаст",
    ),
    "Стиль жизни, события и путешествия": (
        "путеше", "поезд", "отпуск", "море", "город", "ресторан", "кофе",
        "мероприят", "эфир", "встреч", "конференц", "одежд", "стиль",
    ),
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-root", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    return parser.parse_args()


def repair_text(value: str) -> str:
    """Undo one or two UTF-8-as-Latin-1 decoding passes when applicable."""
    result = value
    for _ in range(2):
        if not any(marker in result for marker in ("Ð", "Ñ", "Р", "С", "â", "ð", "\x9f")):
            break
        try:
            candidate = result.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
        if candidate == result:
            break
        result = candidate
    return result


def repair(value: Any) -> Any:
    if isinstance(value, str):
        return repair_text(value)
    if isinstance(value, list):
        return [repair(item) for item in value]
    if isinstance(value, dict):
        return {repair_text(str(key)): repair(child) for key, child in value.items()}
    return value


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return repair(json.load(handle))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iso_timestamp(raw: Any) -> str | None:
    try:
        return datetime.fromtimestamp(float(raw), timezone.utc).replace(
            microsecond=0
        ).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def normalize_srt(path: Path) -> str:
    text = repair_text(path.read_text(encoding="utf-8-sig", errors="replace"))
    lines: list[str] = []
    previous = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.isdigit() or "-->" in line:
            continue
        line = re.sub(r"<[^>]+>", "", line)
        if line != previous:
            lines.append(line)
            previous = line
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def media_kind(uri: str, context: str) -> str:
    lower = context.lower()
    if "reel" in lower:
        return "reel"
    if "stor" in lower:
        return "story"
    if "post" in lower or "archive" in lower:
        return "post"
    return "video" if Path(uri).suffix.lower() in {".mp4", ".mov", ".m4v", ".webm"} else "photo"


def nested_media(node: Any, context: str = "", inherited: dict[str, Any] | None = None) -> Iterable[dict[str, Any]]:
    inherited = inherited or {}
    if isinstance(node, dict):
        local = dict(inherited)
        for key in ("creation_timestamp", "timestamp", "title"):
            if key in node and node[key] not in (None, ""):
                local[key] = node[key]
        uri = node.get("uri")
        if isinstance(uri, str) and Path(uri).suffix.lower() in MEDIA_EXTENSIONS:
            subtitle_uri = None
            subtitles = (
                node.get("media_metadata", {})
                .get("video_metadata", {})
                .get("subtitles", {})
            )
            if isinstance(subtitles, dict):
                subtitle_uri = subtitles.get("uri")
            yield {
                "uri": uri.replace("\\", "/"),
                "published_at": iso_timestamp(
                    node.get("creation_timestamp", local.get("timestamp"))
                ),
                "caption": str(node.get("title", local.get("title", ""))).strip(),
                "subtitle_uri": subtitle_uri,
                "kind": media_kind(uri, context),
                "context": context,
            }
        for key, child in node.items():
            if key in {"media_metadata", "exif_data", "camera_metadata"}:
                continue
            yield from nested_media(child, f"{context}/{key}", local)
    elif isinstance(node, list):
        for child in node:
            yield from nested_media(child, context, inherited)


def classify_topics(text: str) -> list[str]:
    lower = f" {text.lower()} "
    scored = []
    for topic, terms in TOPIC_RULES.items():
        score = sum(lower.count(term) for term in terms)
        if score:
            scored.append((score, topic))
    return [topic for _, topic in sorted(scored, reverse=True)[:3]]


def tokens(text: str) -> list[str]:
    return [
        word for word in re.findall(r"[а-яёa-z]{3,}", text.lower())
        if word not in STOPWORDS and not word.startswith("http")
    ]


def flatten_labels(value: Any, prefix: str = "") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if isinstance(value, dict):
        string_map = value.get("string_map_data")
        if isinstance(string_map, dict):
            for label, data in string_map.items():
                lower = str(label).lower()
                if any(fragment in lower for fragment in SENSITIVE_LABEL_FRAGMENTS):
                    continue
                if isinstance(data, dict):
                    row = {"label": str(label)}
                    for key in ("value", "timestamp"):
                        if key in data and data[key] not in (None, ""):
                            row[key] = data[key]
                    if len(row) > 1:
                        rows.append(row)
        if "label" in value:
            label = str(value.get("label", "")).strip()
            lower = label.lower()
            if label and not any(fragment in lower for fragment in SENSITIVE_LABEL_FRAGMENTS):
                row: dict[str, Any] = {"label": label}
                for key in ("value", "timestamp_value"):
                    if key in value:
                        row[key] = value[key]
                if isinstance(value.get("vec"), list):
                    row["values"] = [
                        item.get("value") for item in value["vec"]
                        if isinstance(item, dict) and item.get("value") is not None
                    ]
                rows.append(row)
        for key, child in value.items():
            if key not in {"media", "media_map_data", "string_map_data"}:
                rows.extend(flatten_labels(child, f"{prefix}/{key}"))
    elif isinstance(value, list):
        for child in value:
            rows.extend(flatten_labels(child, prefix))
    return rows


def markdown_safe(text: str) -> str:
    return text.replace("|", "\\|").replace("\r", " ").strip()


def main() -> int:
    args = parse_args()
    export_root = args.export_root.resolve()
    project_root = args.project_root.resolve()
    analysis_dir = project_root / "workspace" / "analysis"
    cards_dir = project_root / "workspace" / "evidence" / "content-cards"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    cards_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = project_root / "workspace" / "catalog" / "media-manifest.jsonl"
    manifest = [
        json.loads(line) for line in manifest_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    by_sha = {record["sha256"]: record for record in manifest}

    content_jsons = [
        export_root / "your_instagram_activity" / "media" / name
        for name in (
            "reels.json", "posts.json", "posts_1.json", "stories.json",
            "archived_posts.json", "other_content.json", "profile_photos.json",
            "reposts.json",
        )
    ]
    extracted: list[dict[str, Any]] = []
    seen_uri: set[str] = set()
    for path in content_jsons:
        if not path.exists():
            continue
        for item in nested_media(load_json(path), path.stem):
            uri = item["uri"]
            if uri in seen_uri:
                continue
            seen_uri.add(uri)
            media_path = export_root / uri
            if not media_path.exists():
                item["status"] = "blocked"
                item["limitation"] = "Файл, указанный в публикационном JSON, отсутствует."
                extracted.append(item)
                continue
            digest = sha256_file(media_path)
            item["sha256"] = digest
            item["content_id"] = f"ig-local-{digest[:12]}"
            item["file_name"] = media_path.name
            transcript = ""
            subtitle_uri = item.get("subtitle_uri")
            if subtitle_uri:
                subtitle_path = export_root / str(subtitle_uri)
                if subtitle_path.exists():
                    transcript = normalize_srt(subtitle_path)
                    subtitle_digest = sha256_file(subtitle_path)
                    subtitle_record = by_sha.get(subtitle_digest)
                    if subtitle_record:
                        subtitle_record.update({
                            "media_type": "caption",
                            "caption_available": bool(transcript),
                            "transcript_status": "not-applicable",
                            "visual_review_status": "not-applicable",
                            "analysis_status": "analyzed" if transcript else "needs-user",
                            "analysis_limitations": [] if transcript else ["SRT не содержит текста."],
                        })
            item["transcript"] = transcript
            combined = " ".join(part for part in (item.get("caption", ""), transcript) if part)
            item["topics"] = classify_topics(combined)
            item["word_count"] = len(tokens(combined))
            item["status"] = "partial"
            item["limitation"] = (
                "Текст проанализирован; визуальный слой ещё не проверен."
                if combined else "Caption/transcript отсутствуют; визуальный слой ещё не проверен."
            )
            record = by_sha.get(digest)
            if record:
                is_video = media_path.suffix.lower() in {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
                record.update({
                    "media_type": item["kind"] if item["kind"] in {"reel", "story"} else record["media_type"],
                    "published_at": item["published_at"],
                    "caption_available": bool(item.get("caption")),
                    "transcript_status": "complete" if transcript else (
                        "missing" if is_video else "not-applicable"
                    ),
                    "analysis_status": "partial",
                    "analysis_limitations": [item["limitation"]],
                })
            extracted.append(item)

    reviewed_path = analysis_dir / "visual" / "visual-reviewed-ids.json"
    reviewed_ids = set(json.loads(reviewed_path.read_text(encoding="utf-8"))) if reviewed_path.exists() else set()
    for cid in reviewed_ids:
        record = next((entry for entry in manifest if entry["content_id"] == cid), None)
        if not record:
            continue
        record["visual_review_status"] = "complete"
        record["analysis_status"] = "analyzed"
        record["analysis_limitations"] = [
            "Изображение просмотрено в полном кадре; индивидуальные performance-метрики отсутствуют."
        ]

    # Collect privacy-filtered profile and insights labels.
    profile_files = [
        export_root / "personal_information" / "personal_information" / "personal_information.json",
        export_root / "personal_information" / "personal_information" / "instagram_profile_information.json",
        export_root / "personal_information" / "personal_information" / "business_objectives.json",
        export_root / "personal_information" / "personal_information" / "profile_changes.json",
    ]
    profile_rows: list[dict[str, Any]] = []
    for path in profile_files:
        if path.exists():
            profile_rows.extend({"source": path.name, **row} for row in flatten_labels(load_json(path)))

    insights_dir = export_root / "logged_information" / "past_instagram_insights"
    insight_rows: list[dict[str, Any]] = []
    for path in sorted(insights_dir.glob("*.json")):
        insight_rows.extend({"source": path.name, **row} for row in flatten_labels(load_json(path)))

    all_text = " ".join(
        " ".join((item.get("caption", ""), item.get("transcript", "")))
        for item in extracted
    )
    word_counts = Counter(tokens(all_text))
    topic_counts = Counter(topic for item in extracted for topic in item.get("topics", []))
    month_counts = Counter(
        item["published_at"][:7] for item in extracted if item.get("published_at")
    )
    type_counts = Counter(item.get("kind", "unknown") for item in extracted)

    # Evidence cards: one per manifest entity; text-rich media cards are enriched.
    by_content_id = {
        item["content_id"]: item for item in extracted if item.get("content_id")
    }
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    for record in manifest:
        cid = record["content_id"]
        item = by_content_id.get(cid)
        card_rel = f"workspace/evidence/content-cards/{cid}.md"
        record["evidence_card"] = record.get("evidence_card") or card_rel
        card_path = cards_dir / f"{cid}.md"
        if record.get("source") == "browser" and card_path.exists():
            continue
        caption = item.get("caption", "") if item else ""
        transcript = item.get("transcript", "") if item else ""
        topics = ", ".join(item.get("topics", [])) if item else ""
        factual = (
            f"Доступен caption: {caption[:700]}" if caption else
            ("Доступен transcript/SRT: " + transcript[:700] if transcript else
             "Содержательный текстовый слой не обнаружен.")
        )
        limitations = "; ".join(record.get("analysis_limitations", [])) or "Нет зафиксированных."
        card = f"""# Evidence card: {cid}

## Паспорт

- Источник: {record.get('source')}
- Source locator: {record.get('source_locator')}
- Дата публикации: {record.get('published_at') or 'не извлечена'}
- Тип: {record.get('media_type')}
- Доступно: {'caption' if caption else ''}{' / transcript SRT' if transcript else ''}{' / полный визуальный кадр' if record.get('visual_review_status') == 'complete' else ''}
- Статус анализа: {record.get('analysis_status')}

## Фактическое содержание

{factual}

## Контент-механика

- Hook и первые 1–3 секунды: {'для статичного кадра визуальный слой проверен' if record.get('visual_review_status') == 'complete' else 'требует визуальной проверки'}.
- Структура и переходы: {'текстовый слой доступен' if (caption or transcript) else 'данных недостаточно'}.
- Голос и характерные формулировки: см. caption/transcript выше.
- Тематические маркеры: {topics or 'автоматически не выделены'}.
- Визуальные приёмы и B-roll: требует визуальной проверки.
- CTA: не подтверждён без ручного разбора.

## Реакция и метрики

Индивидуальные метрики публикации в выгрузке не сопоставлены с этим материалом.

## Сигналы личности и бренда

### Факты

Только содержание caption/transcript; выводы агрегируются в Brand DNA по нескольким материалам.

### Интерпретации

Не зафиксированы автоматически.

### Альтернативные объяснения

Материал может быть ситуативным, рекламным, репостом или частью серии.

### Возможные элементы Brand DNA

{topics or 'Требуется ручной разбор.'}

## Ограничения

- Что не было доступно: {limitations}
- Как это влияет на выводы: карточка не доказывает устойчивый личностный паттерн сама по себе.
- Confidence: {'medium' if (caption or transcript) else 'low'}
- Обновлено: {now}
"""
        card_path.write_text(card, encoding="utf-8")

    manifest_path.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in sorted(manifest, key=lambda x: x["content_id"])),
        encoding="utf-8",
    )
    (analysis_dir / "content-corpus.jsonl").write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in extracted),
        encoding="utf-8",
    )
    (analysis_dir / "profile-signals.json").write_text(
        json.dumps(profile_rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (analysis_dir / "insights.json").write_text(
        json.dumps(insight_rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    coverage = {
        "generated_at": now,
        "discovered_content_uris": len(extracted),
        "matched_content_ids": sum(bool(item.get("content_id")) for item in extracted),
        "caption_count": sum(bool(item.get("caption")) for item in extracted),
        "transcript_count": sum(bool(item.get("transcript")) for item in extracted),
        "type_counts": dict(type_counts),
        "month_counts": dict(sorted(month_counts.items())),
        "topic_signal_counts": dict(topic_counts.most_common()),
        "top_words": word_counts.most_common(120),
        "profile_rows": len(profile_rows),
        "insight_rows": len(insight_rows),
    }
    (analysis_dir / "coverage.json").write_text(
        json.dumps(coverage, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Human-readable corpus index, sorted by date and text richness.
    rows = sorted(
        (item for item in extracted if item.get("content_id")),
        key=lambda item: (item.get("published_at") or "", item.get("word_count", 0)),
        reverse=True,
    )
    lines = ["# Индекс текстового корпуса\n"]
    for item in rows:
        sample = item.get("caption") or item.get("transcript") or ""
        lines.extend([
            f"## {item['content_id']} · {item.get('published_at') or 'без даты'} · {item.get('kind')}\n",
            f"- Темы: {', '.join(item.get('topics', [])) or 'не классифицировано'}",
            f"- URI: `{item.get('uri')}`",
            f"- Слов: {item.get('word_count', 0)}\n",
            markdown_safe(sample[:1800]) + "\n",
        ])
    (analysis_dir / "text-corpus.md").write_text("\n".join(lines), encoding="utf-8")

    print(json.dumps(coverage, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
