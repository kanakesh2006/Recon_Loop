import json
from types import SimpleNamespace

import pytest
from fakes import FakeSupabase
from fastapi.testclient import TestClient

from backend.agents import tools
from backend.agents.explainer import ExceptionExplainer
from backend.agents.tools import get_match_result
from backend.api import dependencies, jobs
from backend.api.main import app
from backend.api.routes import processing
from backend.audit.repository import RunRepository
from backend.audit.supabase_client import AuditLogger

SAMPLE_FILES = {
    f"{source}_file": (name, (jobs.SAMPLES_DIR / name).read_bytes(), "text/csv")
    for source, name in jobs.SOURCE_FILENAMES.items()
}


@pytest.fixture
def database():
    return FakeSupabase()


@pytest.fixture
def client(database):
    audit = AuditLogger(url="", key="")
    audit.client = database
    repository, store = RunRepository(audit), jobs.JobStore()
    app.dependency_overrides[dependencies.get_repository] = lambda: repository
    app.dependency_overrides[dependencies.get_jobs] = lambda: store
    with TestClient(app) as test_client:
        test_client.audit, test_client.jobs = audit, store
        yield test_client
    app.dependency_overrides.clear()


def _finish(client, response):
    assert response.status_code == 202, response.text
    return client.get(f"/api/jobs/{response.json()['job_id']}").json()


def test_health_reports_configuration_without_secrets(client):
    body = client.get("/health").json()
    assert body["status"] == "healthy"
    assert body["llm_configured"] is False


def test_upload_to_dashboard_round_trip(client):
    job = _finish(client, client.post("/api/process/start", files=SAMPLE_FILES))

    assert job["status"] == "completed", job["error"]
    result = job["result"]
    assert result["match_rate"] == pytest.approx(81 / 86, abs=1e-4)
    assert (
        result["auto_matched_count"]
        + result["review_count"]
        + result["exception_count"]
        == result["total_events"]
        == 86
    )
    assert result["audit"]["persisted"] is True

    stats = client.get("/api/stats").json()
    assert stats["match_rate"] == result["match_rate"]
    assert stats["source"] == "supabase"
    queue = client.get("/api/exceptions").json()
    assert queue["total"] == result["queue_records"]
    assert all(item["explanation"] for item in queue["exceptions"])
    assert queue["exceptions"][0]["details"]["root_cause"] == "chargeback"


def test_sample_batch_runs_without_files_and_is_not_deleted(client):
    assert _finish(client, client.post("/api/process/sample"))["status"] == "completed"
    assert (jobs.SAMPLES_DIR / "internal_ledger.csv").exists()


def test_dashboard_works_offline_and_says_so(client):
    client.audit.client = None
    job = _finish(client, client.post("/api/process/sample"))
    assert job["result"]["audit"]["persisted"] is False
    assert client.get("/api/stats").json()["source"] == "memory"
    assert client.get("/api/exceptions").json()["source"] == "memory"


def test_stats_without_any_run(client):
    assert client.get("/api/stats").status_code == 404
    client.audit.client = None
    response = client.get("/api/stats")
    assert response.status_code == 503
    assert "Supabase not configured" in response.json()["detail"]


def test_database_errors_do_not_leak_details(client, database):
    database.broken.add("recon_runs")
    response = client.get("/api/stats")
    assert response.status_code == 503
    assert "secret-host" not in response.text


def test_missing_files_are_rejected_up_front(client):
    files = {"ledger_file": SAMPLE_FILES["ledger_file"]}
    response = client.post("/api/process/start", files=files)
    assert response.status_code == 422
    assert "settlement, bank" in response.json()["detail"]


def test_swapped_files_are_explained(client):
    files = {**SAMPLE_FILES, "ledger_file": SAMPLE_FILES["bank_file"]}
    response = client.post("/api/process/start", files=files)
    assert response.status_code == 422
    assert "looks like a bank file" in response.json()["detail"]


def test_oversized_file_is_rejected(client, monkeypatch):
    monkeypatch.setattr(processing, "max_upload_bytes", lambda: 100)
    response = client.post("/api/process/start", files=SAMPLE_FILES)
    assert response.status_code == 413


def test_ledger_without_usable_rows_fails_with_a_reason(client):
    empty = b"order_id,amount,order_date\no1,abc,2026-07-01\n"
    files = {**SAMPLE_FILES, "ledger_file": ("l.csv", empty, "text/csv")}
    job = _finish(client, client.post("/api/process/start", files=files))
    assert job["status"] == "failed"
    assert "No usable ledger rows" in job["error"]


def test_skipped_rows_are_reported_with_line_and_reason(client):
    name, content, kind = SAMPLE_FILES["ledger_file"]
    content += b"order_bad,X,abc,INR,2026-07-01,UPI,completed,\n"
    files = {**SAMPLE_FILES, "ledger_file": (name, content, kind)}
    job = _finish(client, client.post("/api/process/start", files=files))
    ledger = job["result"]["ingestion"][0]
    assert ledger["rows_skipped"] == 1
    assert ledger["issues"][0]["line"] == 90
    assert "amount" in ledger["issues"][0]["reason"]


def test_unexpected_failure_is_generic(client, monkeypatch):
    def boom(directory):
        raise RuntimeError("/home/secret/path exploded")

    monkeypatch.setattr(jobs, "run_files", boom)
    job = _finish(client, client.post("/api/process/sample"))
    assert job["status"] == "failed"
    assert "secret" not in json.dumps(job)


def test_job_queue_is_bounded(client):
    for _ in range(jobs.MAX_ACTIVE_JOBS):
        client.jobs.create()
    assert client.post("/api/process/sample").status_code == 429


