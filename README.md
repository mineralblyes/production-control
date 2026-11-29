# production-control


```
production-control/
│
├── src/
│   ├── api/v1/
│   │   ├── routers/        # batches.py, products.py, webhooks.py, tasks.py, analytics.py
│   │   └── schemas/        # batch.py, product.py, webhook.py, task.py, common.py
│   │
│   ├── core/               # config.py, database.py, exceptions.py, cache.py, dependencies.py
│   ├── data/
│   │   ├── models/         # batch.py, product.py, work_center.py, webhook.py
│   │   └── repositories/   # base_repository.py, batch_repository.py, product_repository.py, webhook_repository.py
│   │
│   ├── domain/
│   │   ├── services/       # batch_service.py, product_service.py, webhook_service.py, analytics_service.py
│   │   └── exceptions/
│   │
│   ├── tasks/              # aggregation.py, reports.py, imports.py, exports.py, webhooks.py, scheduled.py
│   ├── storage/            # minio_service.py
│   ├── utils/              # excel_parser.py, excel_generator.py, pdf_generator.py, hmac_utils.py
│   ├── celery_app.py
│   └── main.py
│
├── alembic/
├── tests/                  # unit/, integration/, conftest.py
├── scripts/init_minio.py
├── docker-compose.yml
├── Dockerfile
├── .env.example
├── pyproject.toml
└── README.md
```


## установка зависимостей
```bash
uv init --no-package --python 3.14
uv add -r req.txt
uv add --dev -r req-dev.txt
```

