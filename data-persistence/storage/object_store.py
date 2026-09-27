from __future__ import annotations

import io
import os
from pathlib import Path


class ObjectStore:
    def put_bytes(self, key: str, content: bytes, content_type: str = "application/octet-stream") -> str:
        raise NotImplementedError

    def get_bytes(self, key: str) -> bytes:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError


class FileObjectStore(ObjectStore):
    """Development fallback with the same key contract as S3."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        candidate = (self.root / key.lstrip("/")).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError("object key escapes storage root")
        return candidate

    def put_bytes(self, key: str, content: bytes, content_type: str = "application/octet-stream") -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return key

    def get_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.exists():
            path.unlink()


class MinioObjectStore(ObjectStore):
    def __init__(self, endpoint: str, access_key: str, secret_key: str, bucket: str, secure: bool = False):
        from minio import Minio

        self.bucket = bucket
        self.client = Minio(endpoint, access_key=access_key, secret_key=secret_key, secure=secure)
        if not self.client.bucket_exists(bucket):
            self.client.make_bucket(bucket)

    def put_bytes(self, key: str, content: bytes, content_type: str = "application/octet-stream") -> str:
        self.client.put_object(self.bucket, key, io.BytesIO(content), len(content), content_type=content_type)
        return key

    def get_bytes(self, key: str) -> bytes:
        response = self.client.get_object(self.bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def delete(self, key: str) -> None:
        self.client.remove_object(self.bucket, key)


def get_object_store() -> ObjectStore:
    backend = os.getenv("OBJECT_STORAGE_BACKEND", "filesystem").strip().lower()
    if backend in {"s3", "minio"}:
        return MinioObjectStore(
            os.getenv("OBJECT_STORAGE_ENDPOINT", "object-store:9000"),
            os.environ["OBJECT_STORAGE_ACCESS_KEY"],
            os.environ["OBJECT_STORAGE_SECRET_KEY"],
            os.getenv("OBJECT_STORAGE_BUCKET", "bank-agent"),
            os.getenv("OBJECT_STORAGE_SECURE", "false").lower() == "true",
        )
    root = os.getenv("OBJECT_STORAGE_PATH", str(Path(__file__).resolve().parent.parent / "data" / "objects"))
    return FileObjectStore(root)
