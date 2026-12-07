# Production Control

Backend на FastAPI для учёта производственных партий. [Техническое задание](production-control.md)

## Разрешённые получатели webhook

Для webhook-подписок в `.env` указываются доверенные получатели. Каждый элемент списка — полный URL. Пустой список запрещает создание подписок и отправку webhook. HTTP разрешён только в `development`.

```dotenv
WEBHOOK_ALLOWED_URLS='["https://erp.example.com/webhooks/production"]'
```

## Проверка подписи webhook

Получатель проверяет заголовок `X-Signature` по исходным байтам HTTP-запроса до разбора JSON. Для проверки используется `secret_key`, заданный при создании подписки.

```python
import hmac


def verify_webhook_signature(
    body: bytes,
    signature: str | None,
    secret_key: str,
) -> bool:
    if signature is None:
        return False

    digest = hmac.digest(secret_key.encode("utf-8"), body, "sha256").hex()
    expected = f"sha256={digest}".encode("ascii")
    return hmac.compare_digest(expected, signature.encode("utf-8"))
```

В FastAPI `body` получается через `await request.body()`, а `signature` — через `request.headers.get("X-Signature")`. При неверной подписи получатель возвращает `401` до обработки события.

## Запуск через Docker Compose

| Действие | Команда |
| --- | --- |
| Запустить сервисы в фоне | `docker compose up -d` |
| Пересобрать образы и запустить сервисы | `docker compose up -d --build` |
| Пересобрать образ и пересоздать контейнер API | `docker compose up -d --build --force-recreate api` |

### Откат всех миграций

Выполняй откат только в локальной БД, если данные можно удалить. Команда удалит таблицы, созданные миграциями, вместе с их данными. Контейнер `api` должен быть запущен.

```bash
docker compose exec api alembic downgrade base
```
