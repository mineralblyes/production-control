from src.core.config import settings
from src.storage.minio_service import MinioService


def main() -> None:
    storage = MinioService()
    for bucket in settings.minio_buckets:
        storage.ensure_bucket(bucket)


if __name__ == "__main__":
    main()
