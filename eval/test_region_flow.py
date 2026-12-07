"""지역 입력 흐름 검사 (소유자: 최건): 옛 행정구역 이름, 지역 자동완성 API, 채팅 지역 확인.
합성 SQLite만 쓰고 외부 API·LLM은 부르지 않는다.
    python -X utf8 -m unittest eval.test_region_flow -v
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.agent import graph
from backend.main import app
from backend.tools import hospital_db

# 2026 개편 뒤의 새 이름만 담은 DB (공공데이터와 같은 상태)
NEW_NAMES = [
    ("병원", "dg1", "대구 동구 의원", "대구광역시 동구 동대구로 1", 35.88, 128.63),
    ("병원", "dg2", "대구 동구 의원2", "대구광역시 동구 동대구로 2", 35.881, 128.631),
    ("병원", "dg3", "대구 동구 의원3", "대구광역시 동구 동대구로 3", 35.882, 128.632),
    ("병원", "dj1", "대전 동구 의원", "대전광역시 동구 대전로 1", 36.33, 127.43),
    ("병원", "dj2", "대전 동구 의원2", "대전광역시 동구 대전로 2", 36.331, 127.431),
    ("병원", "jm1", "제물포 의원", "인천광역시 제물포구 송현로 1", 37.47, 126.64),
    ("약국", "jm2", "제물포 약국", "인천광역시 제물포구 송현로 2", 37.471, 126.641),
    ("응급실", "jm3", "제물포 응급실", "인천광역시 제물포구 송현로 3", 37.472, 126.642),
    ("병원", "yj1", "영종 의원", "인천광역시 영종구 운서동 1", 37.49, 126.49),
    ("병원", "gj1", "광주 동구 의원", "전남광주통합특별시 동구 충장로 1", 35.14, 126.92),
    ("병원", "sc1", "순천 의원", "전남광주통합특별시 순천시 중앙로 1", 34.95, 127.49),
]
# 옛 이름이 남아 있는 DB (이전 분기 데이터·기존 테스트 DB)
OLD_NAMES = [("병원", "ic1", "인천 중구 의원", "인천광역시 중구 신포로 1", 37.47, 126.62)]


def make_db(path, rows):
    with closing(sqlite3.connect(path)) as con:
        con.executescript(hospital_db.SCHEMA)
        con.execute("INSERT INTO meta VALUES ('schema_version', ?)", (hospital_db.SCHEMA_VERSION,))
        con.executemany("INSERT INTO place (kind,id,name,addr,phone,lat,lng) VALUES (?,?,?,?,'032-000-0000',?,?)", rows)
        con.commit()


class _DbTest(unittest.TestCase):
    ROWS = NEW_NAMES

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = str(Path(tmp.name) / "regions.sqlite")
        make_db(path, self.ROWS)
        p = patch.object(hospital_db, "DB_PATH", path)
        p.start()
        self.addCleanup(p.stop)
        hospital_db._region_cache.clear()
        self.addCleanup(hospital_db._region_cache.clear)


class LegacyRegionNameTests(_DbTest):
    """2026 행정구역 개편 전 이름으로 찾아도 새 이름으로 안내한다."""

    def resolve(self, text, near=None):
        return hospital_db.resolve_region(text, near)

    def test_incheon_donggu_becomes_jemulpo(self):
        for text in ("인천 동구", "인천광역시 동구"):
            r = self.resolve(text)
            self.assertEqual((r["status"], r["name"], r["note"]), ("ok", "인천광역시 제물포구", "옛 인천 동구"), text)

    def test_split_district_asks_between_new_ones(self):
        r = self.resolve("인천 중구")
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual({c["name"] for c in r["candidates"]}, {"인천광역시 제물포구", "인천광역시 영종구"})
        self.assertTrue(all("옛 인천 중구" in c["label"] for c in r["candidates"]))

    def test_bare_district_includes_old_incheon_name(self):
        labels = [c["label"] for c in self.resolve("동구")["candidates"]]
        self.assertIn("대구광역시 동구", labels)
        self.assertIn("인천광역시 제물포구 (옛 인천 동구)", labels)
        self.assertIn("전남광주통합특별시 동구 (옛 광주광역시 동구)", labels)
        self.assertEqual(labels[0], "대구광역시 동구")  # GPS가 없으면 병원 많은 순

    def test_gps_puts_nearest_candidate_first(self):
        r = self.resolve("동구", near=(37.47, 126.63))
        self.assertEqual(r["candidates"][0]["name"], "인천광역시 제물포구")

    def test_gwangju_and_jeonnam_old_names(self):
        self.assertEqual(self.resolve("광주 동구")["name"], "전남광주통합특별시 동구")
        self.assertEqual(self.resolve("전남 순천시")["name"], "전남광주통합특별시 순천시")

    def test_current_names_unchanged(self):
        r = self.resolve("대구 동구")
        self.assertEqual((r["status"], r["name"], r["note"]), ("ok", "대구광역시 동구", None))
        self.assertEqual(self.resolve("없는지역")["status"], "not_found")


class OldDataRegionTests(_DbTest):
    """옛 이름만 있는 DB에서는 바꾸지 않고 그대로 찾는다."""
    ROWS = OLD_NAMES

    def test_old_name_kept_when_new_name_missing(self):
        r = hospital_db.resolve_region("인천 중구")
        self.assertEqual((r["status"], r["name"]), ("ok", "인천광역시 중구"))


class RegionApiTests(_DbTest):
    def setUp(self):
        super().setUp()
        self.client = TestClient(app)

    def post(self, q, **fields):
        response = self.client.post("/api/regions", json={"q": q, **fields})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_ok_with_old_name_label(self):
        self.assertEqual(self.post("인천 동구"),
                         {"status": "ok", "name": "인천광역시 제물포구", "label": "인천광역시 제물포구 (옛 인천 동구)", "candidates": []})

    def test_ambiguous_candidates_for_picking(self):
        data = self.post("동구")
        self.assertEqual(data["status"], "ambiguous")
        self.assertIn({"name": "인천광역시 제물포구", "label": "인천광역시 제물포구 (옛 인천 동구)"}, data["candidates"])

    def test_short_and_unknown(self):
        self.assertEqual(self.post("동")["status"], "too_short")
        self.assertEqual(self.post("없는지역")["status"], "not_found")

    def test_region_not_in_url(self):
        # 위치는 접속 로그에 남지 않도록 POST 본문으로만 받는다 (NFR-09)
        response = self.client.get("/api/regions", params={"q": "동구"})
        self.assertNotEqual(response.status_code, 200)
        self.assertNotIn("동구", response.text)


class ChatRegionConfirmationTests(_DbTest):
    """채팅에서 지역을 확인할 때 같은 질문을 반복하지 않는다."""
    SYMPTOM = "이가 시려요"

    def setUp(self):
        super().setUp()
        graph._graph = None
        self.addCleanup(setattr, graph, "_graph", None)
        self.seen = []
        patches = [
            patch("backend.agent.nodes.collect._get_extractor"),
            patch.object(graph.classify, "classify_department", new=self.classify),
        ]
        extractor = patches[0].start()
        extractor.return_value.invoke.return_value = {"symptoms": [], "enough": True, "follow_up": ""}
        patches[1].start()
        for p in patches:
            self.addCleanup(p.stop)
        self.client = TestClient(app)

    def classify(self, state):
        self.seen.append(list(state.get("symptoms") or []))
        return {"departments": []}

    def post(self, message, history=(), **fields):
        response = self.client.post("/api/chat", json={"message": message, "history": list(history), "region": "동구", **fields})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def talk(self, *answers, **fields):
        first = self.post(self.SYMPTOM, **fields)
        history = [{"role": "user", "content": self.SYMPTOM}, {"role": "assistant", "content": first["reply"]}]
        replies = [first]
        for answer in answers:
            reply = self.post(answer, history, **fields)
            history += [{"role": "user", "content": answer}, {"role": "assistant", "content": reply["reply"]}]
            replies.append(reply)
        return replies

    def test_without_gps_lists_numbered_candidates(self):
        first, = self.talk()
        self.assertTrue(first["need_more_info"])
        self.assertIn("1) 대구광역시 동구", first["reply"])
        self.assertIn("인천광역시 제물포구 (옛 인천 동구)", first["reply"])

    def test_pick_by_number(self):
        searched = []
        def search_fixture(state):
            searched.append(state["location"]["region"])
            return {"hospitals": []}
        with patch.object(graph.search, "search_hospitals", new=search_fixture):
            graph._graph = None
            first, picked = self.talk("2번")
        self.assertFalse(picked["need_more_info"])
        self.assertEqual(searched, ["대전광역시 동구"])     # 목록의 2번 (병원 많은 순: 대구 3곳, 대전 2곳)
        self.assertEqual(self.seen[-1], [self.SYMPTOM])  # 지역 답변은 증상에서 뺀다

    def test_answers_that_used_to_loop(self):
        for answer in ("인천이요", "인천 동구", "인천광역시 동구(이제 사라져서 제물포구)", "아니요 인천 동구요"):
            with self.subTest(answer=answer):
                self.seen.clear()
                _, reply = self.talk(answer)
                self.assertFalse(reply["need_more_info"], reply["reply"])
                self.assertEqual({h["name"] for h in reply["hospitals"]}, {"제물포 약국", "제물포 응급실"})
                self.assertEqual(self.seen[-1], [self.SYMPTOM])

    def test_refusal_and_unknown_answer_show_list_instead_of_same_question(self):
        first, refused = self.talk("아니요", lat=37.47, lng=126.63)
        self.assertIn("말씀이신가요", first["reply"])          # GPS가 있으면 가까운 곳을 먼저 제안
        self.assertIn("인천광역시 제물포구", first["reply"])
        self.assertTrue(refused["need_more_info"])
        self.assertNotEqual(refused["reply"], first["reply"])  # 같은 질문을 반복하지 않는다
        self.assertIn("1) ", refused["reply"])
        _, unknown = self.talk("화성")
        self.assertIn("‘화성’은(는) 찾지 못했어요", unknown["reply"])

    def test_list_then_pick_after_wrong_answer(self):
        _, wrong, picked = self.talk("부산요?", "1")
        self.assertTrue(wrong["need_more_info"])
        self.assertFalse(picked["need_more_info"])
        self.assertEqual(self.seen[-1], [self.SYMPTOM])  # 틀린 답·번호도 증상에서 뺀다


if __name__ == "__main__":
    unittest.main()
