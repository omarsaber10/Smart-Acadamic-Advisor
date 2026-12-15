"""Graph-level tests for the v10 additions: General Advisor agent and Graduation Roadmap.

Runs against the configured PostgreSQL demo database (skipped when it is unavailable) and the real
LangGraph. The LLM is a scripted fake, so the tests are deterministic and need no API key.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pgshim  # noqa: E402  (sets sys.path / DB readiness)

try:
    from langchain_core.messages import AIMessage
    import langgraph  # noqa: F401
    REAL = True
except Exception:  # noqa: BLE001
    REAL = False


class ScriptedLLM:
    """First call: request the given tool calls. Second call: return a final answer that echoes tool output."""

    def __init__(self, tool_calls, final="ANSWER"):
        self.tool_calls = tool_calls
        self.final = final
        self.calls = 0
        self.seen_tool_results = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        if "routing-only" in str(getattr(messages[0], "content", "")):
            return AIMessage(content='{"intent": "GENERAL"}')
        self.calls += 1
        for m in messages:
            if getattr(m, "type", "") == "tool":
                self.seen_tool_results.append(m.content)
        if self.calls == 1 and self.tool_calls:
            return AIMessage(content="", tool_calls=self.tool_calls)
        return AIMessage(content=self.final)


class ScopeLLM:
    """Answers the scope check with a fixed verdict; any real answer call would be a test failure."""

    def __init__(self, in_scope: bool, final="ANSWER"):
        self.in_scope, self.final, self.answer_calls = in_scope, final, 0

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        head = str(getattr(messages[0], "content", ""))
        if "routing-only" in head:
            return AIMessage(content='{"intent": "GENERAL"}')
        if "scope-check-only" in head:
            return AIMessage(content='{"in_scope": %s}' % ("true" if self.in_scope else "false"))
        self.answer_calls += 1
        return AIMessage(content=self.final)


class OfflineLLM:
    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        raise RuntimeError("no model")


@unittest.skipUnless(REAL and pgshim.DATABASE_READY, "needs langgraph and the PostgreSQL demo database")
class NewAgents(unittest.TestCase):
    def run_graph(self, llm, sid, text, thread="t"):
        from advisor.agent import build_graph
        g = build_graph(llm=llm)
        cfg = {"configurable": {"student_id": sid, "thread_id": f"{thread}-{sid}"}, "recursion_limit": 40}
        return g.invoke({"messages": [("user", text)]}, cfg)

    def test_unmatched_question_is_answered_by_general_agent_with_tools(self):
        sid = pgshim.sid("20243002")
        llm = ScriptedLLM([{"name": "get_course_details", "args": {"course": "CCE452"}, "id": "c1"}],
                          final="CCE452 هي مادة الذكاء الاصطناعي.")
        out = self.run_graph(llm, sid, "إيه هي مادة CCE452 بتتكلم عن إيه؟")
        self.assertEqual(out["intent"], "GENERAL")
        self.assertEqual(out["response"], "CCE452 هي مادة الذكاء الاصطناعي.")
        self.assertTrue(any("CCE452" in r for r in llm.seen_tool_results), "tool result must reach the model")
        self.assertTrue(any("General Advisor agent (LLM): get_course_details" in t for t in out["tool_trace"]))

    def test_tool_uses_logged_in_student_not_model_choice(self):
        sid = pgshim.sid("20221001")
        llm = ScriptedLLM([{"name": "get_student_profile", "args": {}, "id": "c1"}], final="ok")
        self.run_graph(llm, sid, "قولي حاجة عن نفسي من السجل")
        self.assertTrue(any("20221001" in r for r in llm.seen_tool_results))

    def test_offline_model_falls_back_to_capabilities(self):
        out = self.run_graph(OfflineLLM(), pgshim.sid("20243002"), "ازاي أذاكر للامتحانات؟")
        self.assertIn("أستطيع مساعدتك", out["response"])

    def test_general_knowledge_question_gets_fixed_off_topic_reply(self):
        llm = ScopeLLM(in_scope=False, final="عاصمة مصر هي القاهرة.")
        out = self.run_graph(llm, pgshim.sid("20243002"), "ما هي عاصمة مصر")
        self.assertIn("خارج تخصصي", out["response"])
        self.assertNotIn("القاهرة", out["response"])
        self.assertEqual(llm.answer_calls, 0, "the model must not be asked to answer an off-topic question")
        self.assertTrue(any("Guardrail" in t for t in out["tool_trace"]))

    def test_off_topic_reply_in_english(self):
        out = self.run_graph(ScopeLLM(in_scope=False), pgshim.sid("20243002"), "Who won the World Cup in 2022?")
        self.assertIn("outside what I can help with", out["response"])

    def test_offline_model_still_refuses_off_topic(self):
        out = self.run_graph(OfflineLLM(), pgshim.sid("20243002"), "ما هي عاصمة مصر")
        self.assertIn("خارج تخصصي", out["response"])

    def test_model_refusal_token_becomes_fixed_reply(self):
        llm = ScopeLLM(in_scope=True, final="OFF_TOPIC")
        out = self.run_graph(llm, pgshim.sid("20243002"), "قولي نكتة عن الامتحانات")
        self.assertIn("خارج تخصصي", out["response"])
        self.assertNotIn("OFF_TOPIC", out["response"])

    def test_in_scope_follow_up_without_keywords_is_answered(self):
        llm = ScopeLLM(in_scope=True, final="تمام، ده الرد.")
        out = self.run_graph(llm, pgshim.sid("20243002"), "طب وبعدين؟")
        self.assertEqual(out["response"], "تمام، ده الرد.")

    def test_roadmap_question_routes_and_answers_target(self):
        out = self.run_graph(OfflineLLM(), pgshim.sid("20222002"),
                             "خلصت ساعات كتير. هل ممكن أتخرج خلال 3 ترمات؟ وريني خطة لكل ترم.")
        self.assertEqual(out["intent"], "ROADMAP")
        self.assertIn("خطة التخرج", out["response"])
        self.assertIn("3 ترمات", out["response"])
        self.assertIn("main_plan", out["planning_result"])

    def test_roadmap_never_places_course_before_prerequisite(self):
        from advisor.services import common, roadmap, student
        from advisor import db
        for s in db.fetch_all("SELECT id FROM students WHERE status = 'ACTIVE'"):
            r = roadmap.build_roadmap(s["id"])
            pm = common.prereq_map(student.get_profile_row(s["id"])["program_id"])
            done = common.passed_codes(s["id"]) | common.in_progress_codes(s["id"])
            for t in r["terms"]:
                for c in t["courses"]:
                    for p in pm.get(c["code"], []):
                        if p["kind"] == "PRE":
                            self.assertIn(p["code"], done, f"{c['code']} placed before {p['code']}")
                done |= {c["code"] for c in t["courses"]}
            self.assertTrue(r["complete"])

if __name__ == "__main__":
    unittest.main()

