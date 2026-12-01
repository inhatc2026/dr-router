"""RAG 준비·검색 검사 (모델·네트워크 불필요)"""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.rag import build_index, retriever, warmup


class WarmupTests(unittest.TestCase):
    def setUp(self):
        warmup._thread = None
        self.addCleanup(setattr, warmup, "_thread", None)
        self.addCleanup(retriever.warming.clear)

    def test_disabled_by_env(self):
        with patch.dict(os.environ, {"RAG_WARMUP": "0"}), patch.object(warmup, "build_index") as build:
            warmup.start()
        build.assert_not_called()

    def test_runs_once_and_skips_search_while_warming(self):
        def build():
            with patch.object(retriever, "get_collection") as col:
                self.assertEqual(retriever.retrieve("이가 시려요"), [])
                col.assert_not_called()

        with patch.dict(os.environ, {"RAG_WARMUP": "1"}), \
             patch.object(warmup, "build_index", side_effect=build) as mocked:
            warmup.start()
            warmup.start()
            warmup._thread.join(5)
        mocked.assert_called_once()
        self.assertFalse(retriever.warming.is_set())

    def test_failure_releases_search(self):
        with patch.dict(os.environ, {"RAG_WARMUP": "1"}), \
             patch.object(warmup, "build_index", side_effect=OSError("offline")):
            warmup.start()
            warmup._thread.join(5)
        self.assertFalse(retriever.warming.is_set())

    def test_build_index_fails_without_documents(self):
        with patch.object(build_index, "DATA_DIR", Path("없는/경로")), \
             patch.object(build_index, "get_collection") as col:
            with self.assertRaises(FileNotFoundError):
                build_index.main()
        col.assert_not_called()


if __name__ == "__main__":
    unittest.main()
