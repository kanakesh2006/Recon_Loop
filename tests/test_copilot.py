from types import SimpleNamespace

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from backend.agents import copilot as copilot_module
from backend.agents import llm
from backend.agents.copilot import (
    COPILOT_ERROR_MESSAGE,
    COPILOT_UNAVAILABLE_MESSAGE,
    CopilotSession,
)
from backend.agents.llm import RateLimiter


class FakeAgent:
    def __init__(self):
        self.calls = []

    def invoke(self, payload, config=None):
        self.calls.append((payload, config))
        return {
            "messages": [SimpleNamespace(content="Order order_1 settled net of fees.")]
        }


def test_copilot_degrades_without_api_key(monkeypatch):
    monkeypatch.setattr(llm, "groq_api_key", lambda: "")

    session = CopilotSession()

    assert session.available is False
    assert session.ask("why is order_1 short?") == COPILOT_UNAVAILABLE_MESSAGE


def test_copilot_ask_returns_response_with_thread_memory(monkeypatch):
    monkeypatch.setattr(llm, "groq_api_key", lambda: "k")
    monkeypatch.setattr(RateLimiter, "wait", lambda self: None)
    fake_agent = FakeAgent()
    monkeypatch.setattr(CopilotSession, "_build_agent", lambda self: fake_agent)

    session = CopilotSession()
    answer = session.ask("How many exceptions this week are fee-related?")

    assert answer.startswith("Order order_1 settled")
    assert len(fake_agent.calls) == 1
    _, config = fake_agent.calls[0]
    assert config["configurable"]["thread_id"]


def test_copilot_blank_question_short_circuits(monkeypatch):
    monkeypatch.setattr(llm, "groq_api_key", lambda: "k")
    monkeypatch.setattr(RateLimiter, "wait", lambda self: None)
    fake_agent = FakeAgent()
    monkeypatch.setattr(CopilotSession, "_build_agent", lambda self: fake_agent)

    session = CopilotSession()

    assert "Please ask a question" in session.ask("   ")
    assert fake_agent.calls == []


def test_copilot_error_degrades_gracefully(monkeypatch):
    class ExplodingAgent:
        def invoke(self, payload, config=None):
            raise RuntimeError("quota exhausted")

    monkeypatch.setattr(llm, "groq_api_key", lambda: "k")
    monkeypatch.setattr(RateLimiter, "wait", lambda self: None)
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(CopilotSession, "_build_agent", lambda self: ExplodingAgent())

    session = CopilotSession()
    answer = session.ask("hello")

    assert answer == COPILOT_ERROR_MESSAGE
    assert "quota" not in answer


class ScriptedModel(BaseChatModel):
    """Real LangChain model surface, so the actual agent graph runs offline."""

    fail_times: int = 0
    seen: list = Field(default_factory=list)

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("503 overloaded")
        return ChatResult(generations=[ChatGeneration(message=AIMessage("ok"))])


def _scripted_session(monkeypatch, **kwargs):
    model = ScriptedModel(**kwargs)
    monkeypatch.setattr(copilot_module, "build_llm", lambda: model)
    monkeypatch.setattr(RateLimiter, "wait", lambda self: None)
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    return CopilotSession(), model


def _human_texts(messages):
    return [m.content for m in messages if m.type == "human"]


def test_questions_without_a_session_are_not_remembered(monkeypatch):
    session, model = _scripted_session(monkeypatch)
    session.ask("salary of alice")
    session.ask("hello")

    assert _human_texts(model.seen[-1]) == ["hello"]
    assert not session.memory.storage


def test_sessions_do_not_share_memory(monkeypatch):
    session, model = _scripted_session(monkeypatch)
    session.ask("salary of alice", session_id="a")
    session.ask("hello", session_id="b")
    session.ask("and bob?", session_id="a")

    assert _human_texts(model.seen[1]) == ["hello"]
    assert _human_texts(model.seen[2]) == ["salary of alice", "and bob?"]


def test_retry_does_not_repeat_the_question(monkeypatch):
    session, model = _scripted_session(monkeypatch, fail_times=2)

    assert session.ask("why is order_1 short?", session_id="a") == "ok"
    assert _human_texts(model.seen[-1]) == ["why is order_1 short?"]


def test_long_conversations_are_trimmed(monkeypatch):
    session, model = _scripted_session(monkeypatch)
    for index in range(20):
        session.ask(f"q{index}", session_id="a")

    assert len(model.seen[-1]) <= copilot_module.MAX_HISTORY_MESSAGES + 1
    assert _human_texts(model.seen[-1])[-1] == "q19"


def test_old_sessions_are_evicted(monkeypatch):
    session, model = _scripted_session(monkeypatch)
    monkeypatch.setattr(copilot_module, "MAX_SESSIONS", 2)
    for name in ("a", "b", "c"):
        session.ask("first", session_id=name)
    session.ask("second", session_id="a")

    assert _human_texts(model.seen[-1]) == ["second"]
