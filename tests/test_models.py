import json
from dataclasses import replace

import httpx
import pytest

from learnforge.config import Endpoint, Settings
from learnforge.models import Budget, HTTPProvider, ModelRouter
from learnforge.retrieval import Retriever
from learnforge.store import Store, identity


def mock_http(monkeypatch, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(
        "learnforge.models.httpx.AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )


def test_budget_survives_restart_and_reserves_inflight_tokens(tmp_path):
    settings = Settings(home=tmp_path, max_model_calls=2, max_output_tokens=10)
    path = tmp_path / "budget.json"
    first = ModelRouter(settings, budget_path=path)
    assert first.budget.reserve(8) == 8
    second = ModelRouter(settings, budget_path=path)
    assert second.budget.calls == 1
    assert second.budget.reserve(8) == 2
    with pytest.raises(RuntimeError, match="budget"):
        second.budget.reserve(1)


async def test_openai_protocol_tool_calls_and_usage(monkeypatch):
    def handler(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-placeholder"
        assert body["model"] == "coder-test"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "inspect",
                            "tool_calls": [
                                {
                                    "id": "one",
                                    "type": "function",
                                    "function": {"name": "read_file", "arguments": '{"path":"a.py"}'},
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            },
        )

    mock_http(monkeypatch, handler)
    budget = Budget(3, 100)
    provider = HTTPProvider(
        Endpoint("https://example.invalid/v1", "coder-test", "test-placeholder"), budget, "coder"
    )
    response = await provider.chat_with_retry(messages=[{"role": "user", "content": "inspect"}])
    assert response.tool_calls[0].arguments == {"path": "a.py"}
    assert budget.output_tokens == 3 and budget.input_tokens == 10 and budget.reserved_tokens == 0


async def test_endpoint_errors_do_not_disclose_response_body(monkeypatch):
    mock_http(monkeypatch, lambda _: httpx.Response(401, text="private-response-body"))
    provider = HTTPProvider(
        Endpoint("https://example.invalid", "test", "secret-placeholder"), Budget(2, 100), "chat"
    )
    result = await provider.chat_with_retry(messages=[])
    assert result.finish_reason == "error"
    assert "401" in result.content
    assert "private-response-body" not in result.content
    assert "secret-placeholder" not in result.content


async def test_vision_failure_does_not_drop_images(monkeypatch):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(400, json={"error": "unsupported image"})

    mock_http(monkeypatch, handler)
    provider = HTTPProvider(Endpoint("https://example.invalid", "vision"), Budget(4, 100), "vision")
    result = await provider.chat_with_retry(
        messages=[
            {
                "role": "user",
                "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}],
            }
        ]
    )
    assert result.finish_reason == "error" and len(requests) == 1


async def test_deepseek_tool_request_can_disable_default_thinking(monkeypatch):
    def handler(request):
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"}
        assert body["model"] == "deepseek-flash" and body["tools"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "finished"}}]})

    mock_http(monkeypatch, handler)
    provider = HTTPProvider(
        Endpoint("https://api.deepseek.com", "deepseek-flash", thinking="disabled"), Budget(2, 100), "coder"
    )
    response = await provider.chat([{"role": "user", "content": "Continue"}], tools=[{"type": "function"}])
    assert response.content == "finished"


async def test_deepseek_planning_requests_json_output(monkeypatch, tmp_path):
    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert "tools" not in body
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"summary":"planned"}'}}]})

    mock_http(monkeypatch, handler)
    settings = Settings(home=tmp_path, chat=Endpoint("https://api.deepseek.com", "deepseek-flash"))
    plan = await ModelRouter(settings).complete("chat", "Return JSON.", "Plan a change.", json_output=True)
    assert json.loads(plan) == {"summary": "planned"}


