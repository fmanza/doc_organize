"""Streaming de JSON de `LlmClient.stream_json` (3.4.0) y lectura de un JSON a medias (`parse_partial_json`)."""

import asyncio
import json
import logging

from contextlib import aclosing
from typing import Any

import httpx
import pytest

from doc_organize import LlmJsonEnd, LlmTextDelta, LlmUsage, parse_partial_json
from doc_organize.ai import LlmClient
from doc_organize.core.exceptions import AiAuthError, AiConnectionError, AiError, AiResponseError, AiStructuredOutputUnsupportedError
from doc_organize.core.models import TaskSettings
from tests.unit.test_llm_client_stream import DONE, KEY, LEAKED, MESSAGES, USAGE, _Body, _client, _delta, _event, _Proxy, _stream

SCHEMA = {
    "type": "object",
    "properties": {"status": {"type": "string"}, "claims": {"type": "array", "items": {"type": "string"}}},
    "required": ["status", "claims"],
    "additionalProperties": False,
}
ANSWER = {"status": "complete", "claims": ["El corte duró dos horas", "Lo reparó Eléctrica Norte"]}


def _parse(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("claims"), list):
        raise TypeError("no es una respuesta")
    return data


def _pieces(text: str, size: int = 7) -> list[bytes]:
    """`text` en trozos de `size` caracteres, como deltas; el último con `finish_reason: stop`."""
    parts = [text[i : i + size] for i in range(0, len(text), size)]
    return [_delta(part, finish_reason="stop" if i == len(parts) - 1 else None) for i, part in enumerate(parts)]


def _json_stream(value: Any = ANSWER, *, text: str | None = None, **kwargs: Any) -> httpx.Response:
    return _stream(*_pieces(text if text is not None else json.dumps(value, ensure_ascii=False)), USAGE, DONE, **kwargs)


async def _collect(client: LlmClient, messages: list[dict] = MESSAGES, **kwargs: Any) -> list[Any]:
    kwargs.setdefault("schema", SCHEMA)
    kwargs.setdefault("parse", _parse)
    async with client, aclosing(client.stream_json("answer", messages, **kwargs)) as events:
        return [event async for event in events]


async def _twice(client: LlmClient) -> list[list[Any]]:
    """Dos llamadas con el mismo cliente (lo que se recuerda vale para la segunda)."""
    results = []
    async with client:
        for _ in range(2):
            async with aclosing(client.stream_json("answer", MESSAGES, schema=SCHEMA, parse=_parse)) as events:
                results.append([event async for event in events])
    return results


def _format(proxy: _Proxy, index: int) -> str:
    return proxy.body(index)["response_format"]["type"]


# --- Camino feliz ----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deltas_carry_the_raw_json_and_the_end_the_validated_value() -> None:
    proxy = _Proxy(_json_stream())

    events = await _collect(_client(proxy))

    deltas, end = events[:-1], events[-1]
    assert all(isinstance(delta, LlmTextDelta) for delta in deltas)
    assert "".join(delta.text for delta in deltas) == json.dumps(ANSWER, ensure_ascii=False)
    assert end == LlmJsonEnd(
        task="answer",
        model="doc-organize-answer",
        value=ANSWER,
        text=json.dumps(ANSWER, ensure_ascii=False),
        response_format="json_schema",
        usage=LlmUsage(prompt_tokens=21, completion_tokens=4),
        finish_reason="stop",
        served_model="doc-organize-answer",
        deployment_model="qwen2.5:14b",
    )


@pytest.mark.asyncio
async def test_request_is_the_structured_one_streamed_with_usage() -> None:
    proxy = _Proxy(_json_stream())

    await _collect(_client(proxy), schema_name="grounded_answer")

    body = proxy.body()
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert body["temperature"] == 0
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "grounded_answer", "strict": True, "schema": SCHEMA},
    }
    assert body["messages"] == MESSAGES
    assert proxy.requests[0].headers["authorization"] == f"Bearer {KEY}"


@pytest.mark.asyncio
async def test_partial_reading_of_the_deltas_grows_towards_the_final_value() -> None:
    proxy = _Proxy(_json_stream())

    events = await _collect(_client(proxy))

    seen, received = [], ""
    for event in events[:-1]:
        received += event.text
        seen.append(parse_partial_json(received))
    assert seen[-1] == events[-1].value
    assert all(isinstance(value, dict) for value in seen[1:])


