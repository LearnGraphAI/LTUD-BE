from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError
import pytest

from app.services.storage_service import StorageService, StorageServiceError


R2_TEST_CONFIG = {
    "R2_ENDPOINT_URL": "https://acct123.r2.cloudflarestorage.com",
    "R2_ACCESS_KEY_ID": "test-access-key",
    "R2_SECRET_ACCESS_KEY": "test-secret-key",
    "R2_BUCKET_NAME": "learngraph-test",
    "R2_REGION": "auto",
    "R2_PRESIGN_UPLOAD_EXPIRES_SECONDS": 300,
    "R2_PRESIGN_DOWNLOAD_EXPIRES_SECONDS": 900,
}


def test_is_configured_and_normalize_mime_type():
    assert StorageService.is_configured(R2_TEST_CONFIG) is True
    assert StorageService.is_configured({"R2_ENDPOINT_URL": "https://x"}) is False
    assert StorageService.normalize_mime_type(" image/jpg ") == "image/jpeg"
    assert StorageService.normalize_mime_type("APPLICATION/PDF") == "application/pdf"


def test_build_scan_object_key_sanitizes_user_and_uses_mime_extension():
    key = StorageService.build_scan_object_key("../user/1", 7, 12, "application/pdf")
    assert key.startswith("users/user_1/subjects/7/scans/12_")
    assert key.endswith(".pdf")


def test_generate_presigned_upload_and_download_urls():
    mock_client = MagicMock()
    mock_client.generate_presigned_url.side_effect = [
        "https://acct123.r2.cloudflarestorage.com/put-signed",
        "https://acct123.r2.cloudflarestorage.com/get-signed",
    ]

    with patch("app.services.storage_service.boto3.client", return_value=mock_client) as mock_boto:
        put_url, ttl = StorageService.generate_presigned_upload_url(
            R2_TEST_CONFIG, "users/u1/subjects/1/scans/1_abc.png", "image/png"
        )
        get_url = StorageService.generate_presigned_download_url(
            R2_TEST_CONFIG, "users/u1/subjects/1/scans/1_abc.png"
        )

    assert put_url.endswith("/put-signed")
    assert ttl == 300
    assert get_url.endswith("/get-signed")
    assert mock_boto.call_args.kwargs["region_name"] == "auto"
    assert mock_boto.call_args.kwargs["config"].signature_version == "s3v4"


def test_head_object_ok_and_404_mapping():
    mock_client = MagicMock()
    mock_client.head_object.return_value = {"ContentLength": 12345, "ContentType": "image/png"}

    with patch("app.services.storage_service.boto3.client", return_value=mock_client):
        meta = StorageService.head_object(R2_TEST_CONFIG, "users/u1/subjects/1/scans/1_abc.png")
    assert meta == {"content_length": 12345, "content_type": "image/png"}

    not_found = ClientError(
        {"Error": {"Code": "404", "Message": "Not Found"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        "HeadObject",
    )
    mock_client.head_object.side_effect = not_found
    with patch("app.services.storage_service.boto3.client", return_value=mock_client):
        with pytest.raises(StorageServiceError) as exc_info:
            StorageService.head_object(R2_TEST_CONFIG, "users/u1/subjects/1/scans/missing.png")
    assert exc_info.value.code == "FILE_NOT_UPLOADED"
    assert exc_info.value.status_code == 400


def test_delete_objects_filters_empty_and_calls_s3():
    mock_client = MagicMock()
    with patch("app.services.storage_service.boto3.client", return_value=mock_client):
        StorageService.delete_objects(R2_TEST_CONFIG, ["", "pending", "users/u1/a.png", "users/u1/b.pdf"])

    mock_client.delete_objects.assert_called_once_with(
        Bucket="learngraph-test",
        Delete={"Objects": [{"Key": "users/u1/a.png"}, {"Key": "users/u1/b.pdf"}], "Quiet": True},
    )


def test_delete_objects_returns_only_failed_keys_on_partial_success():
    with patch.object(StorageService, "_client") as client:
        client.return_value.delete_objects.return_value = {"Errors": [{"Key": "b", "Code": "AccessDenied"}]}
        assert StorageService.delete_objects(R2_TEST_CONFIG, ["a", "b"]) == {"b"}
    assert StorageService.delete_objects({}, ["a", "b"]) == {"a", "b"}
