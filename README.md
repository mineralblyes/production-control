# Production Control

Backend для учёта производственных партий на FastAPI. Проект находится в разработке; требования описаны в [техническом задании](production-control.md).

## Текущее состояние

- В API подключены проверка состояния `/api/v1/health/` и маршруты партий. Создание партий реализовано, но полный сценарий на работающей БД ещё не проверен; остальные маршруты партий не завершены.
- В Compose определены PostgreSQL, RabbitMQ, Redis, API, Celery worker и Beat. Конфигурация Compose проверена, запуск контейнеров и доставка `batch_created` пока не проверены.
- Начальная миграция пяти таблиц находится в `alembic/versions/`. Её применение к БД ещё не проверено.

## Запуск

Требуются Docker и Docker Compose. При отсутствии `.env` создаётся копия `.env.example`:

```bash
test -f .env || cp .env.example .env
```

Для webhook-подписок в `.env` указываются доверенные получатели. Каждый элемент списка — полный URL. Пустой список запрещает создание подписок и отправку webhook. HTTP разрешён только в `development`.

```dotenv
WEBHOOK_ALLOWED_URLS='["https://erp.example.com/webhooks/production"]'
```

Сервисы запускаются командой:

```bash
docker compose up --build -d
```

После первого запуска схема БД создаётся командой:

```bash
docker compose exec api alembic upgrade head
```

После запуска API доступен по адресу `http://localhost:8000`, документация маршрутов — по адресу `http://localhost:8000/docs`. Состояние контейнеров выводит `docker compose ps`.

Проверка полного сценария создания партии остаётся следующим этапом разработки.


### Docker

```bash
docker compose up -d
docker compose up -d --build
docker compose up -d --build --force-recreate api
```