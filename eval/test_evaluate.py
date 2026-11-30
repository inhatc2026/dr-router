"""평가셋 무결성과 반복 집계 검사. 실제 LLM은 호출하지 않는다."""
import csv
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from eval import evaluate


class EvaluationTests(unittest.TestCase):
    def test_dataset_has_distinct_valid_document_backed_cases(self):
        with evaluate.TESTSET.open(encoding="utf-8-sig") as source:
            rows = list(csv.DictReader(source))
        self.assertGreaterEqual(len(rows), 20)
        self.assertEqual(len({r["symptom"] for r in rows}), len(rows))
        docs = Path(__file__).resolve().parents[1] / "data/departments"
        for row in rows:
            with self.subTest(row=row):
                self.assertTrue(0 < len(row["symptom"].strip()) <= 500)
                self.assertTrue((docs / (row["answer_dept"] + ".md")).is_file())

    def test_repeats_include_empty_and_failed_calls_in_accuracy_and_time(self):
        rows = [{"symptom": "무릎이 시큰거려요", "answer_dept": "정형외과"},
                {"symptom": "이가 시려요", "answer_dept": "치과"}]
        with patch.object(evaluate, "top_k_departments", side_effect=[["정형외과"], [], TimeoutError("secret"), ["치과"]]), \
                patch.object(evaluate.time, "perf_counter", side_effect=[0, 1, 1, 3, 3, 9, 9, 12]), \
                redirect_stdout(StringIO()):
            report = evaluate.evaluate_rows(rows, repeat=2)
        self.assertEqual((report["total"], report["hits"], report["accuracy"]), (4, 2, .5))
        self.assertEqual((report["empty_count"], report["error_count"]), (2, 1))
        self.assertEqual((report["median_seconds"], report["max_seconds"], report["over_5_seconds"]), (2.5, 6, 1))
        self.assertEqual([r["run"] for r in report["records"]], [1, 1, 2, 2])
        self.assertNotIn("secret", str(report))


if __name__ == "__main__":
    unittest.main()
