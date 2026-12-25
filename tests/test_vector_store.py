from types import SimpleNamespace

import pytest

from backend.agents.vector_store import (
    EMBEDDING_MODEL,
    INDEX_DIMENSION,
    NAMESPACE,
    VectorStore,
)


class ApiError(Exception):
    def __init__(self, status_code):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class FakeInference:
    def __init__(self):
        self.calls = []
        self.error = None

    def embed(self, model, inputs, parameters):
        self.calls.append((model, list(inputs), parameters))
        if self.error:
            raise self.error
        return SimpleNamespace(
            data=[SimpleNamespace(values=[0.1] * INDEX_DIMENSION) for _ in inputs]
        )


class FakeIndex:
    def __init__(self):
        self.upserts = []
        self.queries = []
        self.deletes = []
        self.delete_error = None

    def upsert(self, vectors, namespace):
        self.upserts.append((vectors, namespace))

    def query(self, vector, top_k, include_metadata, namespace):
        self.queries.append({"namespace": namespace, "top_k": top_k})
        return SimpleNamespace(
            matches=[
                SimpleNamespace(
                    metadata={"text": "fee text", "source": "fee_schedule.md"},
                    score=0.93,
                )
            ]
        )

    def delete(self, **kwargs):
        if self.delete_error:
            raise self.delete_error
        self.deletes.append(kwargs)


class FakePinecone:
    names: list[str] = []

    def __init__(self, api_key=None):
        self.created = []
        self.inference = FakeInference()
        self.index = FakeIndex()

    def list_indexes(self):
        return SimpleNamespace(names=lambda: list(self.names))

    def create_index(self, **kwargs):
        self.created.append(kwargs)

    def Index(self, name):
        return self.index


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr("backend.agents.vector_store.Pinecone", FakePinecone)
    return VectorStore(api_key="test-key")


def _docs(count):
    return [
        {"id": f"p::{i}", "text": f"text {i}", "metadata": {"source": "p.md"}}
        for i in range(count)
    ]


def test_without_a_key_everything_is_a_quiet_no_op():
    store = VectorStore()

    assert store.is_connected is False
    assert store.search("anything") == []
    assert store.upsert_texts(_docs(1)) == 0
    assert store.seed_from_directory("no/such/dir") == 0
    assert store.clear() is False


def test_missing_index_is_created_with_the_embedding_size(store):
    assert store.pc.created[0]["dimension"] == INDEX_DIMENSION


def test_existing_index_is_not_recreated(monkeypatch):
    monkeypatch.setattr("backend.agents.vector_store.Pinecone", FakePinecone)
    monkeypatch.setattr(FakePinecone, "names", ["already-exists"])

    store = VectorStore(api_key="test-key", index_name="already-exists")

    assert store.pc.created == []
    assert store.is_connected


def test_policies_and_questions_are_embedded_for_their_own_role(store):
    assert store.upsert_texts(_docs(1)) == 1
    results = store.search("why is the settlement short", top_k=2)

    vectors, namespace = store.index.upserts[0]
    assert namespace == NAMESPACE
    assert vectors[0][0] == "p::0"
    assert vectors[0][2] == {"source": "p.md", "text": "text 0"}
    assert store.index.queries == [{"namespace": NAMESPACE, "top_k": 2}]
    assert results == [{"text": "fee text", "source": "fee_schedule.md", "score": 0.93}]
    assert [
        (model, parameters["input_type"], parameters["dimension"])
        for model, _, parameters in store.pc.inference.calls
    ] == [
        (EMBEDDING_MODEL, "passage", INDEX_DIMENSION),
        (EMBEDDING_MODEL, "query", INDEX_DIMENSION),
    ]


def test_large_knowledge_bases_are_embedded_in_batches(store):
    assert store.upsert_texts(_docs(100)) == 100
    assert [len(inputs) for _, inputs, _ in store.pc.inference.calls] == [96, 4]


def test_reseeding_replaces_the_old_vectors(store):
    assert store.upsert_texts(_docs(2), replace=True) == 2
    assert store.index.deletes == [{"delete_all": True, "namespace": NAMESPACE}]


def test_failed_reseed_keeps_the_existing_knowledge_base(store):
    store.pc.inference.error = RuntimeError("embedding service down")

    assert store.upsert_texts(_docs(1), replace=True) == 0
    assert store.index.deletes == []


def test_first_seed_works_before_the_namespace_exists(store):
    store.index.delete_error = ApiError(404)

    assert store.upsert_texts(_docs(1), replace=True) == 1


def test_reseed_stops_when_old_vectors_cannot_be_cleared(store):
    store.index.delete_error = ApiError(500)

    assert store.upsert_texts(_docs(1), replace=True) == 0
    assert store.index.upserts == []


@pytest.mark.parametrize("status", [401, 402, 403, 429])
def test_refused_requests_are_not_retried_on_every_search(store, status):
    store.pc.inference.error = ApiError(status)

    assert store.search("fees") == []
    assert store.search("fees") == []
    assert len(store.pc.inference.calls) == 1

    store._paused_until = 0.0
    store.pc.inference.error = None
    assert store.search("fees")


def test_a_passing_glitch_does_not_pause_search(store):
    store.pc.inference.error = RuntimeError("connection reset")
    assert store.search("fees") == []

    store.pc.inference.error = None
    assert store.search("fees")
