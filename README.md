# Production Control

Backend на FastAPI для учёта производственных партий. [Техническое задание](production-control.md)

## Запуск через Docker Compose

Перед первым запуском нужно создать `.env` из [`.env.example`](.env.example), если файла ещё нет, и проверить настройки подключения и порты. Команды выполняются из корня проекта.

| Действие | Команда |
| --- | --- |
| Запустить сервисы в фоне | `docker compose up -d` |
| Пересобрать образы и запустить сервисы | `docker compose up -d --build` |
| Пересобрать образ и пересоздать контейнер API | `docker compose up -d --build --force-recreate api` |
| Посмотреть состояние контейнеров | `docker compose ps` |
| Посмотреть логи API и фоновых задач | `docker compose logs -f api celery_worker celery_beat` |
| Остановить сервисы с сохранением данных | `docker compose down` |

Перед запуском Uvicorn контейнер API выполняет `alembic upgrade head` и создаёт бакеты MinIO через [`scripts/init_minio.py`](scripts/init_minio.py).

### Быстрая проверка API через Makefile

`make` из корня проекта:

```bash
make api
```

[`Makefile`](Makefile) запускает Uvicorn из `.venv` с автоперезагрузкой на порту `8000`. Для сценариев с данными и фоновыми задачами используются сервисы по адресам из `.env`.

## Веб-панели

