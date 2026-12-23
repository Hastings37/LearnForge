import sys
from dataclasses import replace
from types import ModuleType, SimpleNamespace

from learnforge.config import Endpoint
from learnforge.documents import Documents, archive_file
from learnforge.models import ModelRouter


async def test_rag_adapter_contract_initialization_pages_embeddings_and_close(
    settings, store, tmp_path, monkeypatch
):
    """Contract test; fake model/storage endpoints, not an OCR or GraphRAG quality benchmark."""
    instances = []

    class EmbeddingFunc:
        def __init__(self, embedding_dim, max_token_size, func, model_name):
            self.dimension, self.func, self.model_name = embedding_dim, func, model_name

    class FakeRag:
        def __init__(self, **kwargs):
            self.kwargs, self.closed, self.processed = kwargs, False, []
            self.lightrag = self
            instances.append(self)

        async def _ensure_lightrag_initialized(self):
            vector = await self.kwargs["embedding_func"].func(["probe"])
            assert vector["array"] == [[0.5, 0.5]]
            return {"success": True}

        async def process_document_complete(self, path, **kwargs):
            self.processed.append((path, kwargs))

        async def parse_document(self, path, **kwargs):
            return [
                {"type": "text", "text": "Graph retrieval uses entities", "page_idx": 1},
                {"type": "table", "table_body": "MRR: 0.9", "page_idx": 2},
            ], "document-id"

        async def aquery_data(self, query, param):
            return {"data": {"chunks": [{"file_path": "paper.pdf"}]}}

        async def finalize_storages(self):
            self.closed = True

    rag = ModuleType("learnforge._vendor.raganything")
    rag.RAGAnything, rag.RAGAnythingConfig = FakeRag, lambda **kwargs: SimpleNamespace(**kwargs)
    light = ModuleType("lightrag")
    light.QueryParam = lambda **kwargs: SimpleNamespace(**kwargs)
    utils = ModuleType("lightrag.utils")
    utils.EmbeddingFunc = EmbeddingFunc
    numpy = ModuleType("numpy")
    numpy.float32, numpy.asarray = "float32", lambda value, dtype: {"array": value}
    for name, value in (
        ("learnforge._vendor.raganything", rag),
        ("lightrag", light),
        ("lightrag.utils", utils),
        ("numpy", numpy),
    ):
        monkeypatch.setitem(sys.modules, name, value)
    settings = replace(
        settings,
        document_backend="raganything",
        chat=Endpoint("https://model.invalid", "chat"),
        embed=Endpoint("https://embed.invalid", "embed"),
    )
    router = ModelRouter(settings)

    async def embeddings(texts):
        return [[0.5, 0.5] for _ in texts]

    monkeypatch.setattr(router, "embeddings", embeddings)
    documents = Documents(settings, store, router)
    source = tmp_path / "paper.pdf"
    source.write_bytes(b"fake pdf for adapter contract only")
    chunks = await documents.ingest("test", archive_file(source, settings.home))
    assert chunks[0]["location"].startswith("page:2")
    assert chunks[1]["metadata"]["modality"] == "table"
    assert instances[0].processed[0][1]["file_name"] == "paper.pdf"
    assert await documents.graph_sources("test", "entities") == {"paper.pdf"}
    await documents.close()
    assert instances[0].closed


async def test_replacing_a_document_marks_previous_evidence_links_stale(settings, store, tmp_path):
    documents = Documents(settings, store, ModelRouter(settings))
    source = tmp_path / "paper.md"
    source.write_text("original design")
    first = await documents.ingest("test", archive_file(source, settings.home))
    task = store.enqueue("test", "alice", "maintain", {})
    store.link("test", task, first[0]["id"], "code-id", "old design")
    source.write_text("updated design")
    second = await documents.ingest("test", archive_file(source, settings.home))
    assert len(store.chunks("test", "document")) == 1
    assert store.chunks("test", "document")[0]["id"] == second[0]["id"]
    assert store.links("test")[0]["status"] == "stale"
