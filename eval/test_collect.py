"""증상 수집(collect) 검사. 실제 LLM/지역 API를 호출하지 않는다."""
import unittest
from unittest.mock import patch

from backend.agent import graph
from backend.agent.nodes import classify, collect
from backend.api.schemas import ChatRequest

ASK = collect.ASK_PREFIX


def ask_turn(text="어디가 아프신가요?"):
    return {"role": "assistant", "content": f"{ASK} {text}"}


class CollectTests(unittest.TestCase):
    def setUp(self):
        key = patch.object(collect.config, "LLM_API_KEY", "test-not-a-real-key")
        key.start()
        self.addCleanup(key.stop)
        model = patch.object(collect, "_get_extractor")
        self.invoke = model.start().return_value.invoke
        self.addCleanup(model.stop)
        self.invoke.return_value = {"symptoms": ["두통"], "enough": True, "follow_up": ""}

    def run_collect(self, text, history=None, location=None):
        state = {"user_input": text, "history": history or []}
        if location is not None:
            state["location"] = location
        return collect.collect_symptoms(state)

    def test_enough_symptoms_are_stored_without_asking(self):
        self.invoke.return_value = {"symptoms": [" 두통 ", "", "메스꺼움"], "enough": True, "follow_up": ""}
        state = self.run_collect("어제부터 머리가 아프고 속이 메스꺼워요")
        self.assertEqual(state["symptoms"], ["두통", "메스꺼움"])
        self.assertFalse(state["need_more_info"])
        self.assertNotIn("final_message", state)

    def test_vague_input_asks_with_prefix(self):
        self.invoke.return_value = {"symptoms": [], "enough": False, "follow_up": "어디가 아프신가요?"}
        state = self.run_collect("아파요")
        self.assertTrue(state["need_more_info"])
        self.assertEqual(state["final_message"], f"{ASK} 어디가 아프신가요?")

    def test_empty_follow_up_uses_default_question(self):
        self.invoke.return_value = {"symptoms": [], "enough": False, "follow_up": ""}
        state = self.run_collect("아파요")
        self.assertTrue(state["final_message"].startswith(ASK))
        self.assertIn("언제부터", state["final_message"])

    def test_one_previous_ask_still_allows_second_ask(self):
        self.invoke.return_value = {"symptoms": [], "enough": False, "follow_up": "언제부터 아프셨나요?"}
        history = [{"role": "user", "content": "아파요"}, ask_turn()]
        state = self.run_collect("그냥 아파요", history)
        self.assertTrue(state["need_more_info"])

    TWO_ASKS = [{"role": "user", "content": "아파요"}, ask_turn(),
                {"role": "user", "content": "아파요"}, ask_turn()]

    def test_still_vague_after_max_asks_skips_classify(self):
        # 리뷰 재현: 2번 되물은 뒤에도 막연하면 더 묻지 않고, 분류도 건너뛴다(방문 상담 안내).
        self.invoke.return_value = {"symptoms": [], "enough": False, "follow_up": "어디가 아프신가요?"}
        state = self.run_collect("몰라요 그냥 아파요", self.TWO_ASKS)
        self.invoke.assert_called_once()  # 3번째 답변도 충분성을 판단한다
        self.assertFalse(state["need_more_info"])
        self.assertTrue(state["skip_classify"])
        self.assertNotIn("final_message", state)

    def test_enough_after_max_asks_goes_to_classify(self):
        self.invoke.return_value = {"symptoms": ["오른쪽 아랫배 통증"], "enough": True, "follow_up": ""}
        state = self.run_collect("오른쪽 아랫배가 아파요", self.TWO_ASKS)
        self.assertFalse(state["need_more_info"])
        self.assertFalse(state["skip_classify"])
        self.assertEqual(state["symptoms"], ["오른쪽 아랫배 통증"])

    def test_llm_failure_after_max_asks_falls_back_to_classify(self):
        self.invoke.side_effect = TimeoutError()
        with self.assertLogs(collect.logger, "WARNING"):
            state = self.run_collect("아파요", self.TWO_ASKS)
        self.assertFalse(state["need_more_info"])
        self.assertFalse(state["skip_classify"])

    def test_skip_flag_is_reset_each_turn(self):
        state = collect.collect_symptoms({"user_input": "머리가 아파요", "history": [], "skip_classify": True})
        self.assertFalse(state["skip_classify"])

    def test_non_ask_reply_resets_count(self):
        self.invoke.return_value = {"symptoms": [], "enough": False, "follow_up": "어디가 아프신가요?"}
        history = [ask_turn(), ask_turn(), {"role": "assistant", "content": "정형외과를 추천드려요."},
                   {"role": "user", "content": "또 아파요"}]
        self.assertEqual(collect._recent_asks(history), 0)
        state = self.run_collect("아파요", history)
        self.assertTrue(state["need_more_info"])

    def test_recent_asks_counts_only_trailing_asks(self):
        self.assertEqual(collect._recent_asks([]), 0)
        self.assertEqual(collect._recent_asks(None), 0)
        self.assertEqual(collect._recent_asks([ask_turn(), {"role": "user", "content": "x"}, ask_turn()]), 2)
        self.assertEqual(collect._recent_asks(["깨진 턴", ask_turn()]), 1)

    def test_emergency_text_is_not_asked(self):
        self.invoke.return_value = {"symptoms": ["호흡곤란"], "enough": False, "follow_up": "언제부터요?"}
        state = self.run_collect("숨을 못 쉬어요")
        self.assertFalse(state["need_more_info"])
        self.assertNotIn("final_message", state)

    def test_consultation_request_rule_in_prompt_and_not_asked(self):
        # 리뷰 재현: 건강검진·식습관·체중 상담은 증상이 없어도 되묻지 않는다.
        self.assertIn("건강검진", collect._SYSTEM_PROMPT)
        self.assertIn("enough=true", collect._SYSTEM_PROMPT)
        self.invoke.return_value = {"symptoms": [], "enough": True, "follow_up": ""}
        state = self.run_collect("건강검진 결과 보고 식습관·체중 관리 상담 받고 싶어요")
        self.assertFalse(state["need_more_info"])
        self.assertEqual(state["symptoms"], [])

    def test_previous_user_turns_are_sent_as_data(self):
        history = [{"role": "user", "content": "머리가 아파요"}, ask_turn("언제부터요?")]
        self.run_collect("어제부터요", history)
        human = self.invoke.call_args.args[0][1][1]
        self.assertIn("머리가 아파요", human)
        self.assertNotIn(ASK, human)

    def test_region_question_turn_skips_extraction(self):
        with patch.object(collect.search, "find_region", return_value={"status": "ambiguous", "candidates": [{"name": "인천 중구"}]}):
            state = self.run_collect("이가 시려요", location={"region": "중구", "lat": None, "lng": None})
        self.invoke.assert_not_called()
        self.assertTrue(state["need_more_info"])
        self.assertFalse(state["final_message"].startswith(ASK))

    def test_resolved_region_runs_extraction(self):
        with patch.object(collect.search, "find_region", return_value={"status": "ok", "name": "인천 중구"}):
            state = self.run_collect("이가 시려요", location={"region": "중구", "lat": None, "lng": None})
        self.invoke.assert_called_once()
        self.assertEqual(state["symptoms"], ["두통"])

    def test_no_key_skips_llm(self):
        with patch.object(collect.config, "LLM_API_KEY", ""):
            state = self.run_collect("아파요")
        self.invoke.assert_not_called()
        self.assertEqual(state["symptoms"], [])
        self.assertFalse(state["need_more_info"])

    def test_llm_failure_falls_back_silently(self):
        self.invoke.side_effect = TimeoutError("증상 원문 포함 메시지")
        with self.assertLogs(collect.logger, "WARNING") as logs:
            state = self.run_collect("머리가 아파요")
        self.assertEqual(state["symptoms"], [])
        self.assertFalse(state["need_more_info"])
        self.assertNotIn("증상 원문", "".join(logs.output))


