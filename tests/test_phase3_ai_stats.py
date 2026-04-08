import os
import tempfile
import unittest
from pathlib import Path

from app.services.ai_categorizer import AICategorizer
from app.services.ai_service import AIService
from app.services.processor import Sortify


class FakeAIService(AIService):

    def suggest_path(self, file_path: str):
        if file_path.endswith(".unknown"):
            return "Documents/Receipts"
        return "Development/Code"


class TestPhase3AIStats(unittest.TestCase):

    def setUp(self):
        self._old_database_url = os.environ.get("DATABASE_URL")
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.db_path = self.tmp_path / "test_phase3.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{self.db_path}"

    def tearDown(self):
        if self._old_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = self._old_database_url
        self._tmp.cleanup()

    def test_ai_categorizer_refine_stats(self):
        categorizer = AICategorizer(ai_service=FakeAIService())
        inputs = [
            {
                "file_id": 1,
                "path": "/tmp/a.unknown",
                "category": "Other",
                "confidence": 0.0,
                "primary_rule": None,
            },
            {
                "file_id": 2,
                "path": "/tmp/b.py",
                "category": "Development",
                "confidence": 0.95,
                "primary_rule": "source_code",
            },
        ]

        refined, stats = categorizer.refine_results_with_stats(
            inputs, min_confidence_for_ai=0.75)

        self.assertEqual(len(refined), 2)
        self.assertEqual(stats["total_results"], 2)
        self.assertEqual(stats["ai_checked"], 1)
        self.assertGreaterEqual(stats["ai_overrides"], 1)

    def test_processor_ai_stats_exposed(self):
        work_dir = self.tmp_path / "input"
        out_dir = self.tmp_path / "output"
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        # Unknown extension ensures low confidence and triggers AI refinement.
        (work_dir / "receipt.unknown").write_text("paid", encoding="utf-8")
        (work_dir / "app.py").write_text("print('ok')", encoding="utf-8")

        sortify = Sortify(inp_dir=str(work_dir), out_dir=str(out_dir))
        sortify.ai = FakeAIService()

        scan = sortify.scan_files_enhanced(target_path=str(work_dir),
                                           include_hidden=True)
        self.assertEqual(scan["status"], "success")

        categorize = sortify.categorize_files(
            target_path=str(work_dir),
            ai_assist=True,
            ai_min_confidence=0.75,
        )
        self.assertEqual(categorize["status"], "success")

        ai_stats = sortify.get_ai_assist_statistics()
        self.assertTrue(ai_stats["enabled"])
        self.assertEqual(ai_stats["threshold"], 0.75)
        self.assertGreaterEqual(ai_stats["total_results"], 1)
        self.assertGreaterEqual(ai_stats["ai_checked"], 1)


if __name__ == "__main__":
    unittest.main()
