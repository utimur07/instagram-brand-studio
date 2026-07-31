#!/usr/bin/env python3
"""Build labeled contact sheets for representative Instagram export images."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-root", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    return parser.parse_args()


def evenly_spaced(items: list[dict], count: int) -> list[dict]:
    if len(items) <= count:
        return items
    if count <= 1:
        return [items[0]]
    return [items[round(index * (len(items) - 1) / (count - 1))] for index in range(count)]


def render(items: list[dict], export_root: Path, output: Path, title: str) -> None:
    cols = 5
    cell_w, image_h, label_h = 260, 260, 44
    header_h = 42
    rows = max(1, math.ceil(len(items) / cols))
    canvas = Image.new("RGB", (cols * cell_w, header_h + rows * (image_h + label_h)), "white")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()
    draw.text((12, 12), title, fill="black", font=font)
    for index, item in enumerate(items):
        row, col = divmod(index, cols)
        x, y = col * cell_w, header_h + row * (image_h + label_h)
        path = export_root / item["uri"]
        try:
            with Image.open(path) as source:
                source = ImageOps.exif_transpose(source).convert("RGB")
                thumb = ImageOps.fit(source, (cell_w, image_h), method=Image.Resampling.LANCZOS)
                canvas.paste(thumb, (x, y))
        except Exception:
            draw.rectangle((x, y, x + cell_w, y + image_h), fill="#dddddd")
            draw.text((x + 8, y + 8), "unreadable", fill="red", font=font)
        label = f"{item['content_id']}\n{(item.get('published_at') or '')[:10]} {item.get('kind', '')}"
        draw.rectangle((x, y + image_h, x + cell_w, y + image_h + label_h), fill="white")
        draw.text((x + 6, y + image_h + 5), label, fill="black", font=font)
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, quality=92)


def main() -> int:
    args = parse_args()
    corpus_path = args.project_root / "workspace" / "analysis" / "content-corpus.jsonl"
    items = [
        json.loads(line) for line in corpus_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    images = [
        item for item in items
        if Path(item.get("uri", "")).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        and (args.export_root / item["uri"]).exists()
    ]
    by_month: dict[str, list[dict]] = defaultdict(list)
    for item in sorted(images, key=lambda row: row.get("published_at") or ""):
        month = (item.get("published_at") or "unknown")[:7]
        by_month[month].append(item)

    timeline: list[dict] = []
    for month in sorted(by_month):
        timeline.extend(evenly_spaced(by_month[month], 4))
    posts = evenly_spaced([item for item in images if item.get("kind") == "post"], 50)
    fattore = evenly_spaced([
        item for item in images
        if "fattore" in (item.get("caption", "") + " " + item.get("transcript", "")).lower()
    ], 50)
    text_rich = evenly_spaced(sorted(
        images, key=lambda row: row.get("word_count", 0), reverse=True
    )[:80], 50)

    out = args.project_root / "workspace" / "analysis" / "visual"
    render(timeline, args.export_root, out / "timeline-sample.png", "Timeline: 4 images per month")
    render(posts, args.export_root, out / "posts-sample.png", "Posts: evenly sampled")
    render(fattore, args.export_root, out / "fattore-sample.png", "FATTORE-linked images")
    render(text_rich, args.export_root, out / "text-rich-sample.png", "Images with richest captions")
    reviewed_ids = sorted({
        item["content_id"]
        for group in (timeline, posts, fattore, text_rich)
        for item in group
        if item.get("content_id")
    })
    (out / "visual-reviewed-ids.json").write_text(
        json.dumps(reviewed_ids, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({
        "images_available": len(images),
        "timeline_sample": len(timeline),
        "posts_sample": len(posts),
        "fattore_sample": len(fattore),
        "text_rich_sample": len(text_rich),
        "unique_reviewed_ids": len(reviewed_ids),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
