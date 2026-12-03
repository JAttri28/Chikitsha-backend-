"""Private medical-report storage abstraction.

Local storage is intended for development only. Azure Blob storage is private
and exposes only short-lived read SAS URLs after application authorization.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from app.core.config import settings


class StorageError(RuntimeError):
    pass


class MedicalReportStorage:
    @property
    def is_cloud(self) -> bool:
        return settings.STORAGE_PROVIDER == "azure_blob"

    def upload(self, *, storage_key: str, payload: bytes, content_type: str) -> None:
        if not self.is_cloud:
            root = self._local_root()
            root.mkdir(parents=True, exist_ok=True)
            (root / storage_key).write_bytes(payload)
            return
        try:
            from azure.storage.blob import ContentSettings

            container = self._blob_service().get_blob_client(
                container=settings.AZURE_STORAGE_CONTAINER,
                blob=storage_key,
            )
            container.upload_blob(
                payload,
                overwrite=False,
                content_settings=ContentSettings(content_type=content_type),
            )
        except Exception as exc:
            raise StorageError("Cloud report upload failed") from exc

    def local_path(self, storage_key: str) -> Path:
        if self.is_cloud:
            raise StorageError("Cloud reports do not have a local path")
        root = self._local_root()
        path = (root / storage_key).resolve()
        if path.parent != root:
            raise StorageError("Invalid report storage key")
        return path

    def signed_download_url(self, storage_key: str) -> str:
        if not self.is_cloud:
            raise StorageError("Signed URLs are available only for cloud storage")
        try:
            from azure.storage.blob import BlobSasPermissions, generate_blob_sas

            account_url = settings.AZURE_STORAGE_ACCOUNT_URL
            configured_key = settings.AZURE_STORAGE_ACCOUNT_KEY
            if (
                not account_url
                or not configured_key
                or not configured_key.get_secret_value()
            ):
                raise StorageError("Azure Blob storage configuration is incomplete")
            account_key = configured_key.get_secret_value()
            account_name = account_url.rstrip("/").split("//", 1)[-1].split(".", 1)[0]
            expires = datetime.now(timezone.utc) + timedelta(
                seconds=settings.STORAGE_SIGNED_URL_TTL_SECONDS
            )
            sas = generate_blob_sas(
                account_name=account_name,
                container_name=settings.AZURE_STORAGE_CONTAINER,
                blob_name=storage_key,
                account_key=account_key,
                permission=BlobSasPermissions(read=True),
                expiry=expires,
            )
            return (
                f"{account_url.rstrip('/')}/{quote(settings.AZURE_STORAGE_CONTAINER)}/"
                f"{quote(storage_key)}?{sas}"
            )
        except StorageError:
            raise
        except Exception as exc:
            raise StorageError("Could not create report download URL") from exc

    def _local_root(self) -> Path:
        return Path(settings.MEDIA_ROOT).resolve()

    def _blob_service(self):
        try:
            from azure.storage.blob import BlobServiceClient

            configured_key = settings.AZURE_STORAGE_ACCOUNT_KEY
            if (
                not settings.AZURE_STORAGE_ACCOUNT_URL
                or not configured_key
                or not configured_key.get_secret_value()
            ):
                raise StorageError("Azure Blob storage configuration is incomplete")
            return BlobServiceClient(
                account_url=settings.AZURE_STORAGE_ACCOUNT_URL,
                credential=configured_key.get_secret_value(),
            )
        except StorageError:
            raise
        except Exception as exc:
            raise StorageError("Azure Blob storage dependency is unavailable") from exc


medical_report_storage = MedicalReportStorage()