async def test_embedding_response_reorders_by_index(monkeypatch, tmp_path):
    mock_http(
        monkeypatch,
        lambda _: httpx.Response(
            200, json={"data": [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}]}
        ),
    )
    settings = Settings(home=tmp_path, embed=Endpoint("https://example.invalid/v1", "embedding"))
    router = ModelRouter(settings)
    assert await router.embeddings(["one", "two"]) == [[1.0, 0.0], [0.0, 1.0]]
    assert router.budget.calls == 1 and router.budget.reserved_tokens == 0


async def test_embedding_invalid_coordinates_rejected(monkeypatch, tmp_path):
    mock_http(
        monkeypatch,
        lambda _: httpx.Response(200, json={"data": [{"index": 0, "embedding": ["nan", 1]}]}),
    )
    settings = Settings(home=tmp_path, embed=Endpoint("https://example.invalid/v1", "embedding"))
    with pytest.raises(ValueError, match="finite numeric"):
        await ModelRouter(settings).embeddings(["one"])


def test_dense_retrieval_filters_different_embedding_models(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    store = Store(tmp_path / "store.sqlite3")
    store.add_project("p", repo, [["true"]], ["*.py"])
    rows = [
        {
            "id": identity(key),
            "project": "p",
            "source": key,
            "kind": "document",
            "location": "p1",
            "text": "irrelevant lexical words",
            "version": "v",
        }
        for key in ("old", "new")
    ]
    store.put_chunks(rows)
    with store.connect() as db:
        for row in rows:
            db.execute(
                "UPDATE chunks SET embedding=? WHERE id=?",
                (json.dumps({"key": row["source"], "vector": [1, 0]}), row["id"]),
            )
    hits = Retriever(store).search("p", "semantic query", query_vector=[1, 0], embedding_key="new")
    assert [h["source"] for h in hits] == ["new"]
    # A provider can change its default dimension without changing the model name.
    # Text search still works while the incompatible vectors are ignored.
    hits = Retriever(store).search("p", "irrelevant", query_vector=[1, 0, 0], embedding_key="new")
    assert hits and all("dense" not in hit["retrieval"]["channels"] for hit in hits)


def test_role_configuration_inherits_only_coder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for key in (
        "LF_CHAT_API_KEY_FILE",
        "LF_CHAT_THINKING",
        "LF_CODER_BASE_URL",
        "LF_CODER_MODEL",
        "LF_CODER_API_KEY",
        "LF_CODER_API_KEY_FILE",
        "LF_CODER_THINKING",
        "LF_VISION_BASE_URL",
        "LF_VISION_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LF_CHAT_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LF_CHAT_MODEL", "chat")
    settings = Settings.load()
    assert settings.coder == settings.chat
    assert not settings.vision.configured
    assert "api_key" not in repr(settings.chat)


def test_key_file_and_thinking_inheritance(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for role in ("CHAT", "CODER"):
        for suffix in ("BASE_URL", "MODEL", "API_KEY", "API_KEY_FILE", "THINKING"):
            monkeypatch.delenv(f"LF_{role}_{suffix}", raising=False)
    key = tmp_path / "private.key"
    key.write_text("file-placeholder\n")
    monkeypatch.setenv("LF_CHAT_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("LF_CHAT_MODEL", "deepseek-flash")
    monkeypatch.setenv("LF_CHAT_API_KEY_FILE", str(key))
    monkeypatch.setenv("LF_CHAT_THINKING", "disabled")
    settings = Settings.load()
    assert settings.chat.api_key == "file-placeholder" and settings.coder == settings.chat
    monkeypatch.setenv("LF_CHAT_API_KEY", "inline-placeholder")
    monkeypatch.setenv("LF_CODER_BASE_URL", "https://another.invalid")
    settings = Settings.load()
    assert settings.chat.api_key == "inline-placeholder"
    assert not settings.coder.api_key and not settings.coder.thinking


def test_model_identity_changes_with_embedding_endpoint(tmp_path):
    settings = Settings(home=tmp_path, embed=Endpoint("https://one.invalid", "same"))
    assert (
        ModelRouter(settings).embedding_key
        != ModelRouter(replace(settings, embed=Endpoint("https://two.invalid", "same"))).embedding_key
    )