На [главной странице API](http://127.0.0.1:8000/) есть ссылки на Swagger UI и панели сервисов, порты из `.env`.

| Панель | Адрес | Переменная порта |
| --- | --- | --- |
| Swagger UI | [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | `API_HOST_PORT` |
| Flower | [127.0.0.1:5555](http://127.0.0.1:5555/) | `FLOWER_PANEL_HOST_PORT` |
| RabbitMQ | [127.0.0.1:15672](http://127.0.0.1:15672/) | `RABBITMQ_PANEL_HOST_PORT` |
| Redis | [127.0.0.1:8001](http://127.0.0.1:8001/) | `REDIS_PANEL_HOST_PORT` |
| MinIO | [127.0.0.1:9001](http://127.0.0.1:9001/) | `MINIO_PANEL_HOST_PORT` |

Учётные данные сервисов задаются в `.env`. При изменении портов панели доступны напрямую по новым адресам. Ссылки на главной странице используют номера портов из [`index.html`](index.html).

## Примеры запросов

Примеры для Bash. В последующих запросах используются идентификаторы из ответов API. Для повторного создания записей нужны новые номера партий или коды продукции.

```bash
API=http://127.0.0.1:8000/api/v1
curl -sS "$API/health/"
```

### Партии и продукция

```mermaid
flowchart LR
    A["Создать партию"] --> B["Добавить коды продукции"]
    B --> C["Отметить агрегацию"]
    C --> D["Посмотреть статистику"]
```

При создании партии API принимает массив со сменными заданиями и возвращает `201` с массивами `created` и `skipped`. Время без часового пояса интерпретируется как московское.

```bash
curl -sS "$API/batches" -H 'Content-Type: application/json' -d @- <<'JSON'
[
  {
    "СтатусЗакрытия": false,
    "ПредставлениеЗаданияНаСмену": "Изготовить 1000 болтов М10",
    "РабочийЦентр": "Цех №1",
    "ИдентификаторРЦ": "RC-001",
    "Смена": "1 смена",
    "Бригада": "Бригада Иванова",
    "НомерПартии": 22222,
    "ДатаПартии": "2024-01-30",
    "Номенклатура": "Болт М10х50",
    "КодЕКН": "EKN-12345",
    "ДатаВремяНачалаСмены": "2024-01-30T08:00:00",
    "ДатаВремяОкончанияСмены": "2024-01-30T20:00:00"
  }
]
JSON
```

`BATCH_ID` — значение `id` из массива `created`. Для агрегации партия должна быть открыта. При запущенном Celery Beat для проверки нужна смена с окончанием в будущем, иначе автозакрытие может закрыть партию.

```bash
BATCH_ID=1

curl -sS "$API/batches?work_center_identifier=RC-001&offset=0&limit=20"
curl -sS "$API/batches/$BATCH_ID"

curl -sS -X PATCH "$API/batches/$BATCH_ID" \
  -H 'Content-Type: application/json' -d '{"shift":"2 смена"}'

curl -sS "$API/products" -H 'Content-Type: application/json' \
  -d "{\"batch_id\":$BATCH_ID,\"unique_codes\":[\"CODE001\",\"CODE002\"]}"

curl -sS "$API/batches/$BATCH_ID/aggregate" \
  -H 'Content-Type: application/json' -d '{"unique_code":"CODE001"}'
```

Списки с пагинацией возвращают `items`, `total`, `offset` и `limit`. Ошибки содержат `detail` и `code`, например `batch_not_found` (404) или `already_aggregated` (409).

### Фоновые задачи и скачивание файлов

```mermaid
sequenceDiagram
    participant C as Клиент
    participant A as FastAPI
    participant Q as RabbitMQ
    participant W as Celery Worker
    participant M as MinIO
    participant R as Redis
    C->>A: POST отчёта или экспорта
    A->>Q: Поставить задачу в очередь
    A-->>C: 202, task_id
    Q->>W: Передать задачу
    W->>M: Загрузить файл
    W->>R: Сохранить итог со ссылкой
    C->>A: GET /api/v1/tasks/{task_id}
    A->>R: Прочитать статус и результат
    A-->>C: SUCCESS, result.url
    C->>M: Скачать файл по ссылке
```

Массовая агрегация, отчёт, импорт и экспорт возвращают `202` с `task_id` и `status: "PENDING"`.

```bash
# Массовая агрегация принимает от 101 кода, добавленного в открытую партию.
codes=$(printf '"BULK-%03d",' {1..100}; printf '"BULK-101"')
curl -sS "$API/products" -H 'Content-Type: application/json' \
  -d "{\"batch_id\":$BATCH_ID,\"unique_codes\":[$codes]}"
curl -sS "$API/batches/$BATCH_ID/aggregate-async" \
  -H 'Content-Type: application/json' -d "{\"unique_codes\":[$codes]}"

# Отчёт по партии. Также доступен format: "excel".
curl -sS "$API/batches/$BATCH_ID/reports" \
  -H 'Content-Type: application/json' -d '{"format":"pdf"}'

# Импорт CSV или XLSX по указанному пути.
curl -sS "$API/batches/import" -F 'file=@batches.csv'

# Экспорт. Также доступен format: "excel".
curl -sS "$API/batches/export" -H 'Content-Type: application/json' \
  -d '{"format":"csv","filters":{"is_closed":false,"date_from":"2024-01-01","date_to":"2024-01-31"}}'
```

`TASK_ID` — идентификатор из ответа на постановку задачи.

```bash
TASK_ID='<task_id>'
curl -sS "$API/tasks/$TASK_ID"
```

| Статус | Содержимое `result` |
| --- | --- |
| `PENDING` | `null` |
| `PROGRESS` | `current`, `total`, `progress` в процентах |
| `SUCCESS` | Итог задачи |
| `FAILURE` | Текст ошибки |

- **Массовая агрегация** возвращает количество обработанных, агрегированных и отклонённых кодов, а также причины ошибок по кодам.
- **Отчёт** в Excel содержит листы «Партия», «Продукция» и «Статистика». PDF также содержит график агрегации по часам. В результате есть `filename`, `size` в байтах и ссылка. Если передан `email`, поле `email_status` сообщает, что отправка писем не подключена.
- **Импорт** принимает XLSX или CSV до 10 МБ. Заголовки колонок совпадают с русскими ключами запроса создания партий. Итог содержит счётчики и ошибки с номерами строк.
- **Экспорт** возвращает число партий в `total` и ссылку на CSV или XLSX.

После успешного экспорта `GET /api/v1/tasks/{task_id}` возвращает, например, такой JSON (ссылка сокращена):

```json
{
  "task_id": "5014d08f-86a8-4dcb-88c8-3b4e697cad08",
  "status": "SUCCESS",
  "result": {
    "url": "http://localhost:9000/exports/batches-5014d08f-86a8-4dcb-88c8-3b4e697cad08.csv?…",
    "expires_in": 604800,
    "expires_at": "2026-12-16T09:30:00Z",
    "total": 12
  }
}
```

В объекте `result` поле `url` содержит ссылку на скачивание, а `expires_at` — дату и время в UTC, до которых она действует. Ссылка выдаётся на 7 дней. Для отчёта эти поля возвращаются в том же месте.

### Аналитика

```bash
curl -sS "$API/analytics/dashboard"
curl -sS "$API/batches/$BATCH_ID/statistics"

# Для сравнения нужно от 2 до 10 существующих ID партий.
curl -sS "$API/analytics/compare-batches" \
  -H 'Content-Type: application/json' -d '{"batch_ids":[1,2]}'
```

Дашборд показывает сводку, показатели за сегодня, разбивку по сменам и топ рабочих центров. Статистика партии показывает выполнение, темп и прогноз окончания. Сравнение возвращает метрики каждой партии и средние значения.

## Webhooks

Полный URL получателя указывается в `WEBHOOK_ALLOWED_URLS` в `.env` и в запросе на создание подписки. Пустой список блокирует создание подписок и отправку. HTTP разрешён только в `development`.

```dotenv
WEBHOOK_ALLOWED_URLS='["https://erp.example.com/webhooks/production"]'
```

В ответе `201` вернётся ID подписки. Для проверки подписи получателю нужен тот же `secret_key`, который указан при создании подписки.

```bash
curl -sS "$API/webhooks" -H 'Content-Type: application/json' -d '{
  "url": "https://erp.example.com/webhooks/production",
  "events": ["batch_closed", "report_generated"],
  "secret_key": "replace-with-your-secret",
  "retry_count": 3,
  "timeout": 10
}'

WEBHOOK_ID=1
curl -sS "$API/webhooks"
curl -sS "$API/webhooks/$WEBHOOK_ID/deliveries?offset=0&limit=20"

curl -sS -X PATCH "$API/webhooks/$WEBHOOK_ID" \
  -H 'Content-Type: application/json' -d '{"is_active":false}'

curl -sS -X DELETE "$API/webhooks/$WEBHOOK_ID"
```

Доступные события: `batch_created`, `batch_updated`, `batch_closed`, `product_aggregated`, `report_generated`, `import_completed`. Для проверки истории доставок можно запросить отчёт или закрыть партию, пока подписка активна.

```json
{
  "event": "batch_closed",
  "data": {
    "id": 123,
    "batch_number": 22222,
    "closed_at": "2024-01-30T20:00:00Z",
    "statistics": {"total_products": 1000, "aggregated": 850, "aggregation_rate": 85.0}
  },
  "timestamp": "2024-01-30T20:00:00Z"
}
```

```mermaid
flowchart LR
    A["Событие"] --> B["Запись доставки в PostgreSQL"]
    B --> C["Задача Celery в RabbitMQ"]
    C --> D["Worker подписывает тело"]
    D --> E["POST получателю"]
    E -->|"2xx"| F["success"]
    E -->|"Сбой или таймаут"| G["Повтор или failed"]
```

Успешная доставка получает ответ `2xx` за `timeout` секунд. При `retry_count: 3` выполняются до трёх попыток, с паузами 1 и 2 минуты перед повторами. В доставке есть заголовки `X-Event`, `X-Delivery-Id` и `X-Signature: sha256=<hex>`.

### Проверка подписи webhook

На стороне получателя подпись проверяется до разбора JSON. Для проверки нужны исходные байты тела (`await request.body()` в FastAPI), заголовок `X-Signature` и секрет подписки. При неверной подписи получатель возвращает `401`.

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

## Хранение и фоновые операции

Маршруты FastAPI принимают запросы, Pydantic проверяет входные данные, сервисы выполняют бизнес-логику, а репозитории работают с БД через асинхронный SQLAlchemy.

PostgreSQL хранит рабочие центры, партии, продукцию, подписки и историю доставок. RabbitMQ передаёт задачи Celery. Redis хранит прогресс и результаты задач в базе `1`, а кэш API в базе `0`.

| Кэш Redis | Ключ | TTL |
| --- | --- | --- |
| Дашборд | `dashboard_stats` | 5 минут |
| Список партий | `batches_list:<хеш фильтров>` | 1 минута |
| Партия с продукцией | `batch_detail:{id}` | 10 минут |
| Статистика партии | `batch_statistics:{id}` | 5 минут |

При изменении данных API удаляет затронутые ключи. Celery Beat обновляет кэш дашборда по расписанию.

MinIO хранит отчёты, импортируемые и экспортируемые файлы в бакетах `reports`, `imports` и `exports`. Имена задаются переменными `MINIO_BUCKET_REPORTS`, `MINIO_BUCKET_IMPORTS` и `MINIO_BUCKET_EXPORTS`. В Compose API и worker обращаются к `minio:9000`. Адрес, на который браузер отправляет запрос скачивания, задаёт `MINIO_PUBLIC_ENDPOINT` (по умолчанию `localhost:9000`).

| Периодичность | Задача Celery Beat |
| --- | --- |
| Ежедневно в 01:00 МСК | Закрыть партии с истёкшей сменой |
| Ежедневно в 02:00 МСК | Удалить файлы старше 30 дней из MinIO |
| Каждые 5 минут | Обновить статистику дашборда |
| Каждые 15 минут | Поставить в очередь неуспешные доставки webhook с оставшимися попытками |

## Проверки проекта

Для сервисов предусмотрены unit-тесты в `tests/unit/`, для API — integration-тесты в `tests/integration/`. Требование ТЗ к покрытию — от 70%. Дополнительные требования к наблюдаемости, доступу к API и AI-практике приведены в [ТЗ](production-control.md).
