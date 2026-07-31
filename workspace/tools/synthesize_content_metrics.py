#!/usr/bin/env python3
"""Compute evidence-linked content-system metrics from the derived corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


SIGNALS = {
    "вопрос к аудитории": r"\?|а (?:как|что|вы|ты)|как считаете|сталкивал",
    "подписка/переход": r"подпис|заходи|ссылк|хайлайт|профил",
    "комментарий/диалог": r"напиши|коммент|расскажи|как считаете|а вы|а ты",
    "сохранение/репост": r"сохран|поделись|перешли|репост",
    "ошибки и честный разбор": r"ошиб|косяк|если чест|продолб|провал|проблем|брак|неудач",
    "системность и результат": r"систем|план|задач|результат|делег|процесс|итоги",
    "качество и премиальность": r"качеств|премиальн|ткан|крой|натуральн|дороже",
    "IT и профессионализм": r"\bit\b|айти|разработ|програм|тимлид|собесед|профессионал",
    "спорт и дисциплина": r"спорт|трен|зал|дисциплин|питани|восстанов",
    "деньги и бизнес": r"выруч|продаж|доход|зарплат|деньг|бизнес|предприним",
}


def args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", type=Path, required=True)
    return parser.parse_args()


def text_of(item: dict) -> str:
    return re.sub(r"\s+", " ", f"{item.get('caption', '')} {item.get('transcript', '')}").strip()


def fingerprint(text: str) -> str:
    normalized = re.sub(r"[^а-яёa-z0-9]+", "", text.lower())
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def hook_type(text: str) -> str:
    lower = text.lower()[:240]
    if "?" in lower or re.match(r"^(а |как |что |почему |стоит ли)", lower):
        return "вопрос"
    if re.match(r"^(мало кто|никогда|один из|самый|худший|лучший)", lower):
        return "контринтуитивное/категоричное утверждение"
    if re.match(r"^(я |когда я|год назад|три месяца|восемь лет)", lower):
        return "личная история"
    if re.search(r"\b\d+[^\s]*", lower):
        return "число/конкретика"
    if re.match(r"^(если|когда|чтобы|как сделать|что делать)", lower):
        return "проблема/решение"
    return "заявление/контекст"


def main() -> int:
    ns = args()
    path = ns.project_root / "workspace" / "analysis" / "content-corpus.jsonl"
    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    text_items = [item for item in items if text_of(item)]
    unique: dict[str, dict] = {}
    for item in sorted(text_items, key=lambda row: row.get("word_count", 0), reverse=True):
        unique.setdefault(fingerprint(text_of(item)), item)

    signal_counts = Counter()
    signal_evidence: dict[str, list[dict]] = defaultdict(list)
    hook_counts = Counter()
    hook_evidence: dict[str, list[str]] = defaultdict(list)
    month_topic = defaultdict(Counter)
    month_type = defaultdict(Counter)
    topic_evidence: dict[str, list[dict]] = defaultdict(list)

    for item in unique.values():
        text = text_of(item)
        lower = text.lower()
        hook = hook_type(text)
        hook_counts[hook] += 1
        if len(hook_evidence[hook]) < 8:
            hook_evidence[hook].append(item["content_id"])
        for signal, pattern in SIGNALS.items():
            if re.search(pattern, lower, re.I):
                signal_counts[signal] += 1
                if len(signal_evidence[signal]) < 10:
                    signal_evidence[signal].append({
                        "content_id": item["content_id"],
                        "published_at": item.get("published_at"),
                        "kind": item.get("kind"),
                        "excerpt": text[:420],
                    })
        month = (item.get("published_at") or "unknown")[:7]
        month_type[month][item.get("kind", "unknown")] += 1
        for topic in item.get("topics", []):
            month_topic[month][topic] += 1
            if len(topic_evidence[topic]) < 12:
                topic_evidence[topic].append({
                    "content_id": item["content_id"],
                    "published_at": item.get("published_at"),
                    "kind": item.get("kind"),
                    "word_count": item.get("word_count"),
                    "excerpt": text[:520],
                })

    result = {
        "text_bearing_items": len(text_items),
        "unique_texts": len(unique),
        "exact_or_near_exact_repeats": len(text_items) - len(unique),
        "signal_counts_unique_texts": dict(signal_counts.most_common()),
        "signal_evidence": signal_evidence,
        "hook_counts_unique_texts": dict(hook_counts.most_common()),
        "hook_evidence": hook_evidence,
        "monthly_unique_text_types": {
            month: dict(counts) for month, counts in sorted(month_type.items())
        },
        "monthly_topic_signals": {
            month: dict(counts) for month, counts in sorted(month_topic.items())
        },
        "topic_evidence": topic_evidence,
    }
    output = ns.project_root / "workspace" / "analysis" / "deep-metrics.json"
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "text_bearing_items": result["text_bearing_items"],
        "unique_texts": result["unique_texts"],
        "repeats": result["exact_or_near_exact_repeats"],
        "signals": result["signal_counts_unique_texts"],
        "hooks": result["hook_counts_unique_texts"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