@pytest.mark.asyncio
async def test_leading_spaces_are_delivered_once_the_json_starts() -> None:
    proxy = _Proxy(_stream(_delta("  \n"), _delta(' {"status": "complete", '), _delta('"claims": []}', finish_reason="stop"), DONE))

    events = await _collect(_client(proxy))

    assert [event.text for event in events[:-1]] == ['  \n {"status": "complete", ', '"claims": []}']
    assert events[-1].value == {"status": "complete", "claims": []}


@pytest.mark.asyncio
async def test_a_code_block_is_cut_and_repeated_with_the_schema_where_it_counts_as_json(caplog) -> None:
    """G74: con json_schema, una valla es un modelo que ignora el formato (Claude por GitHub Copilot escribe ahí su
    propio JSON). Se corta antes de entregar nada; con el esquema en el mensaje del sistema, la valla vale."""
    own = _Body([_delta('```json\n{"respuesta": [{"afirmacion": "El corte duró dos horas"}]}\n```')], hang=True)
    fenced = "```json\n" + json.dumps(ANSWER, ensure_ascii=False) + "\n```"
    proxy = _Proxy(
        httpx.Response(200, stream=own, headers={"content-type": "text/event-stream"}), _json_stream(text=fenced), _json_stream(text=fenced)
    )

    with caplog.at_level(logging.WARNING, logger="doc_organize.ai.llm_client"):
        first, second = await _twice(_client(proxy))

    assert own.closed
    assert "".join(event.text for event in first[:-1]) == fenced  # nada de la primera respuesta
    assert first[-1].value == ANSWER
    assert first[-1].schema_in_prompt
    assert second[-1].value == ANSWER
    assert len(proxy.requests) == 3  # la segunda llamada va directa con el esquema
    assert _format(proxy, 0) == "json_schema"
    assert _format(proxy, 1) == _format(proxy, 2) == "json_object"
    assert "afirmacion" not in caplog.text


