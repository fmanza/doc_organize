"""Streaming de texto de `LlmClient.stream_text` (3.1.0, G66): SSE del LiteLLM Proxy 1.110 con un cuerpo simulado."""

import asyncio
import json
import logging

from collections.abc import AsyncIterator, Iterable
from contextlib import aclosing

import httpx
import pytest

from doc_organize import LlmStreamEnd, LlmStreamEvent, LlmTextDelta, LlmUsage
from doc_organize.ai import LlmClient, _http_client_base
from doc_organize.core.exceptions import AiAuthError, AiConnectionError, AiError, AiResponseError
from doc_organize.core.models import DEFAULT_MAX_TOKENS, AiSettings, TaskSettings

KEY = "sk-stream-Qv8#2207"
LEAKED = "sk-proveedor-Lw3#9184"  # con forma de clave: nunca debe salir en una excepción ni en el log
MESSAGES = [{"role": "system", "content": "Responde con citas"}, {"role": "user", "content": "¿Qué dice el acta?"}]


def _event(payload: object) -> bytes:
    return f"data: {json.dumps(payload)}\n\n".encode()


def _delta(text: str, *, finish_reason: str | None = None, model: str = "doc-organize-answer") -> bytes:
    return _event({"model": model, "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish_reason}]})


USAGE = _event({"model": "doc-organize-answer", "choices": [], "usage": {"prompt_tokens": 21, "completion_tokens": 4}})
DONE = b"data: [DONE]\n\n"


class _Body(httpx.AsyncByteStream):
    """Cuerpo SSE simulado: entrega `parts` y, con `hang`, se queda esperando. Sabe si se cerró la conexión."""

    def __init__(self, parts: Iterable[bytes], *, hang: bool = False) -> None:
        self.parts = list(parts)
        self.hang = hang
        self.closed = False
        self.sent = asyncio.Event()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for part in self.parts:
            yield part
        self.sent.set()
        if self.hang:
            await asyncio.Event().wait()

    async def aclose(self) -> None:
        self.closed = True


def _stream(*parts: bytes, hang: bool = False, model_header: str | None = "qwen2.5:14b") -> httpx.Response:
    headers = {"content-type": "text/event-stream"}
    if model_header is not None:
        headers["x-litellm-model-name"] = model_header
    return httpx.Response(200, stream=_Body(parts, hang=hang), headers=headers)


class _Proxy:
    """Proxy falso: responde con la cola dada (la última se repite) y guarda las peticiones."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def body(self, index: int = -1) -> dict:
        return json.loads(self.requests[index].content)


def _client(proxy: _Proxy | httpx.AsyncBaseTransport, **overrides: object) -> LlmClient:
    base: dict[str, object] = {
        "base_url": "https://proxy.test",
        "virtual_key": "sk-general",
        "rate_limit_retries": 0,
        "retries": 0,
        "tasks": {"answer": TaskSettings(model="doc-organize-answer", virtual_key=KEY)},
    }
    transport = proxy if isinstance(proxy, httpx.AsyncBaseTransport) else httpx.MockTransport(proxy)
    return LlmClient(AiSettings(**(base | overrides)), transport=transport)  # type: ignore[arg-type]


async def _collect(client: LlmClient, messages: list[dict] = MESSAGES, **kwargs: object) -> list[LlmStreamEvent]:
    async with client, aclosing(client.stream_text("answer", messages, **kwargs)) as events:  # type: ignore[arg-type]
        return [event async for event in events]


# --- Camino feliz ----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deltas_then_an_end_with_text_usage_and_models() -> None:
    proxy = _Proxy(_stream(_delta("El acta "), _delta("dice "), _delta("sí.", finish_reason="stop"), USAGE, DONE))

    events = await _collect(_client(proxy))

    assert events[:-1] == [LlmTextDelta("El acta "), LlmTextDelta("dice "), LlmTextDelta("sí.")]
    assert events[-1] == LlmStreamEnd(
        task="answer",
        model="doc-organize-answer",
        text="El acta dice sí.",
        usage=LlmUsage(prompt_tokens=21, completion_tokens=4),
        finish_reason="stop",
        served_model="doc-organize-answer",
        deployment_model="qwen2.5:14b",
    )
    assert [event.kind for event in events] == ["delta", "delta", "delta", "end"]


@pytest.mark.asyncio
async def test_request_has_stream_usage_redacted_messages_and_the_key_in_the_header() -> None:
    proxy = _Proxy(_stream(_delta("ok", finish_reason="stop"), DONE))
    seen: list[tuple[dict[str, int], int]] = []
    messages = [{"role": "user", "content": f"Acceso: password: {LEAKED}"}]

    events = await _collect(_client(proxy, tags=["proyecto:demo"]), messages, on_redacted=lambda counts: seen.append((counts, len(proxy.requests))))

    request = proxy.requests[0]
    body = proxy.body()
    assert (request.method, request.url.path, request.url.query) == ("POST", "/chat/completions", b"")
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in str(request.url)
    assert body["model"] == "doc-organize-answer"
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert (body["temperature"], body["max_tokens"]) == (0.0, DEFAULT_MAX_TOKENS["answer"])
    assert body["metadata"] == {"tags": ["doc_organize", "task:answer", "proyecto:demo"]}
    assert LEAKED not in request.content.decode("utf-8")
    assert "«REDACTADO»" in body["messages"][0]["content"]
    assert seen == [({"password": 1}, 0)]  # antes de enviar
    end = events[-1]
    assert isinstance(end, LlmStreamEnd)
    assert end.redacted == {"password": 1}


@pytest.mark.asyncio
async def test_explicit_max_tokens_and_temperature() -> None:
    proxy = _Proxy(_stream(_delta("ok", finish_reason="stop"), DONE))

    await _collect(_client(proxy), max_tokens=50, temperature=0.4)

    assert (proxy.body()["max_tokens"], proxy.body()["temperature"]) == (50, 0.4)


@pytest.mark.asyncio
async def test_pings_blank_lines_other_fields_and_multiline_data_are_handled() -> None:
    multiline = b'data: {"choices": [{"delta":\ndata:  {"content": "B"}}]}\n\n'
    raw = b": ping\n\nevent: message\nid: 7\n" + _delta("A") + b"\n\n: ping - 2026\n\n" + multiline + _delta("", finish_reason="stop") + DONE
    proxy = _Proxy(_stream(raw[:9], raw[9:40], raw[40:], model_header=None))  # partido en trozos arbitrarios

    events = await _collect(_client(proxy))

    assert events[:-1] == [LlmTextDelta("A"), LlmTextDelta("B")]
    end = events[-1]
    assert isinstance(end, LlmStreamEnd)
    assert (end.text, end.finish_reason, end.usage, end.deployment_model) == ("AB", "stop", LlmUsage(), None)


@pytest.mark.asyncio
async def test_finish_reason_without_done_is_a_complete_stream() -> None:
    proxy = _Proxy(_stream(_delta("fin", finish_reason="length")))

    events = await _collect(_client(proxy))

    assert isinstance(events[-1], LlmStreamEnd)
    assert events[-1].finish_reason == "length"


@pytest.mark.asyncio
@pytest.mark.parametrize(("max_tokens", "expected"), [(4, "length"), (5, "stop")])
async def test_stop_at_max_tokens_is_reported_as_length(max_tokens: int, expected: str) -> None:
    """Ollama informa `stop` aunque corte (LiteLLM 1.110.1): si `completion_tokens` llega a `max_tokens`, es `length`."""
    proxy = _Proxy(_stream(_delta("uno dos", finish_reason="stop"), USAGE, DONE))  # USAGE: 4 tokens de salida

    events = await _collect(_client(proxy), max_tokens=max_tokens)

    assert isinstance(events[-1], LlmStreamEnd)
    assert events[-1].finish_reason == expected


@pytest.mark.asyncio
async def test_wrapping_transport_sees_one_request_per_stream() -> None:
    class Counting(httpx.AsyncBaseTransport):
        def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
            self.inner = inner
            self.calls = 0

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            self.calls += 1
            return await self.inner.handle_async_request(request)

    proxy = _Proxy(_stream(_delta("a", finish_reason="stop"), DONE), _stream(_delta("b", finish_reason="stop"), DONE))
    transport = Counting(httpx.MockTransport(proxy))
    client = _client(transport)

    async with client:
        for _ in range(2):
            async with aclosing(client.stream_text("answer", MESSAGES)) as events:
                [event async for event in events]

    assert transport.calls == 2


# --- Errores antes del stream ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "error"), [(401, AiAuthError), (403, AiAuthError), (500, AiError)])
async def test_http_errors_before_the_stream(status: int, error: type[Exception]) -> None:
    proxy = _Proxy(httpx.Response(status, json={"error": {"message": f"clave {LEAKED} no válida"}}))

    with pytest.raises(error, match=str(status)) as raised:
        await _collect(_client(proxy))

    assert LEAKED not in str(raised.value)
    assert KEY not in str(raised.value)
    assert len(proxy.requests) == 1


@pytest.mark.asyncio
async def test_rate_limit_waits_for_retry_after_then_streams(monkeypatch) -> None:
    waits: list[float] = []

    async def no_sleep(delay: float) -> None:
        waits.append(delay)

    monkeypatch.setattr(_http_client_base.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(_http_client_base.AiHttpClientBase, "_now", staticmethod(lambda: 100.0))
    proxy = _Proxy(httpx.Response(429, headers={"Retry-After": "3"}), _stream(_delta("ok", finish_reason="stop"), DONE))

    events = await _collect(_client(proxy, rate_limit_retries=1))

    assert waits == [3.0]
    assert len(proxy.requests) == 2
    assert isinstance(events[-1], LlmStreamEnd)
    assert events[-1].text == "ok"


@pytest.mark.asyncio
async def test_network_error_opening_is_a_connection_error() -> None:
    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red")

    with pytest.raises(AiConnectionError, match="abriendo el stream"):
        await _collect(_client(httpx.MockTransport(offline)))


@pytest.mark.asyncio
async def test_400_with_stream_options_is_repeated_without_them_and_remembered(caplog) -> None:
    proxy = _Proxy(
        httpx.Response(400, json={"error": "stream_options not supported"}),
        _stream(_delta("uno", finish_reason="stop"), DONE),
        _stream(_delta("dos", finish_reason="stop"), DONE),
    )
    client = _client(proxy)

    async with client:
        for _ in range(2):
            async with aclosing(client.stream_text("answer", MESSAGES)) as events:
                last = [event async for event in events][-1]

    assert ["stream_options" in proxy.body(index) for index in range(3)] == [True, False, False]
    assert isinstance(last, LlmStreamEnd)
    assert last.text == "dos"
    assert last.usage == LlmUsage()
    assert "stream_options" in caplog.text


@pytest.mark.asyncio
async def test_400_also_without_stream_options_is_an_error_and_not_remembered() -> None:
    proxy = _Proxy(httpx.Response(400), httpx.Response(400), _stream(_delta("ok", finish_reason="stop"), DONE))
    client = _client(proxy)

    async with client:
        with pytest.raises(AiError, match="400"):
            async with aclosing(client.stream_text("answer", MESSAGES)) as events:
                [event async for event in events]
        async with aclosing(client.stream_text("answer", MESSAGES)) as events:
            [event async for event in events]

    assert ["stream_options" in proxy.body(index) for index in range(3)] == [True, False, True]


# --- Errores durante el stream ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("code", "error"), [("401", AiAuthError), (403, AiAuthError), ("500", AiError)])
async def test_error_mid_stream_has_code_and_type_but_never_the_provider_text(code: object, error: type[Exception]) -> None:
    failure = _event({"error": {"message": f"Proveedor: clave {LEAKED} rechazada", "type": "auth_error", "param": None, "code": code}})
    proxy = _Proxy(_stream(_delta("Hola"), failure, DONE))
    received: list[LlmStreamEvent] = []

    client = _client(proxy)
    with pytest.raises(error) as raised:
        async with client, aclosing(client.stream_text("answer", MESSAGES)) as events:
            async for event in events:
                received.append(event)

    message = str(raised.value)
    assert f"código {code}" in message
    assert "tipo auth_error" in message
    assert LEAKED not in message
    assert "Proveedor" not in message
    assert received == [LlmTextDelta("Hola")]
    assert type(raised.value) is error


@pytest.mark.asyncio
async def test_unsafe_error_code_and_type_are_left_out() -> None:
    failure = _event({"error": {"message": "x", "type": f"tipo con {LEAKED}", "code": "4" * 80}})

    with pytest.raises(AiError) as raised:
        await _collect(_client(_Proxy(_stream(failure, DONE))))

    assert type(raised.value) is AiError
    assert str(raised.value).endswith("con un error")


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [b"data: texto-suelto\n\n", b"data: [1, 2]\n\n"])
async def test_data_that_is_not_a_json_object_is_a_response_error(data: bytes) -> None:
    with pytest.raises(AiResponseError, match="fragmento") as raised:
        await _collect(_client(_Proxy(_stream(_delta("a"), data, DONE))))

    assert raised.value.__cause__ is None  # el fragmento no viaja con la excepción
    assert data.decode().removeprefix("data: ").strip() not in str(raised.value)


@pytest.mark.asyncio
async def test_a_stream_cut_before_finishing_is_a_connection_error() -> None:
    body = _Body([_delta("a medias")])
    proxy = _Proxy(httpx.Response(200, stream=body))

    with pytest.raises(AiConnectionError, match="antes de terminar"):
        await _collect(_client(proxy))

    assert body.closed


@pytest.mark.asyncio
async def test_network_error_while_reading_is_a_connection_error() -> None:
    class Broken(_Body):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield _delta("a")
            raise httpx.ReadError("conexión cortada")

    with pytest.raises(AiConnectionError, match="Error de red leyendo"):
        await _collect(_client(_Proxy(httpx.Response(200, stream=Broken([])))))


@pytest.mark.asyncio
async def test_silence_longer_than_chunk_timeout_is_a_connection_error_and_closes() -> None:
    response = _stream(_delta("a"), hang=True)
    body = response.stream
    proxy = _Proxy(response)

    with pytest.raises(AiConnectionError, match="sin datos"):
        await _collect(_client(proxy), chunk_timeout_s=0.05)

    assert isinstance(body, _Body)
    assert body.closed


# --- Cancelación y cierre --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancelling_the_reader_closes_the_connection() -> None:
    response = _stream(_delta("a"), hang=True)
    body = response.stream
    assert isinstance(body, _Body)
    first = asyncio.Event()

    async def read() -> None:
        async with _client(_Proxy(response)) as client:
            async for _event in client.stream_text("answer", MESSAGES, chunk_timeout_s=30):
                first.set()

    task = asyncio.create_task(read())
    await asyncio.wait_for(first.wait(), 5)
    await asyncio.wait_for(body.sent.wait(), 5)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert body.closed


@pytest.mark.asyncio
async def test_break_inside_aclosing_closes_the_connection() -> None:
    response = _stream(_delta("a"), _delta("b"), hang=True)
    body = response.stream
    assert isinstance(body, _Body)

    async with _client(_Proxy(response)) as client, aclosing(client.stream_text("answer", MESSAGES)) as events:
        async for event in events:
            assert event == LlmTextDelta("a")
            break
    assert body.closed


# --- Validación y logs -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("messages", "kwargs", "match"),
    [
        ([], {}, "al menos un mensaje"),
        (MESSAGES, {"max_tokens": 0}, "max_tokens"),
        (MESSAGES, {"chunk_timeout_s": 0}, "chunk_timeout_s"),
        (MESSAGES, {"chunk_timeout_s": float("inf")}, "chunk_timeout_s"),
        (MESSAGES, {"chunk_timeout_s": float("nan")}, "chunk_timeout_s"),
    ],
)
async def test_invalid_arguments_are_rejected_without_calling(messages: list[dict], kwargs: dict, match: str) -> None:
    proxy = _Proxy()

    with pytest.raises(ValueError, match=match):
        await _collect(_client(proxy), messages, **kwargs)

    assert proxy.requests == []


@pytest.mark.asyncio
async def test_logs_never_carry_the_messages_the_reply_or_the_key(caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="doc_organize")
    proxy = _Proxy(httpx.Response(400), _stream(_delta("respuesta-privada", finish_reason="stop"), DONE))
    messages = [{"role": "user", "content": "pregunta-privada"}]

    await _collect(_client(proxy), messages)

    ours = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("doc_organize"))
    assert "stream_options" in ours  # el aviso del modelo recordado
    for forbidden in ("pregunta-privada", "respuesta-privada", KEY, "proxy.test"):
        assert forbidden not in ours


def test_docstring_examples_run() -> None:
    """Los ejemplos de las docstrings de `llm_client` (el de `stream_text` incluido) y de la excepción de G71."""
    import doctest

    from doc_organize.ai import llm_client
    from doc_organize.core import exceptions

    assert doctest.testmod(llm_client).failed == 0
    assert doctest.testmod(exceptions).failed == 0
