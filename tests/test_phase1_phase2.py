import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.core.database import Database
from app.services.processor import Sortify


class TestPhase1Phase2(unittest.TestCase):

    def setUp(self):
        self._old_database_url = os.environ.get("DATABASE_URL")
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.db_path = self.tmp_path / "test_sortify.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{self.db_path}"

    def tearDown(self):
        if self._old_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = self._old_database_url
        self._tmp.cleanup()

    def test_scan_and_categorize_and_serialization(self):
        work_dir = self.tmp_path / "input"
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "main.py").write_text("print('ok')\n", encoding="utf-8")
        (work_dir / "notes.md").write_text("notes\n", encoding="utf-8")
        (work_dir / "doc.pdf").write_bytes(b"%PDF-1.4")

        sortify = Sortify(inp_dir=str(work_dir),
                          out_dir=str(self.tmp_path / "out"))

        scan = sortify.scan_files_enhanced(target_path=str(work_dir),
                                           include_hidden=True)
        self.assertEqual(scan["status"], "success")
        self.assertGreaterEqual(int(scan["total_files"]), 3)

        categorize = sortify.categorize_files(target_path=str(work_dir),
                                              ai_assist=False)
        self.assertEqual(categorize["status"], "success")
        self.assertGreaterEqual(int(categorize["total"]), 3)

        py_files = sortify.get_files_by_type("py", 10)
        self.assertTrue(py_files)
        self.assertIsInstance(py_files[0], dict)
        self.assertIn("path", py_files[0])
        self.assertIn("file_hash", py_files[0])

    def test_schema_compatibility_upgrade_report(self):
        # Create legacy schema manually (without Phase 1/2 columns)
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT UNIQUE NOT NULL,
                last_modified REAL NOT NULL,
                status TEXT DEFAULT 'PENDING',
                error_message TEXT,
                processed_at TIMESTAMP
            )
            """)
        conn.commit()
        conn.close()

        db = Database(db_url=f"sqlite:///{self.db_path}")
        report = db.get_schema_upgrade_report()

        self.assertTrue(report["compatibility_mode"])
        self.assertIn("files.file_hash", report["upgrades_applied"])
        self.assertIn("ix_files_file_hash", report["indexes_ensured"])

    def test_detect_duplicates_nested_folder(self):
        work_dir = self.tmp_path / "input"
        nested = work_dir / "nested"
        nested.mkdir(parents=True, exist_ok=True)

        content = "same-content-for-duplicate-test\n"
        (work_dir / "first.txt").write_text(content, encoding="utf-8")
        (nested / "second.txt").write_text(content, encoding="utf-8")
        (nested / "third.txt").write_text("different", encoding="utf-8")

        sortify = Sortify(inp_dir=str(work_dir),
                          out_dir=str(self.tmp_path / "out"))

        result = sortify.detect_duplicate_files(str(work_dir),
                                                include_hidden=True)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["duplicate_groups_count"], 1)
        self.assertEqual(result["duplicate_files_count"], 1)
        self.assertGreaterEqual(result["total_files_scanned"], 3)

        group = result["groups"][0]
        all_paths = {item["path"] for item in group["all_files"]}

        self.assertEqual(group["total_files"], 2)
        self.assertEqual(len(group["duplicates"]), 1)
        self.assertIn(str(work_dir / "first.txt"), all_paths)
        self.assertIn(str(nested / "second.txt"), all_paths)
        self.assertEqual(group["original"]["path"], min(all_paths))


if __name__ == "__main__":
    unittest.main()
