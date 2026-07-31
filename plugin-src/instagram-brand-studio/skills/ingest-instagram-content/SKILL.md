---
name: ingest-instagram-content
description: Индексировать локальный Instagram export, ручные фото/видео и разрешённые браузерные записи; создавать стабильные content_id, manifest, coverage report и статусы полноты. Использовать при импорте, повторной синхронизации, проверке охвата материалов или подготовке контента к аудиту.
---

# Импорт контента Instagram

1. Найти корень Instagram-проекта по `AGENTS.md`; не писать рабочие данные в каталог skill.
2. Прочитать `../../references/data-contract.md` и `references/ingestion-rules.md`.
3. Проверить входы `workspace/inputs/instagram-export`, `manual-media` и явно переданные пути.
4. Запустить `scripts/build_manifest.py` с явными `--project-root`, `--input` и `--output`.
5. Запустить `scripts/validate_manifest.py` для созданного manifest.
6. Для каждого уникального материала создать или обновить evidence card по проектному шаблону. Не утверждать полный просмотр без полного файла и полного просмотра.
7. Выдать coverage: обнаруженные locators, уникальные материалы, дубликаты, `analyzed`, `partial`, `blocked`, `needs-user` и причины.

Не устанавливать `ffmpeg`, транскрипцию или иные зависимости без разрешения. Если инструмент недоступен, сохранить материал и честный статус вместо пропуска.

Для авторизованного Instagram использовать Browser только на чтение. Не получать cookies, tokens или session storage.

Готовность: все обнаруженные locators представлены основной записью или `duplicate_locators`; manifest валиден; ограничения перечислены.