# --- Escalera de formatos --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_400_with_json_schema_falls_back_to_json_object_and_is_remembered() -> None:
    proxy = _Proxy(httpx.Response(400, json={"error": "json_schema not supported"}), _json_stream(), _json_stream())

    first, second = await _twice(_client(proxy))

    assert first[-1].response_format == "json_object"
    assert second[-1].response_format == "json_object"
    assert [_format(proxy, i) for i in range(3)] == ["json_schema", "json_object", "json_object"]
    assert proxy.body(1)["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_400_again_drops_stream_options_and_is_remembered() -> None:
    bad = httpx.Response(400, json={"error": "bad request"})
    proxy = _Proxy(bad, httpx.Response(400, json={"error": "stream_options"}), _json_stream(), _json_stream())

    first, second = await _twice(_client(proxy))

    assert first[-1].value == ANSWER
    assert second[-1].value == ANSWER
    assert "stream_options" in proxy.body(1)
    assert "stream_options" not in proxy.body(2)
    assert "stream_options" not in proxy.body(3)


@pytest.mark.asyncio
async def test_a_third_400_is_an_error() -> None:
    proxy = _Proxy(*(httpx.Response(400, json={"error": f"no {i}"}) for i in range(3)))

    with pytest.raises(AiError, match="HTTP 400"):
        await _collect(_client(proxy))


@pytest.mark.asyncio
async def test_text_that_does_not_start_as_json_is_cut_and_repeated_with_the_schema_in_the_prompt(caplog) -> None:
    """G71 en streaming: nada de la primera respuesta llega a quien itera y el stream se cierra en el acto."""
    markdown = _Body([_delta("## Respuesta\n\nEl corte duró dos horas.")], hang=True)
    proxy = _Proxy(httpx.Response(200, stream=markdown, headers={"content-type": "text/event-stream"}), _json_stream(), _json_stream())

    with caplog.at_level(logging.WARNING, logger="doc_organize.ai.llm_client"):
        first, second = await _twice(_client(proxy))

    assert markdown.closed
    assert "".join(event.text for event in first[:-1]) == json.dumps(ANSWER, ensure_ascii=False)
    assert first[-1].schema_in_prompt
    assert first[-1].response_format == "json_object"
    assert second[-1].schema_in_prompt
    assert len(proxy.requests) == 3  # la segunda llamada va directa con el esquema
    added = [message for message in proxy.body(1)["messages"] if message not in MESSAGES]
    assert len(added) == 1
    assert added[0]["role"] == "system"
    assert '"claims"' in added[0]["content"]
    assert proxy.body(1)["messages"].index(added[0]) == 1  # detrás del system inicial
    assert "El corte" not in caplog.text


@pytest.mark.asyncio
async def test_an_empty_reply_is_also_repeated_with_the_schema() -> None:
    proxy = _Proxy(_stream(_delta("", finish_reason="stop"), DONE), _json_stream())

    events = await _collect(_client(proxy))

    assert events[-1].schema_in_prompt
    assert len(proxy.requests) == 2


@pytest.mark.asyncio
async def test_still_not_json_with_the_schema_in_the_prompt_is_unsupported() -> None:
    proxy = _Proxy(_stream(_delta("Claro: el corte duró dos horas."), DONE), _stream(_delta("Dos horas.", finish_reason="stop"), DONE))

    with pytest.raises(AiStructuredOutputUnsupportedError) as caught:
        await _collect(_client(proxy))

    assert caught.value.task == "answer"
    assert caught.value.model == "doc-organize-answer"
    assert "horas" not in str(caught.value)
    assert len(proxy.requests) == 2


#: Una frase, el JSON en una valla y otra frase: Claude Sonnet 4.6 por GitHub Copilot con el esquema en el mensaje
#: del sistema (G76).
CHATTY = "✅ Aquí está la respuesta:\n\n```json\n" + json.dumps(ANSWER, ensure_ascii=False) + "\n```\n\n¿Algo más?"


@pytest.mark.asyncio
async def test_sentences_around_a_code_block_are_read_whole_once_the_schema_is_in_the_prompt() -> None:
    """G76: con el esquema en el sistema, una frase delante no corta el stream; no se entrega avance, sí la respuesta."""
    proxy = _Proxy(_stream(_delta("Claro, te explico."), DONE), _json_stream(text=CHATTY))

    events = await _collect(_client(proxy))

    assert len(events) == 1  # sin LlmTextDelta: el texto no era JSON desde el principio
    end = events[0]
    assert isinstance(end, LlmJsonEnd)
    assert end.value == ANSWER
    assert (end.schema_in_prompt, end.response_format) == (True, "json_object")
    assert len(proxy.requests) == 2


@pytest.mark.asyncio
async def test_a_remembered_model_with_sentences_around_the_json_also_works() -> None:
    proxy = _Proxy(_stream(_delta("Claro, te explico."), DONE), _json_stream(text=CHATTY), _json_stream(text=CHATTY))

    first, second = await _twice(_client(proxy))

    assert first[-1].value == ANSWER
    assert second[-1].value == ANSWER
    assert len(proxy.requests) == 3


@pytest.mark.asyncio
async def test_sentences_around_the_json_are_still_cut_with_json_schema() -> None:
    """G76 solo con el esquema en el sistema: con json_schema, la frase delante corta y se repite (G71)."""
    proxy = _Proxy(_json_stream(text=CHATTY), _json_stream())

    events = await _collect(_client(proxy))

    assert events[-1].schema_in_prompt
    assert "".join(event.text for event in events[:-1]) == json.dumps(ANSWER, ensure_ascii=False)
    assert len(proxy.requests) == 2


# --- Errores ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_text_that_starts_as_json_but_is_not_is_a_response_error_without_repeating() -> None:
    proxy = _Proxy(_json_stream(text='{"status": "complete", "claims": [} y más'))

    with pytest.raises(AiResponseError, match="empezó como JSON"):
        await _collect(_client(proxy))

    assert len(proxy.requests) == 1


@pytest.mark.asyncio
async def test_a_reply_cut_by_max_tokens_is_a_response_error() -> None:
    usage = _event({"choices": [], "usage": {"prompt_tokens": 21, "completion_tokens": 30}})
    proxy = _Proxy(_stream(*_pieces('{"status": "complete", "claims": ["El corte'), usage, DONE))

    with pytest.raises(AiResponseError, match="max_tokens"):
        await _collect(_client(proxy, tasks={"answer": TaskSettings(model="doc-organize-answer", virtual_key=KEY, max_tokens=30)}))

    assert len(proxy.requests) == 1


@pytest.mark.asyncio
async def test_json_that_fails_parse_is_a_response_error() -> None:
    proxy = _Proxy(_json_stream({"status": "complete", "claims": "no es una lista"}))

    with pytest.raises(AiResponseError, match="no cumple su esquema"):
        await _collect(_client(proxy))


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "error"), [(401, AiAuthError), (500, AiError)])
async def test_http_errors_before_the_stream(status: int, error: type[Exception]) -> None:
    proxy = _Proxy(httpx.Response(status, json={"error": LEAKED}))

    with pytest.raises(error) as caught:
        await _collect(_client(proxy))

    assert LEAKED not in str(caught.value)


