from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import PurePosixPath

from minio import Minio
from minio.datatypes import Object
from minio.error import S3Error
from urllib3 import PoolManager

from ..core.config import settings

TEMPORARY_S3_ERRORS = {"InternalError", "SlowDown", "ServiceUnavailable", "RequestTimeout"}
CONTENT_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv; charset=utf-8",
    ".pdf": "application/pdf",
    ".json": "application/json",
}


class MinioService:
    def __init__(self):
        credentials = {
            "access_key": settings.minio_access_key,
            "secret_key": settings.minio_secret_key,
            "region": "us-east-1",
        }
        self.client = Minio(
            settings.minio_endpoint,
            secure=settings.minio_secure,
            http_client=PoolManager(timeout=10, retries=False),
            **credentials,
        )
        # Отдельный клиент подписывает публичный адрес, не обращаясь к нему из контейнера.
        self.public_client = Minio(
            settings.minio_public_endpoint,
            secure=settings.minio_public_secure,
            **credentials,
        )

    def ensure_bucket(self, bucket: str) -> None:
        if not self.client.bucket_exists(bucket):
            try:
                self.client.make_bucket(bucket)
            except S3Error as exc:
                if exc.code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
                    raise

    def upload(
        self,
        bucket: str,
        name: str,
        content: bytes,
    ) -> None:
        extension = PurePosixPath(name).suffix.lower()
        content_type = CONTENT_TYPES.get(extension, "application/octet-stream")
        self.ensure_bucket(bucket)
        self.client.put_object(
            bucket, name, BytesIO(content), len(content), content_type=content_type
        )

    def download(self, bucket: str, name: str) -> bytes:
        response = self.client.get_object(bucket, name)
        try:
            content = response.read(10 * 1024 * 1024 + 1)
            if len(content) > 10 * 1024 * 1024:
                raise ValueError("Файл превышает 10 МБ")
            return content
        finally:
            response.close()
            response.release_conn()

    def download_link(self, bucket: str, name: str) -> dict[str, str | int]:
        expires_in = 7 * 24 * 60 * 60
        expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
        return {
            "url": self.public_client.presigned_get_object(
                bucket, name, expires=timedelta(seconds=expires_in)
            ),
            "expires_in": expires_in,
            "expires_at": expires_at.isoformat().replace("+00:00", "Z"),
        }

    def list_files(self, bucket: str) -> Iterator[Object]:
        return self.client.list_objects(bucket, recursive=True)

    def delete(self, bucket: str, name: str) -> None:
        self.client.remove_object(bucket, name)

    def delete_old_files(self, bucket: str, cutoff: datetime) -> int:
        deleted = 0
        if self.client.bucket_exists(bucket):
            for file in self.list_files(bucket):
                if file.object_name and file.last_modified and file.last_modified < cutoff:
                    self.delete(bucket, file.object_name)
                    deleted += 1
        return deleted
