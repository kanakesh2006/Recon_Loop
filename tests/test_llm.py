"""Retry policy: bounded in time, and only for errors that can clear."""

import pytest

from backend.agents import llm
from backend.agents.llm import readable_citations


class Boom(Exception):
    def __init__(self, message="boom", status_code=None):
        super().__init__(message)
        self.status_code = status_code


class Agent:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def invoke(self, payload, config=None):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return {"messages": [type("M", (), {"content": outcome})()]}


@pytest.fixture
def clock(monkeypatch):
    state = {"now": 0.0, "sleeps": []}

    def sleep(seconds):
        state["sleeps"].append(seconds)
        state["now"] += seconds

    monkeypatch.setattr(llm.time, "monotonic", lambda: state["now"])
    monkeypatch.setattr(llm.time, "sleep", sleep)
    return state


def test_transient_error_is_retried(clock):
    agent = Agent(Boom(status_code=503), "answer")
    assert llm.invoke_with_retry(agent, {}) == "answer"
    assert clock["sleeps"] == [2.0]


def test_requested_wait_is_honored(clock):
    agent = Agent(Boom("Please try again in 7.5s", 429), "answer")
    llm.invoke_with_retry(agent, {})
    assert clock["sleeps"] == [8.5]


@pytest.mark.parametrize("status", [400, 401, 403])
def test_permanent_errors_fail_immediately(clock, status):
    agent = Agent(Boom(status_code=status))
    with pytest.raises(llm.LLMUnavailableError):
        llm.invoke_with_retry(agent, {})
    assert (agent.calls, clock["sleeps"]) == (1, [])


def test_never_sleeps_past_the_budget(clock):
    agent = Agent(Boom("Please try again in 12m30.5s", 429))
    with pytest.raises(llm.LLMUnavailableError):
        llm.invoke_with_retry(agent, {}, budget_seconds=60)
    assert clock["sleeps"] == []


def test_attempts_are_capped(clock):
    agent = Agent(*[Boom(status_code=500)] * 10)
    with pytest.raises(llm.LLMUnavailableError):
        llm.invoke_with_retry(agent, {}, max_attempts=3)
    assert agent.calls == 3


def test_empty_answer_is_a_failure(clock):
    with pytest.raises(llm.LLMUnavailableError):
        llm.invoke_with_retry(Agent("  "), {})


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        (
            'Reversed【{"source":"policy","doc":"chargeback_policy.md"}】.',
            "Reversed (chargeback_policy.md).",
        ),
        ('Paid 【{"txn_id":"led_order_a1"}】 late', "Paid (led_order_a1) late"),
        ("Done【4†L1-L3】.", "Done."),
        ("Done. 【CONFIDENCE: 0.9】", "Done. 【CONFIDENCE: 0.9】"),
    ],
)
def test_model_citation_tokens_are_made_readable(raw, shown):
    assert readable_citations(raw) == shown
