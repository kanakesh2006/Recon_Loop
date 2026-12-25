import pytest
from fakes import FakeSupabase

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
    audit.client = client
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