class VagueRoutingGraphTests(unittest.TestCase):
    """실제 그래프에서 3번째 막연한 답변이 분류 없이 방문 상담 안내로 끝나는지 확인한다."""
    def setUp(self):
        graph._graph = None
        self.addCleanup(setattr, graph, "_graph", None)
        key = patch.object(collect.config, "LLM_API_KEY", "test-not-a-real-key")
        key.start()
        self.addCleanup(key.stop)
        model = patch.object(collect, "_get_extractor")
        self.invoke = model.start().return_value.invoke
        self.addCleanup(model.stop)
        classifier = patch.object(classify, "classify_department",
                                  return_value={"departments": [{"name": "마취통증의학과", "score": .7,
                                                                 "reason": "검사용", "sources": ["마취통증의학과.md"]}]})
        self.classify = classifier.start()
        self.addCleanup(classifier.stop)

    def chat(self, message, history):
        return graph.run_agent(ChatRequest(message=message, history=history))

    def test_third_vague_answer_ends_with_visit_advice(self):
        self.invoke.return_value = {"symptoms": [], "enough": False, "follow_up": "어디가 아프신가요?"}
        res = self.chat("몰라요 그냥 아파요", CollectTests.TWO_ASKS)
        self.classify.assert_not_called()
        self.assertEqual(res.departments, [])
        self.assertFalse(res.need_more_info)
        self.assertFalse(res.emergency)
        self.assertIn("방문해 상담", res.reply)
        self.assertFalse(res.reply.startswith(ASK))

    def test_third_specific_answer_is_classified(self):
        self.invoke.return_value = {"symptoms": ["허리 통증"], "enough": True, "follow_up": ""}
        res = self.chat("허리가 아파요", CollectTests.TWO_ASKS)
        self.classify.assert_called_once()
        self.assertEqual([d.name for d in res.departments], ["마취통증의학과"])

    def test_first_vague_answer_is_still_asked(self):
        self.invoke.return_value = {"symptoms": [], "enough": False, "follow_up": "어디가 아프신가요?"}
        res = self.chat("아파요", [])
        self.classify.assert_not_called()
        self.assertTrue(res.need_more_info)
        self.assertTrue(res.reply.startswith(ASK))


class ExtractorConfigurationTests(unittest.TestCase):
    def test_short_timeout_and_no_retries(self):
        collect._get_extractor.cache_clear()
        self.addCleanup(collect._get_extractor.cache_clear)
        with patch("langchain_openai.ChatOpenAI") as model, \
                patch.object(collect.config, "LLM_API_KEY", "test-key"):
            collect._get_extractor()
            self.assertEqual(model.call_args.kwargs["timeout"], 2.5)
            self.assertEqual(model.call_args.kwargs["max_retries"], 0)
            self.assertEqual(model.return_value.with_structured_output.call_args.kwargs["method"], "json_schema")


if __name__ == "__main__":
    unittest.main()
