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
             patch.object(warmup, "build_index", side_effect=build) as mocked, \
             patch.object(retriever, "get_collection") as col:
            warmup.start()
            warmup.start()
            warmup._thread.join(5)
        mocked.assert_called_once()
        col.return_value.query.assert_called_once()  # 준비 끝에 임베딩 모델을 메모리에 올린다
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


class BuildIndexTests(unittest.TestCase):
    """문서가 바뀌지 않았으면 다시 임베딩하지 않는다(서버 시작 준비 시간 단축)."""

    def setUp(self):
        self.docs = sorted(build_index.DATA_DIR.glob("*.md"))
        self.assertTrue(self.docs)
        texts = [build_index._COMMENT.sub("", p.read_text(encoding="utf-8")).strip() for p in self.docs]
        self.stored = {"ids": [p.stem for p in self.docs], "documents": texts,
                       "metadatas": [{"dept": p.stem, "source": p.name} for p in self.docs]}

    def run_build(self, stored):
        with patch.object(build_index, "get_collection") as col:
            col.return_value.get.return_value = stored
            build_index.main()
        return col.return_value

    def test_unchanged_documents_are_not_reembedded(self):
        col = self.run_build(self.stored)
        col.upsert.assert_not_called()
        col.delete.assert_not_called()

    def test_only_changed_and_removed_documents_are_updated(self):
        stored = {k: list(v) for k, v in self.stored.items()}
        stored["documents"][0] = "옛 내용"
        stored["ids"].append("없어진과")
        stored["documents"].append("x")
        stored["metadatas"].append({"dept": "없어진과", "source": "없어진과.md"})
        col = self.run_build(stored)
        self.assertEqual(col.upsert.call_args.kwargs["ids"], [self.docs[0].stem])
        col.delete.assert_called_once_with(ids=["없어진과"])


class WarmingResponseTests(unittest.TestCase):
    """준비 중에는 '정보 부족·방문 상담' 대신 잠시 후 다시 보내 달라고 안내한다."""

    def setUp(self):
        from fastapi.testclient import TestClient
        from backend.agent import graph
        from backend.main import app
        graph._graph = None
        self.addCleanup(setattr, graph, "_graph", None)
        self.addCleanup(retriever.warming.clear)
        patches = [patch("backend.agent.nodes.collect._get_extractor"),
                   patch("backend.agent.nodes.classify._get_classifier", side_effect=AssertionError("준비 중 LLM 호출")),
                   patch("backend.agent.nodes.classify.retrieve", side_effect=AssertionError("준비 중 검색")),
                   patch("backend.agent.nodes.classify.config.LLM_API_KEY", "test-key")]
        extractor = patches[0].start()
        extractor.return_value.invoke.return_value = {"symptoms": [], "enough": True, "follow_up": ""}
        for p in patches[1:]:
            p.start()
        for p in patches:
            self.addCleanup(p.stop)
        self.client = TestClient(app)

    def test_warming_notice_instead_of_consultation(self):
        from backend.agent.nodes import classify
        retriever.warming.set()
        data = self.client.post("/api/chat", json={"message": "무릎이 아파요"}).json()
        self.assertTrue(data["need_more_info"])  # 화면이 '정보 부족' 상자를 띄우지 않고 다시 보내게 한다
        self.assertEqual(data["reply"], classify.WARMING_MESSAGE)
        self.assertEqual(data["departments"], [])
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok", "rag": "warming"})
        retriever.warming.clear()
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok", "rag": "ready"})


if __name__ == "__main__":
    unittest.main()
