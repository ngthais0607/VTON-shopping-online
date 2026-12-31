import json
from datetime import datetime
from typing import BinaryIO, Protocol

from fastapi import Request
from minio import Minio

from app.core.config import Settings


class ProductStorage(Protocol):
    def ensure_bucket(self) -> None: ...

    def put(
        self,
        object_name: str,
        stream: BinaryIO,
        content_type: str,
    ) -> None: ...

    def get(self, object_name: str) -> bytes: ...

    def delete(self, object_name: str) -> None: ...

    def list_older(self, prefix: str, cutoff: datetime) -> list[str]: ...

    def public_url(self, object_name: str) -> str: ...


class MinioProductStorage:
    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.minio_bucket
        if settings.minio_external_url and settings.minio_external_url.strip():
            self._external_url = settings.minio_external_url.rstrip("/")
        else:
            scheme = "https" if settings.minio_secure else "http"
            self._external_url = f"{scheme}://{settings.minio_endpoint.rstrip('/')}"
        self._client = Minio(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )

    def ensure_bucket(self) -> None:
        if not self._client.bucket_exists(self._bucket):
            self._client.make_bucket(self._bucket)

        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"AWS": ["*"]},
                    "Action": ["s3:GetObject"],
                    "Resource": [f"arn:aws:s3:::{self._bucket}/products/*"],
                }
            ],
        }
        self._client.set_bucket_policy(self._bucket, json.dumps(policy))

    def put(
        self,
        object_name: str,
        stream: BinaryIO,
        content_type: str,
    ) -> None:
        self._client.put_object(
            bucket_name=self._bucket,
            object_name=object_name,
            data=stream,
            length=-1,
            part_size=10 * 1024 * 1024,
            content_type=content_type,
        )

    def get(self, object_name: str) -> bytes:
        response = self._client.get_object(self._bucket, object_name)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def delete(self, object_name: str) -> None:
        self._client.remove_object(
            bucket_name=self._bucket,
            object_name=object_name,
        )

    def list_older(self, prefix: str, cutoff: datetime) -> list[str]:
        """Names under ``prefix`` last written before ``cutoff`` (naive UTC)."""
        return [
            item.object_name
            for item in self._client.list_objects(
                self._bucket, prefix=prefix, recursive=True
            )
            if item.last_modified.replace(tzinfo=None) < cutoff
        ]

    def public_url(self, object_name: str) -> str:
        return f"{self._external_url}/{self._bucket}/{object_name}"


def get_product_storage(request: Request) -> ProductStorage:
    return request.app.state.product_storage