@pytest.mark.asyncio
async def test_error_mid_stream_never_carries_the_provider_text() -> None:
    proxy = _Proxy(_stream(_delta('{"status": '), _event({"error": {"message": LEAKED, "code": 500, "type": "x"}}), DONE))

    with pytest.raises(AiError) as caught:
        await _collect(_client(proxy))

    assert LEAKED not in str(caught.value)


@pytest.mark.asyncio
async def test_a_stream_cut_before_finishing_is_a_connection_error() -> None:
    proxy = _Proxy(_stream(_delta('{"status": "comp')))

    with pytest.raises(AiConnectionError):
        await _collect(_client(proxy))


@pytest.mark.asyncio
async def test_break_inside_aclosing_closes_the_connection() -> None:
    body = _Body([_delta('{"status": '), _delta('"complete", ')], hang=True)
    proxy = _Proxy(httpx.Response(200, stream=body, headers={"content-type": "text/event-stream"}))
    client = _client(proxy)

    async with client, aclosing(client.stream_json("answer", MESSAGES, schema=SCHEMA, parse=_parse)) as events:
        async for _ in events:
            break

    assert body.closed


@pytest.mark.asyncio
async def test_cancelling_the_reader_closes_the_connection() -> None:
    body = _Body([_delta('{"status": ')], hang=True)
    proxy = _Proxy(httpx.Response(200, stream=body, headers={"content-type": "text/event-stream"}))
    client = _client(proxy)

    async def read() -> None:
        async with client, aclosing(client.stream_json("answer", MESSAGES, schema=SCHEMA, parse=_parse)) as events:
            async for _ in events:
                pass

    task = asyncio.create_task(read())
    await body.sent.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert body.closed


@pytest.mark.asyncio
async def test_redaction_is_reported_before_sending_and_applied() -> None:
    proxy = _Proxy(_json_stream())
    seen: list[tuple[dict[str, int], int]] = []
    messages = [{"role": "user", "content": f"Acceso: password: {LEAKED}"}]

    events = await _collect(_client(proxy), messages, on_redacted=lambda counts: seen.append((counts, len(proxy.requests))))

    assert seen == [({"password": 1}, 0)]  # antes de enviar
    assert events[-1].redacted == {"password": 1}
    assert LEAKED not in proxy.requests[0].content.decode("utf-8")


@pytest.mark.asyncio
async def test_empty_messages_are_rejected_without_calling() -> None:
    proxy = _Proxy()

    with pytest.raises(ValueError, match="al menos un mensaje"):
        await _collect(_client(proxy), [])

    assert proxy.requests == []


# --- parse_partial_json ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", None),
        ("   ", None),
        ("{", {}),
        ('{"claims": [{"text": "El corte dur', {"claims": [{"text": "El corte dur"}]}),
        ('{"claims": [{"te', {"claims": [{}]}),
        ('{"claims": [{"text":', {"claims": [{}]}),
        ('{"a": "x", "b": tr', {"a": "x"}),
        ('{"a": "x", "n": 1.', {"a": "x"}),
        ('{"a": "x\\', {"a": "x"}),
        ('{"a": "\\u00', {"a": ""}),
        ('{"a": "say \\"hi\\" and', {"a": 'say "hi" and'}),
        ("[1, 2, ", [1, 2]),
        ('{"a": [], "b": {"c": null', {"a": [], "b": {"c": None}}),
        ("```", None),
        ("```json", None),
        ('```json\n{"status": "comp', {"status": "comp"}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('{"a": 1}', {"a": 1}),
    ],
)
def test_parse_partial_json(text: str, expected: Any) -> None:
    assert parse_partial_json(text) == expected


def test_every_prefix_of_an_answer_reads_and_the_whole_is_exact() -> None:
    """Copilot escribe las claves en orden alfabético (`citations` antes que `text`): no puede depender del orden."""
    answer = {
        "claims": [{"citations": [{"quote": 'dice "dos" é \\ fin', "source_id": "S1"}], "kind": "documented", "text": "El corte duró"}],
        "clarification": None,
        "gaps": [],
        "n": -12.5e3,
        "ok": True,
        "status": "complete",
    }
    text = json.dumps(answer, ensure_ascii=True)

    unreadable = [index for index in range(1, len(text)) if parse_partial_json(text[:index]) is None]

    assert unreadable == []
    assert parse_partial_json(text) == answer
