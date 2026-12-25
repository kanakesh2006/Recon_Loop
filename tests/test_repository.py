import time

import httpx
import pytest
from fakes import FakeSupabase

from backend.audit import supabase_client
from backend.audit.repository import NotFound, RunRepository, StoreUnavailable
from backend.audit.supabase_client import AuditLogger
from backend.matching.match_record import build_match_record
from backend.matching.pipeline import MatchingResult

STATS = {
    "total_events": 3,
    "auto_matched_count": 1,
    "review_count": 1,
    "exception_count": 1,
    "match_rate": 0.3333,
    "processing_time_ms": 1.0,
}


def _record(txn_id, status="exception", **details):
    return build_match_record(
        [txn_id], "unmatched", 0.0, "no_match_found", status, details
    )


def _result():
    return MatchingResult(
        auto_matched=[_record("led_a", "auto_matched")],
        needs_review=[_record("led_b", "needs_review")],
        exceptions=[_record("led_c")],
        stats=STATS,
    )


def _repository(client):
    audit = AuditLogger(url="", key="")
    if client:
        audit.client, audit.problem = client, ""
    return RunRepository(audit)


def test_queue_only_covers_the_latest_run():
    repository = _repository(FakeSupabase())
    repository.save(_result())
    repository.save(_result())

    queue = repository.queue(limit=100)

    assert queue["source"] == "supabase"
    assert queue["run_id"] == "run-2"
    assert queue["total"] == 2
    assert [item["status"] for item in queue["exceptions"]] == [
        "exception",
        "needs_review",
    ]


def test_queue_pages_report_the_full_total():
    repository = _repository(FakeSupabase())
    repository.save(_result())
    page = repository.queue(limit=1, offset=1)
    assert (len(page["exceptions"]), page["total"]) == (1, 2)


def test_offline_run_is_served_from_memory_and_labelled():
    repository = _repository(None)
    saved = repository.save(_result())

    assert saved["persisted"] is False
    assert repository.latest_run()["source"] == "memory"
    assert repository.queue(limit=10)["total"] == 2


def test_unreachable_database_falls_back_to_the_unsaved_run():
    repository = _repository(FakeSupabase(broken={"recon_runs"}))
    assert repository.save(_result())["persisted"] is False
    assert repository.latest_run()["source"] == "memory"


def test_partial_audit_write_is_not_reported_as_persisted():
    repository = _repository(FakeSupabase(broken={"audit_log"}))
    saved = repository.save(_result())
    assert (saved["persisted"], saved["records_written"]) == (False, 0)
    assert repository.latest_run()["source"] == "memory"


def test_no_data_anywhere():
    with pytest.raises(StoreUnavailable, match="not configured"):
        _repository(None).latest_run()
    with pytest.raises(NotFound):
        _repository(FakeSupabase()).latest_run()


def test_resolution_is_appended_and_latest_wins():
    client = FakeSupabase()
    repository = _repository(client)
    repository.save(_result())
    match_id = repository.queue(limit=1)["exceptions"][0]["match_id"]

    assert repository.resolve(match_id, "escalated", "asked bank", "asha")["persisted"]
    repository.resolve(match_id, "corrected", "fixed", "asha")

    assert len(client.tables["resolution_log"]) == 2
    item = repository.queue(limit=1)["exceptions"][0]
    assert item["resolution"]["action"] == "corrected"
    assert item["status"] == "exception", "the original decision is never rewritten"


def test_resolution_survives_a_database_without_the_resolution_table():
    repository = _repository(FakeSupabase(broken={"resolution_log"}))
    repository.save(_result())
    match_id = repository.queue(limit=1)["exceptions"][0]["match_id"]

    assert repository.resolve(match_id, "approved", "", "")["persisted"] is False
    assert (
        repository.queue(limit=1)["exceptions"][0]["resolution"]["action"] == "approved"
    )


def _resolve_run(repository, *decisions):
    """Save a run of chargebacks and resolve them one by one."""
    records = [
        _record(f"led_{i}", root_cause="chargeback") for i in range(len(decisions))
    ]
    repository.save(MatchingResult(exceptions=records, stats=STATS))
    for record, (action, note) in zip(records, decisions):
        repository.resolve(record.match_id, action, note, "asha")


@pytest.mark.parametrize("client", [FakeSupabase(), None], ids=["supabase", "offline"])
def test_later_runs_show_what_reviewers_usually_decided(client):
    repository = _repository(client)
    _resolve_run(
        repository, ("corrected", "first"), ("written_off", "old"), ("corrected", "")
    )
    repository.save(
        MatchingResult(
            exceptions=[_record("led_x", root_cause="chargeback"), _record("led_y")],
            stats=STATS,
        )
    )

    assert repository.queue(limit=10)["precedents"] == {
        "chargeback": {"action": "corrected", "count": 2, "total": 3, "note": "first"}
    }


def test_a_changed_decision_counts_once():
    client = FakeSupabase()
    repository = _repository(client)
    _resolve_run(repository, ("approved", ""))
    client.tables["resolution_log"][0]["resolved_at"] = "2026-01-01T00:00:00+00:00"
    match_id = repository.queue(limit=1)["exceptions"][0]["match_id"]
    repository.resolve(match_id, "escalated", "", "")

    (decision,) = repository.past_decisions(["chargeback"])
    assert decision["action"] == "escalated"


