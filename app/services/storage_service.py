import logging
import re
import uuid
import boto3
from botocore.config import Config as BotocoreConfig
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_MIME_TYPES = ("image/jpeg", "image/png", "image/webp")
ALLOWED_SCAN_MIME_TYPES = ("image/jpeg", "image/png", "image/webp", "application/pdf")
MIME_TO_EXT = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "application/pdf": "pdf",
}


class StorageServiceError(Exception):
    def __init__(self, message: str, code: str = "STORAGE_ERROR", status_code: int = 502, errors=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.errors = errors


class StorageService:
    @staticmethod
    def normalize_mime_type(mime_type: str) -> str:
        normalized = (mime_type or "").strip().lower()
        return "image/jpeg" if normalized == "image/jpg" else normalized

    @staticmethod
    def is_configured(config: dict) -> bool:
        required = ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME")
        return all(bool(str(config.get(key) or "").strip()) for key in required)

    @classmethod
    def _client(cls, config: dict):
        if not cls.is_configured(config):
            raise StorageServiceError("Object storage is not configured", "SERVICE_UNAVAILABLE", 503)

        return boto3.client(
            "s3",
            endpoint_url=str(config["R2_ENDPOINT_URL"]).strip().rstrip("/"),
            aws_access_key_id=str(config["R2_ACCESS_KEY_ID"]).strip(),
            aws_secret_access_key=str(config["R2_SECRET_ACCESS_KEY"]).strip(),
            region_name=str(config.get("R2_REGION") or "auto").strip() or "auto",
            config=BotocoreConfig(signature_version="s3v4"),
        )

    @classmethod
    def build_scan_object_key(cls, user_id: str, subject_id: int, scan_id: int, mime_type: str) -> str:
        normalized_mime = cls.normalize_mime_type(mime_type)
        ext = MIME_TO_EXT.get(normalized_mime)
        if not ext:
            raise StorageServiceError("Unsupported scan mime_type", "VALIDATION_ERROR", 422)

        safe_user = re.sub(r"[^a-zA-Z0-9_-]+", "_", (user_id or "").replace("..", "_").replace("/", "_")).strip("_") or "user"
        return f"users/{safe_user}/subjects/{subject_id}/scans/{scan_id}_{uuid.uuid4().hex[:12]}.{ext}"

    @classmethod
    def generate_presigned_upload_url(
        cls,
        config: dict,
        object_key: str,
        content_type: str,
        expires_in: int | None = None,
    ) -> tuple[str, int]:
        client = cls._client(config)
        bucket = str(config["R2_BUCKET_NAME"]).strip()
        ttl = int(expires_in if expires_in is not None else config.get("R2_PRESIGN_UPLOAD_EXPIRES_SECONDS", 300))
        try:
            url = client.generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": bucket,
                    "Key": object_key,
                    "ContentType": content_type,
                },
                ExpiresIn=ttl,
            )
        except (ClientError, BotoCoreError) as exc:
            logger.warning("Failed to generate presigned upload URL: %s", type(exc).__name__)
            raise StorageServiceError("Failed to prepare upload URL", "STORAGE_ERROR", 502) from exc
        return url, ttl

    @classmethod
    def generate_presigned_download_url(
        cls,
        config: dict,
        object_key: str,
        expires_in: int | None = None,
    ) -> str:
        client = cls._client(config)
        bucket = str(config["R2_BUCKET_NAME"]).strip()
        ttl = int(expires_in if expires_in is not None else config.get("R2_PRESIGN_DOWNLOAD_EXPIRES_SECONDS", 900))
        try:
            return client.generate_presigned_url(
                "get_object",
                Params={"Bucket": bucket, "Key": object_key},
                ExpiresIn=ttl,
            )
        except (ClientError, BotoCoreError) as exc:
            logger.warning("Failed to generate presigned download URL: %s", type(exc).__name__)
            raise StorageServiceError("Failed to prepare download URL", "STORAGE_ERROR", 502) from exc

    @classmethod
    def head_object(cls, config: dict, object_key: str) -> dict:
        client = cls._client(config)
        bucket = str(config["R2_BUCKET_NAME"]).strip()
        try:
            resp = client.head_object(Bucket=bucket, Key=object_key)
        except ClientError as exc:
            err_code = str(exc.response.get("Error", {}).get("Code") or "")
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if err_code in ("404", "NoSuchKey", "NotFound") or status == 404:
                raise StorageServiceError(
                    "Document file has not been uploaded to storage",
                    "FILE_NOT_UPLOADED",
                    400,
                ) from exc
            logger.warning("R2 head_object failed (%s)", err_code or type(exc).__name__)
            raise StorageServiceError("Object storage request failed", "STORAGE_ERROR", 502) from exc
        except BotoCoreError as exc:
            logger.warning("R2 head_object failed: %s", type(exc).__name__)
            raise StorageServiceError("Object storage request failed", "STORAGE_ERROR", 502) from exc

        return {
            "content_length": int(resp.get("ContentLength", 0)),
            "content_type": str(resp.get("ContentType") or ""),
        }

    @classmethod
    def delete_objects(cls, config: dict, object_keys: list[str]) -> set[str]:
        """Return keys that still need deletion, including partial S3 failures."""
        keys = [k for k in object_keys if k and k != "pending"]
        if not keys or not cls.is_configured(config):
            return set(keys)
        failed = set()

        client = cls._client(config)
        bucket = str(config["R2_BUCKET_NAME"]).strip()
        for idx in range(0, len(keys), 1000):
            chunk = keys[idx : idx + 1000]
            try:
                result = client.delete_objects(
                    Bucket=bucket,
                    Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True},
                )
                for error in result.get("Errors", []):
                    if error.get("Key") not in chunk:
                        failed.update(chunk)
                    else:
                        failed.add(error["Key"])
            except (ClientError, BotoCoreError) as exc:
                logger.warning("R2 delete_objects failed: %s", type(exc).__name__)
                failed.update(chunk)
        return failed
