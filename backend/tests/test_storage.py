import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app import storage


class CloudflareR2StorageTests(unittest.TestCase):
    def setUp(self):
        self.settings = patch.multiple(
            storage.settings,
            STORAGE_PROVIDER="r2",
            R2_ACCOUNT_ID="account-id",
            R2_ACCESS_KEY_ID="access-key",
            R2_SECRET_ACCESS_KEY="secret-key",
            R2_BUCKET="campusdrive-files",
        )
        self.settings.start()
        self.addCleanup(self.settings.stop)

    @patch("app.storage.boto3.client")
    def test_upload_download_and_delete_use_r2_bucket(self, create_client):
        client = Mock()
        client.generate_presigned_url.return_value = "https://r2.example/download"
        create_client.return_value = client

        storage_key, provider = storage.upload_file_bytes(
            content=b"document",
            filename="notes.pdf",
            content_type="application/pdf",
            organization_id="org-123",
        )

        self.assertEqual(provider, "r2")
        self.assertTrue(storage_key.startswith("campusdrive/org-123/"))
        self.assertTrue(storage_key.endswith(".pdf"))
        client.put_object.assert_called_once_with(
            Bucket="campusdrive-files",
            Key=storage_key,
            Body=b"document",
            ContentType="application/pdf",
        )

        download_url = storage.get_download_url(storage_key, provider, "notes.pdf")
        self.assertEqual(download_url, "https://r2.example/download")
        client.generate_presigned_url.assert_called_once_with(
            "get_object",
            Params={
                "Bucket": "campusdrive-files",
                "Key": storage_key,
                "ResponseContentDisposition": 'attachment; filename="notes.pdf"',
            },
            ExpiresIn=300,
        )

        storage.delete_stored_file(storage_key, provider)
        client.delete_object.assert_called_once_with(
            Bucket="campusdrive-files",
            Key=storage_key,
        )

        create_client.assert_called_with(
            "s3",
            endpoint_url="https://account-id.r2.cloudflarestorage.com",
            aws_access_key_id="access-key",
            aws_secret_access_key="secret-key",
            region_name="auto",
            config=unittest.mock.ANY,
        )

    def test_r2_requires_all_credentials(self):
        with patch.object(storage.settings, "R2_BUCKET", ""):
            with self.assertRaises(HTTPException) as raised:
                storage._get_r2_client()

        self.assertEqual(raised.exception.status_code, 500)
        self.assertIn("Cloudflare R2", raised.exception.detail)


if __name__ == "__main__":
    unittest.main()
