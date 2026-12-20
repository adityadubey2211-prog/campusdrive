import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import settings
from app.database import get_connection, init_db
from app.models import FileUpdateRequest
from app.routes.files import list_files, update_file


class FileSharingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.database_path = patch.object(
            settings,
            "DATABASE_PATH",
            str(Path(self.temp_dir.name) / "sharing-test.db"),
        )
        self.database_path.start()
        self.addCleanup(self.database_path.stop)
        init_db()

        self.user = {
            "id": "member-1",
            "full_name": "Test Member",
            "organization_id": "org-1",
            "role": "member",
        }
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO organizations (id, name, slug, storage_limit_bytes, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                ("org-1", "Test Organization", "test-org", 1024, "2026-01-01T00:00:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO users (
                    id, full_name, email, password_hash, role, organization_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "member-1",
                    "Test Member",
                    "member@example.test",
                    "unused",
                    "member",
                    "org-1",
                    "2026-01-01T00:00:00+00:00",
                ),
            )
            conn.execute(
                """
                INSERT INTO files (
                    id, name, content_type, file_category, size_bytes, storage_key,
                    storage_provider, organization_id, folder_id, uploaded_by,
                    uploaded_by_name, is_shared, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "file-1",
                    "notes.pdf",
                    "application/pdf",
                    "pdf",
                    8,
                    "org-1/notes.pdf",
                    "local",
                    "org-1",
                    None,
                    "member-1",
                    "Test Member",
                    0,
                    "2026-01-01T00:00:00+00:00",
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def test_share_and_unshare_updates_shared_file_listing(self):
        shared_file = asyncio.run(
            update_file("file-1", FileUpdateRequest(is_shared=True), self.user)
        )
        self.assertTrue(shared_file.is_shared)

        shared_files = asyncio.run(
            list_files(
                search=None,
                category=None,
                folder_id=None,
                shared=True,
                limit=200,
                current_user=self.user,
            )
        )
        self.assertEqual([file.id for file in shared_files], ["file-1"])

        private_file = asyncio.run(
            update_file("file-1", FileUpdateRequest(is_shared=False), self.user)
        )
        self.assertFalse(private_file.is_shared)
        shared_files = asyncio.run(
            list_files(
                search=None,
                category=None,
                folder_id=None,
                shared=True,
                limit=200,
                current_user=self.user,
            )
        )
        self.assertEqual(shared_files, [])


if __name__ == "__main__":
    unittest.main()
