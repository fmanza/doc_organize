"""Recuento de tokens de una petición (`LlmClient.count_tokens`, 3.0.0, G70) sobre `POST /utils/token_counter`."""

import json

import httpx
import pytest

from doc_organize import TokenCount
from doc_organize.ai import LlmClient
from doc_organize.core.exceptions import AiAuthError, AiError, AiResponseError
from doc_organize.core.models import AiSettings, TaskSettings

SECRET = "sk-count-Zr8#5512"
MESSAGES = [{"role": "system", "content": "Responde con citas"}, {"role": "user", "content": "¿Qué dice el acta?"}]
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def _counted(total: object = 120, **extra: object) -> httpx.Response:
    body = {"total_tokens": total, "request_model": "respuestas", "model_used": "qwen2.5", "tokenizer_type": "openai_tokenizer"}
    return httpx.Response(200, json=body | extra)


class _Proxy:
    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]

    def body(self, index: int = -1) -> dict:
        return json.loads(self.requests[index].content)


def _settings(**overrides: object) -> AiSettings:
    base: dict[str, object] = {
        "base_url": "https://proxy.test",
        "virtual_key": "sk-general",
        "rate_limit_retries": 0,
        "retries": 0,
        "tasks": {"answer": TaskSettings(model="respuestas", virtual_key=SECRET)},
    }
    return AiSettings(**(base | overrides))  # type: ignore[arg-type]


async def _count(proxy: _Proxy, messages: list[dict] = MESSAGES, **kwargs: object) -> TokenCount:
    async with LlmClient(_settings(), transport=httpx.MockTransport(proxy)) as client:
        return await client.count_tokens("answer", messages, **kwargs)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_counts_with_the_task_model_and_key_in_the_header() -> None:
    proxy = _Proxy(_counted(count_source="local_estimate"))

    count = await _count(proxy)

    request = proxy.requests[0]
    assert (request.method, request.url.path, request.url.query) == ("POST", "/utils/token_counter", b"")
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    assert SECRET not in str(request.url)
    assert proxy.body() == {"model": "respuestas", "messages": MESSAGES}
    assert count == TokenCount(
        task="answer",
        model="respuestas",
        total_tokens=120,
        model_used="qwen2.5",
        tokenizer_type="openai_tokenizer",
        count_source="local_estimate",
    )
    assert count.from_provider is False


@pytest.mark.asyncio
async def test_messages_are_redacted_as_complete_json_would_send_them() -> None:
    proxy = _Proxy(_counted())
    leaked = "ghp_" + "a" * 36

    count = await _count(proxy, [{"role": "user", "content": f"token {leaked}"}])

    assert leaked not in proxy.requests[0].content.decode()
    assert count.redacted and sum(count.redacted.values()) == 1


@pytest.mark.asyncio
async def test_tools_and_schema_are_sent_like_the_real_call() -> None:
    proxy = _Proxy(_counted())
    tools = [{"type": "function", "function": {"name": "buscar", "parameters": {"type": "object"}}}]

    await _count(proxy, tools=tools, schema=SCHEMA, schema_name="respuesta")

    body = proxy.body()
    assert body["tools"] == tools
    assert body["response_format"] == {"type": "json_schema", "json_schema": {"name": "respuesta", "strict": True, "schema": SCHEMA}}


@pytest.mark.asyncio
async def test_schema_uses_json_object_once_the_model_rejected_json_schema() -> None:
    chat_ok = httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})
    proxy = _Proxy(httpx.Response(400, json={"error": "no schema"}), chat_ok, _counted())

    async with LlmClient(_settings(), transport=httpx.MockTransport(proxy)) as client:
        await client.complete_json("answer", MESSAGES, schema=SCHEMA, parse=lambda data: data["ok"])
        await client.count_tokens("answer", MESSAGES, schema=SCHEMA)

    assert proxy.body()["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_schema_goes_in_the_system_message_once_the_model_ignored_it() -> None:
    """3.1.0, G71: para un modelo recordado se cuenta lo que de verdad se envía (esquema en `system` y `json_object`)."""
    markdown = httpx.Response(200, json={"choices": [{"message": {"content": "**ok**"}}]})
    chat_ok = httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})
    proxy = _Proxy(markdown, chat_ok, _counted())

    async with LlmClient(_settings(), transport=httpx.MockTransport(proxy)) as client:
        await client.complete_json("answer", MESSAGES, schema=SCHEMA, parse=lambda data: data["ok"])
        await client.count_tokens("answer", MESSAGES, schema=SCHEMA)

    chat, counted = proxy.body(1), proxy.body(2)
    assert counted["response_format"] == {"type": "json_object"}
    assert counted["messages"] == chat["messages"]
    assert len(counted["messages"]) == len(MESSAGES) + 1
    assert json.dumps(SCHEMA, ensure_ascii=False) in counted["messages"][1]["content"]


@pytest.mark.asyncio
async def test_call_endpoint_goes_in_the_query_and_provider_counts_are_exact() -> None:
    proxy = _Proxy(_counted(total=118, count_source="provider", tokenizer_type="anthropic_api"))

    count = await _count(proxy, call_endpoint=True)

    assert proxy.requests[0].url.params["call_endpoint"] == "true"
    assert (count.total_tokens, count.from_provider) == (118, True)


@pytest.mark.asyncio
async def test_fields_the_proxy_does_not_give_are_none() -> None:
    proxy = _Proxy(httpx.Response(200, json={"total_tokens": 0, "model_used": "", "tokenizer_type": 3}))

    count = await _count(proxy)

    assert (count.total_tokens, count.model_used, count.tokenizer_type, count.count_source) == (0, None, None, None)


@pytest.mark.asyncio
async def test_empty_messages_are_rejected_without_calling() -> None:
    proxy = _Proxy(_counted())

    with pytest.raises(ValueError, match="al menos un mensaje"):
        await _count(proxy, [])
    assert proxy.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("total", [None, "120", 12.5, True, -1])
async def test_missing_or_invalid_total_is_a_response_error(total: object) -> None:
    with pytest.raises(AiResponseError, match="total_tokens"):
        await _count(_Proxy(_counted(total=total)))


@pytest.mark.asyncio
async def test_failed_count_flagged_by_the_proxy_is_a_response_error() -> None:
    with pytest.raises(AiResponseError, match="no pudo contar"):
        await _count(_Proxy(_counted(total=0, error=True, error_message="rate limited", status_code=429)))


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [httpx.Response(200, content=b"<html>"), httpx.Response(200, json=[1, 2])])
async def test_non_object_responses_are_response_errors(response: httpx.Response) -> None:
    with pytest.raises(AiResponseError, match="/utils/token_counter"):
        await _count(_Proxy(response))


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "error"), [(400, AiError), (401, AiAuthError), (403, AiAuthError), (404, AiError), (503, AiError)])
async def test_http_errors_do_not_leak_the_key(status: int, error: type[Exception]) -> None:
    with pytest.raises(error) as excinfo:
        await _count(_Proxy(httpx.Response(status, json={"error": "no"})))

    assert SECRET not in str(excinfo.value)
    assert "/utils/token_counter" in str(excinfo.value)
