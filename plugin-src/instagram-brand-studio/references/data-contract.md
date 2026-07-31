# Общий контракт данных Instagram Brand Studio

## Пути

Все рабочие пути разрешать от корня открытого Instagram-проекта:

- manifest: `workspace/catalog/media-manifest.jsonl`;
- evidence cards: `workspace/evidence/content-cards/<content_id>.md`;
- onboarding: `workspace/profile/onboarding.md`;
- Brand DNA: `workspace/profile/brand-dna.md`;
- аудит: `workspace/strategy/account-audit.md`;
- backlog: `workspace/strategy/opportunity-backlog.md`;
- сценарии: `workspace/scripts/`;
- эксперименты: `workspace/analytics/experiments.csv`;
- learnings: `workspace/analytics/learnings.md`.

## Content ID

- Локальный файл: `ig-local-<первые 12 символов sha256 содержимого>`.
- Instagram shortcode/platform ID: `ig-web-<shortcode-or-platform-id>`.
- При отсутствии ID: детерминированный digest от типа, нормализованной даты, автора и canonical URL.
- Повторный импорт не меняет идентификатор.

## Manifest

Одна JSONL-запись описывает одну уникальную сущность. Дубликаты того же содержимого перечислять в `duplicate_locators`.

Обязательные поля:

```json
{
  "content_id": "ig-local-000000000000",
  "source": "export",
  "source_locator": "workspace/inputs/instagram-export/example.mp4",
  "media_type": "video",
  "published_at": null,
  "duration_seconds": null,
  "caption_available": false,
  "transcript_status": "missing",
  "visual_review_status": "missing",
  "analysis_status": "partial",
  "analysis_limitations": ["Transcript и визуальный разбор отсутствуют."],
  "evidence_card": null,
  "sha256": "64-hex",
  "last_checked_at": "ISO-8601"
}
```

Допустимые значения:

- `source`: `export`, `manual`, `browser`;
- `media_type`: `reel`, `video`, `photo`, `carousel`, `story`, `highlight`, `caption`, `unknown`;
- `transcript_status`: `complete`, `partial`, `missing`, `not-applicable`;
- `visual_review_status`: `complete`, `sampled`, `missing`, `not-applicable`;
- `analysis_status`: `analyzed`, `partial`, `blocked`, `needs-user`.

Для `partial` и `blocked` обязательно заполнять `analysis_limitations`. Не хранить абсолютные пути, secrets или cookies.

## Evidence card

Карточка содержит `content_id`, источник, дату, тип, реально доступные слои, factual summary, hook, структуру, голос, emotion/tension/payoff, visuals, CTA, реакцию, метрики, факты о личности, интерпретации, альтернативные объяснения, Brand DNA signals, ограничения и confidence.

Не использовать формулировку «просмотрено полностью», если отсутствует полный видеофайл либо полный непрерывный просмотр со звуком.

## Brand DNA

Каждый claim хранить как строку:

```text
claim | kind | evidence_content_ids | confidence | owner_status | updated_at
```

- `kind`: `fact`, `pattern`, `interpretation`, `hypothesis`;
- `confidence`: `low`, `medium`, `high`;
- `owner_status`: `unreviewed`, `confirmed`, `corrected`, `rejected`.

Для `pattern`, `interpretation` и `hypothesis` требовать минимум два независимых `content_id`; единственный источник означает слабый сигнал и не выше `low`.

## Experiments

CSV-заголовок:

```csv
experiment_id,content_id,published_at,objective,audience_segment,content_pillar,topic,format,duration_seconds,hook_variant,hypothesis,reach,plays,average_watch_time_seconds,retention_3s_percent,completion_rate_percent,likes,comments,saves,shares,profile_visits,follows,cta_result,measurement_window_days,notes
```

Пустое поле означает «нет данных». Ноль использовать только для фактически измеренного нулевого значения.