def test_finished_jobs_are_evicted():
    store = jobs.JobStore()
    first = store.create()
    first.status = "completed"
    for _ in range(jobs.MAX_KEPT_JOBS):
        store.create().status = "completed"
    assert store.get(first.id) is None


def test_stream_ends_with_the_final_state(client):
    job_id = client.post("/api/process/sample").json()["job_id"]
    response = client.get(f"/api/jobs/{job_id}/stream")
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line]
    assert events[-1]["status"] == "completed"
    assert events[-1]["result"]["total_events"] == 86


def test_unknown_job_is_404(client):
    assert client.get("/api/jobs/nope").status_code == 404
    assert client.get("/api/jobs/nope/stream").status_code == 404


def test_preview_detects_types_and_missing_columns(client):
    files = [("files", value) for value in SAMPLE_FILES.values()]
    files += [("files", ("x.csv", b"foo,bar\n1,2\n", "text/csv"))]
    files += [("files", ("x.bin", b"PK\x00\x00", "text/csv"))]
    previews = client.post("/api/upload/preview", files=files).json()["files"]

    assert [p["detected_type"] for p in previews] == [
        "ledger",
        "settlement",
        "bank",
        None,
        None,
    ]
    assert previews[0]["row_count"] == 88
    assert previews[3]["missing_columns"]["ledger"] == [
        "order_id",
        "amount",
        "order_date",
    ]
    assert "plain-text CSV" in previews[4]["error"]


def test_resolving_an_item(client):
    _finish(client, client.post("/api/process/sample"))
    match_id = client.get("/api/exceptions").json()["exceptions"][0]["match_id"]

    response = client.post(
        f"/api/exceptions/{match_id}/resolve",
        json={"action": "written_off", "note": "lost dispute", "resolved_by": "Asha"},
    )

    assert response.status_code == 200
    assert response.json()["persisted"] is True
    item = client.get("/api/exceptions").json()["exceptions"][0]
    assert item["resolution"]["note"] == "lost dispute"


def test_resolving_validates_input(client):
    _finish(client, client.post("/api/process/sample"))
    unknown = "00000000-0000-0000-0000-000000000000"
    url = f"/api/exceptions/{unknown}/resolve"
    assert client.post(url, json={"action": "approved"}).status_code == 404
    assert client.post(url, json={"action": "delete"}).status_code == 422
    assert (
        client.post(
            "/api/exceptions/x/resolve", json={"action": "approved"}
        ).status_code
        == 422
    )


def _fake_copilot():
    return SimpleNamespace(ask=lambda message, session_id: f"{session_id}: {message}")


def test_chat_passes_the_session_through(client):
    app.dependency_overrides[dependencies.get_copilot] = _fake_copilot
    body = {"message": " What fees apply? ", "session_id": "tab-1"}
    assert client.post("/api/chat", json=body).json() == {
        "reply": "tab-1: What fees apply?"
    }


@pytest.mark.parametrize(
    "body",
    [
        {"message": "   "},
        {"message": "x" * 2001},
        {"message": "hi", "session_id": "a b;"},
    ],
)
def test_chat_rejects_bad_input(client, body):
    app.dependency_overrides[dependencies.get_copilot] = _fake_copilot
    assert client.post("/api/chat", json=body).status_code == 422


def test_uploaded_batch_becomes_what_the_agents_see(client, monkeypatch):
    seen = []
    monkeypatch.setattr(ExceptionExplainer, "_build_agent", lambda self: object())
    monkeypatch.setattr(
        ExceptionExplainer,
        "explain_exception",
        lambda self, record: (
            seen.append(get_match_result.invoke({"txn_id": record.txn_ids[0]}))
            or ("Because.", 0.9)
        ),
    )
    monkeypatch.setattr(tools, "_ACTIVE", tools.ActiveBatch())
    _finish(client, client.post("/api/process/start", files=SAMPLE_FILES))

    assert seen and all("root cause: " in text for text in seen)
    item = client.get("/api/exceptions").json()["exceptions"][0]
    assert item["explanation"] == "Because."
    assert item["explanation_confidence"] == 0.9


def test_errors_carry_cors_headers(client):
    response = client.get("/api/stats", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 404
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


API_CALLS = [
    ("GET", "/api/stats"),
    ("GET", "/api/exceptions"),
    ("GET", "/api/jobs/x"),
    ("GET", "/api/jobs/x/stream"),
    ("POST", "/api/chat"),
    ("POST", "/api/process/sample"),
    ("POST", "/api/process/start"),
    ("POST", "/api/upload/preview"),
    ("POST", "/api/exceptions/00000000-0000-0000-0000-000000000000/resolve"),
]


def test_the_access_list_covers_every_route():
    documented = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
        if path.startswith("/api")
    }
    assert len(documented) == len(API_CALLS)


@pytest.mark.parametrize(("method", "path"), API_CALLS)
def test_access_token_guards_every_route(client, monkeypatch, method, path):
    monkeypatch.setenv("ACCESS_TOKEN", "s3cret")
    for header in (None, "Bearer wrong", "Basic s3cret", "Bearer", "Bearer é".encode()):
        headers = {"Authorization": header} if header else {}
        assert client.request(method, path, headers=headers).status_code == 401
    accepted = {"Authorization": "Bearer s3cret"}
    assert client.request(method, path, headers=accepted).status_code != 401


def test_health_stays_open_when_a_token_is_set(client, monkeypatch):
    monkeypatch.setenv("ACCESS_TOKEN", "s3cret")
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("https://evil.example", 403),
        ("null", 403),
        ("http://localhost:5173", 202),
        ("http://testserver", 202),
        (None, 202),
    ],
)
def test_other_websites_cannot_start_jobs(client, origin, status):
    headers = {"Origin": origin} if origin else {}
    assert client.post("/api/process/sample", headers=headers).status_code == status