def test_unsaved_decisions_stay_labelled():
    repository = _repository(None)
    _resolve_run(repository, ("approved", ""))
    assert (
        repository.queue(limit=1)["exceptions"][0]["resolution"]["persisted"] is False
    )


def test_only_open_items_can_be_resolved():
    client = FakeSupabase()
    repository = _repository(client)
    repository.save(_result())
    matched = next(
        r for r in client.tables["audit_log"] if r["status"] == "auto_matched"
    )
    with pytest.raises(NotFound):
        repository.resolve(matched["match_id"], "approved", "", "")


def test_rows_from_older_versions_with_string_details_are_readable():
    row = {
        "match_id": "m1",
        "run_id": "r1",
        "status": "exception",
        "details": '{"reason": "x"}',
    }
    client = FakeSupabase({"recon_runs": [{"run_id": "r1"}], "audit_log": [row]})
    assert _repository(client).queue(limit=5)["exceptions"][0]["details"] == {
        "reason": "x"
    }


def test_large_batches_are_written_in_chunks():
    client = FakeSupabase()
    audit = AuditLogger(url="", key="")
    audit.client = client
    assert audit.write_batch([_record(f"led_{i}") for i in range(1201)], "r") == 1201
    assert client.calls.count(("audit_log", "insert")) == 3


class Flaky:
    """A query that cannot connect until the given attempt."""

    def __init__(self, succeeds_on, error=httpx.ConnectError):
        self.calls, self.succeeds_on, self.error = 0, succeeds_on, error

    def execute(self):
        self.calls += 1
        if self.calls < self.succeeds_on:
            raise self.error("getaddrinfo failed")
        return "ok"


def test_a_failed_lookup_is_retried(monkeypatch):
    monkeypatch.setattr(supabase_client.time, "sleep", lambda seconds: None)
    assert supabase_client.execute(Flaky(4)) == "ok"
    with pytest.raises(httpx.ConnectError):
        supabase_client.execute(Flaky(99))


def test_a_write_that_may_have_arrived_is_not_repeated():
    query = Flaky(2, httpx.ReadTimeout)
    with pytest.raises(httpx.ReadTimeout):
        supabase_client.execute(query)
    assert query.calls == 1


def test_a_saved_run_is_not_called_unsaved_when_the_database_drops_out():
    client = FakeSupabase()
    repository = _repository(client)
    repository.save(_result())
    assert repository.latest_run()["saved"] is True
    assert repository.latest_run()["notice"] == ""

    client.broken.add("recon_runs")
    run = repository.latest_run()
    assert (run["source"], run["saved"]) == ("memory", True)
    assert "could not be reached" in run["notice"]


def test_an_unsaved_run_says_why():
    repository = _repository(None)
    problem = repository.save(_result())["problem"]
    run = repository.latest_run()
    assert run["saved"] is False
    assert "not configured" in run["notice"] == problem


@pytest.mark.parametrize("client", [FakeSupabase(), None], ids=["supabase", "offline"])
def test_counts_and_order_cover_the_whole_run(client):
    repository = _repository(client)
    small, large = (
        _record(f"led_{paise}", exposure_paise=paise) for paise in (900, 10000)
    )
    review = _record("led_r", "needs_review", exposure_paise=99999)
    repository.save(
        MatchingResult(exceptions=[large, small], needs_review=[review], stats=STATS)
    )

    page = repository.queue(limit=2)

    assert [i["txn_ids"] for i in page["exceptions"]] == [["led_10000"], ["led_900"]]
    assert (page["exception_items"], page["review_items"], page["total"]) == (2, 1, 3)


def test_a_stored_run_can_be_read_back(monkeypatch):
    monkeypatch.setattr("backend.audit.repository._PAGE", 2)
    repository = _repository(FakeSupabase())
    saved = repository.save(_result())
    records = repository.records(saved["run_id"])
    assert sorted(r.txn_ids[0] for r in records) == ["led_a", "led_b", "led_c"]


@pytest.mark.parametrize("client", [FakeSupabase(), None], ids=["supabase", "offline"])
def test_the_latest_decision_on_each_item_of_a_run(client):
    repository = _repository(client)
    run_id = repository.save(_result())["run_id"]
    match_id = repository.queue(limit=1)["exceptions"][0]["match_id"]
    repository.resolve(match_id, "escalated", "", "a")
    time.sleep(0.05)  # Windows' clock moves in steps of up to 16 ms
    repository.resolve(match_id, "approved", "", "a")
    assert repository.run_decisions(run_id)[match_id]["action"] == "approved"
    assert repository.run_decisions("another-run") == {}


@pytest.mark.parametrize("client", [FakeSupabase(), None], ids=["supabase", "offline"])
def test_causes_add_up_to_the_items(client, monkeypatch):
    monkeypatch.setattr("backend.audit.repository._PAGE", 2)
    repository = _repository(client)
    records = [_record(f"led_{n}", root_cause="chargeback") for n in range(3)]
    review = [_record("led_r", "needs_review")]
    repository.save(
        MatchingResult(exceptions=records, needs_review=review, stats=STATS)
    )
    page = repository.queue(limit=1)
    assert page["causes"] == {
        "exception": {"chargeback": 3},
        "needs_review": {"unknown": 1},
    }
    assert (page["exception_items"], page["review_items"]) == (3, 1)
