from __future__ import annotations

import datetime
import hashlib
import logging
import hmac
import time
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings


logger = logging.getLogger("nirmaan.blobs")


class BlobStore(Protocol):
    def save(self, key: str, data: bytes, mime_type: str = "application/octet-stream") -> str: ...
    def get(self, key: str) -> tuple[bytes, str] | None: ...
    def get_path(self, key: str) -> Path | None: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> bool: ...
    def signed_url(self, key: str, expires_in_s: int = 3600) -> str: ...
    def signed_upload_url(self, key: str, mime_type: str = "video/webm", expires_in_s: int = 900) -> str: ...


class LocalBlobStore:
    """Local disk-backed blob store with HMAC-SHA256 signed access URLs."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root_dir = Path(settings.data_dir) / "blobs"
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.secret = settings.signing_secret.encode("utf-8")

    def _file_path(self, key: str) -> Path:
        clean_key = Path(key).name if "/" not in key and "\\" not in key else key.replace("\\", "/").strip("/")
        return self.root_dir / clean_key

    def save(self, key: str, data: bytes, mime_type: str = "application/octet-stream") -> str:
        target = self._file_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

        meta_file = target.with_suffix(target.suffix + ".mime")
        meta_file.write_text(mime_type, encoding="utf-8")
        return key

    def get(self, key: str) -> tuple[bytes, str] | None:
        target = self._file_path(key)
        if not target.is_file():
            return None
        data = target.read_bytes()
        meta_file = target.with_suffix(target.suffix + ".mime")
        mime = meta_file.read_text(encoding="utf-8") if meta_file.is_file() else "application/octet-stream"
        return data, mime

    def get_path(self, key: str) -> Path | None:
        target = self._file_path(key)
        return target if target.is_file() else None

    def exists(self, key: str) -> bool:
        return self._file_path(key).is_file()

    def delete(self, key: str) -> bool:
        target = self._file_path(key)
        meta_file = target.with_suffix(target.suffix + ".mime")
        deleted = False
        if target.is_file():
            target.unlink()
            deleted = True
        if meta_file.is_file():
            meta_file.unlink()
        return deleted

    def sign_key(self, key: str, expires_at: int) -> str:
        msg = f"{key}:{expires_at}".encode("utf-8")
        return hmac.new(self.secret, msg, hashlib.sha256).hexdigest()

    def verify_signature(self, key: str, expires_at: int, sig: str) -> bool:
        if time.time() > expires_at:
            return False
        expected = self.sign_key(key, expires_at)
        return hmac.compare_digest(expected, sig)

    def signed_url(self, key: str, expires_in_s: int = 3600) -> str:
        exp = int(time.time() + expires_in_s)
        sig = self.sign_key(key, exp)
        base = self.settings.public_base_url.rstrip("/")
        return f"{base}/api/blobs/{key}?exp={exp}&sig={sig}"

    def signed_upload_url(self, key: str, mime_type: str = "video/webm", expires_in_s: int = 900) -> str:
        base = self.settings.public_base_url.rstrip("/")
        return f"{base}/api/blobs/{key}"


class GCSBlobStore:
    """Google Cloud Storage blob store with IAM signBlob V4 signed GET and PUT URLs."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.bucket_name = settings.gcs_bucket
        self._client = None

    def _get_bucket(self):
        if self._client is None:
            from google.cloud import storage

            self._client = storage.Client(project=self.settings.gcp_project)
        return self._client.bucket(self.bucket_name)

    def _clean_key(self, key: str) -> str:
        prefix = f"gs://{self.bucket_name}/"
        return key[len(prefix):] if key.startswith(prefix) else key.lstrip("/")

    def gcs_uri(self, key: str) -> str:
        """The gs:// address of an object, so Vertex AI reads the video straight from the bucket."""
        return f"gs://{self.bucket_name}/{self._clean_key(key)}"

    def save(self, key: str, data: bytes, mime_type: str = "application/octet-stream") -> str:
        clean_key = self._clean_key(key)
        bucket = self._get_bucket()
        blob = bucket.blob(clean_key)
        blob.upload_from_string(data, content_type=mime_type)
        return clean_key

    def get(self, key: str) -> tuple[bytes, str] | None:
        bucket = self._get_bucket()
        clean_key = self._clean_key(key)
        blob = bucket.get_blob(clean_key)
        if not blob:
            return None
        return blob.download_as_bytes(), blob.content_type or "application/octet-stream"

    def get_path(self, key: str) -> Path | None:
        return None

    def exists(self, key: str) -> bool:
        bucket = self._get_bucket()
        clean_key = self._clean_key(key)
        blob = bucket.blob(clean_key)
        return blob.exists()

    def delete(self, key: str) -> bool:
        bucket = self._get_bucket()
        clean_key = self._clean_key(key)
        blob = bucket.get_blob(clean_key)
        if blob:
            blob.delete()
            return True
        return False

    def _sign_v4(
        self,
        key: str,
        method: str = "GET",
        expires_in_s: int = 3600,
        content_type: str | None = None,
    ) -> str:
        clean_key = self._clean_key(key)
        bucket = self._get_bucket()
        blob = bucket.blob(clean_key)

        import google.auth
        from google.auth.transport import requests as google_requests

        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if not creds.valid or not creds.token:
            creds.refresh(google_requests.Request())

        sa_email = getattr(creds, "service_account_email", None)
        if not sa_email or sa_email == "default":
            sa_email = f"nirmaan-run@{self.settings.gcp_project}.iam.gserviceaccount.com"

        kwargs: dict[str, Any] = {
            "version": "v4",
            "expiration": datetime.timedelta(seconds=int(expires_in_s)),
            "method": method,
            "service_account_email": sa_email,
            "access_token": creds.token,
        }
        if content_type:
            kwargs["content_type"] = content_type

        return blob.generate_signed_url(**kwargs)

    def sign_key(self, key: str, expires_at: int) -> str:
        msg = f"{key}:{expires_at}".encode("utf-8")
        return hmac.new(self.settings.signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def verify_signature(self, key: str, expires_at: int, sig: str) -> bool:
        if time.time() > expires_at:
            return False
        return hmac.compare_digest(self.sign_key(key, expires_at), sig)

    def signed_url(self, key: str, expires_in_s: int = 3600) -> str:
        try:
            return self._sign_v4(key, method="GET", expires_in_s=expires_in_s)
        except Exception as ex:
            # Without IAM signBlob (a laptop instead of Cloud Run), serve through the app with our own signed link.
            logger.info("GCS signing unavailable (%s), using an app proxied link", ex.__class__.__name__)
            exp = int(time.time() + expires_in_s)
            return f"/api/blobs/{self._clean_key(key)}?exp={exp}&sig={self.sign_key(self._clean_key(key), exp)}"

    def signed_upload_url(self, key: str, mime_type: str = "video/webm", expires_in_s: int = 900) -> str:
        return self._sign_v4(key, method="PUT", expires_in_s=expires_in_s, content_type=mime_type)


def make_blob_store(settings: Settings) -> BlobStore:
    """Factory to create appropriate BlobStore based on settings."""
    if settings.backend == "gcp":
        return GCSBlobStore(settings)
    return LocalBlobStore(settings)
