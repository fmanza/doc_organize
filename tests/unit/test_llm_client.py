"""Cliente único de IA (M4, G1): `LlmClient`, `settings_from_env` y `PromptRegistry`."""

import json

import httpx
import pytest

from doc_organize.ai import LlmClient, PromptRegistry, _http_client_base, legacy_variables, settings_from_env
from doc_organize.core.exceptions import (
    AiAuthError,
    AiConfigurationError,
    AiConnectionError,
    AiError,
    AiResponseError,
    AiStructuredOutputUnsupportedError,
)
from doc_organize.core.models import DEFAULT_MAX_TOKENS, AiSettings, TaskSettings, default_model_alias

SECRET = "Xq7#Secreto-9931"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}


def _reply(content: str = '{"ok": true}', **extra: object) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], **extra})


class _Proxy:
    """Proxy falso: responde con la cola dada y guarda las peticiones."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.queue = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.queue.pop(0) if self.queue else _reply()

    def bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests]


def _client(proxy: _Proxy, **settings: object) -> LlmClient:
    base = {"base_url": "https://proxy.test", "virtual_key": "sk-general", "rate_limit_retries": 0}
    return LlmClient(AiSettings(**(base | settings)), transport=httpx.MockTransport(proxy))  # type: ignore[arg-type]


async def _ask(client: LlmClient, content: str = "Responde JSON", task: str = "classify"):
    async with client:
        return await client.complete_json(task, [{"role": "user", "content": content}], schema=SCHEMA, parse=lambda data: bool(data["ok"]))  # type: ignore[arg-type]


# --- complete_json ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sends_strict_schema_with_the_task_model_key_and_tags() -> None:
    proxy = _Proxy(_reply(usage={"prompt_tokens": 12, "completion_tokens": 3}))
    client = _client(proxy, tasks={"classify": TaskSettings(model="modelo-c", virtual_key="sk-clasificar")}, tags=["proyecto:demo"])

    result = await _ask(client)

    body = proxy.bodies()[0]
    assert body["model"] == "modelo-c" and body["temperature"] == 0
    assert body["response_format"] == {"type": "json_schema", "json_schema": {"name": "classify", "strict": True, "schema": SCHEMA}}
    assert body["metadata"] == {"tags": ["doc_organize", "task:classify", "proyecto:demo"]}
    assert proxy.requests[0].headers["Authorization"] == "Bearer sk-clasificar"
    assert (result.value, result.model, result.response_format) == (True, "modelo-c", "json_schema")
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (12, 3)


@pytest.mark.asyncio
async def test_sends_the_task_response_token_limit() -> None:
    proxy = _Proxy()
    await _ask(_client(proxy))
    await _ask(_client(proxy, tasks={"classify": TaskSettings(model="m", max_tokens=300)}))

    assert [body["max_tokens"] for body in proxy.bodies()] == [DEFAULT_MAX_TOKENS["classify"], 300]


@pytest.mark.asyncio
async def test_default_model_is_the_recommended_alias_and_general_key() -> None:
    proxy = _Proxy()

    await _ask(_client(proxy), task="enrich")

    assert proxy.bodies()[0]["model"] == "doc-organize-enrich"
    assert proxy.requests[0].headers["Authorization"] == "Bearer sk-general"


@pytest.mark.asyncio
async def test_credentials_are_redacted_before_leaving() -> None:
    proxy = _Proxy()

    result = await _ask(_client(proxy), content=f"Acceso: password: {SECRET}")

    assert SECRET not in proxy.requests[0].content.decode("utf-8")
    assert "«REDACTADO»" in proxy.bodies()[0]["messages"][0]["content"]
    assert result.redacted == {"password": 1}


@pytest.mark.asyncio
async def test_credentials_are_redacted_in_content_made_of_parts() -> None:
    """El formato de contenido en partes (4.2.0): texto suelto, partes de texto y contenido anidado."""
    proxy = _Proxy()
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
    content = [
        {"type": "text", "text": f"password: {SECRET}"},
        image,
        f"clave = {SECRET}",
        {"type": "tool_result", "content": [{"type": "text", "text": f"pwd={SECRET}"}]},
        {"type": "tool_result", "content": f"contraseña: {SECRET}"},
    ]
    original = json.dumps(content)

    result = await _ask(_client(proxy), content=content)

    [sent] = [message["content"] for message in proxy.bodies()[0]["messages"]]
    assert SECRET not in json.dumps(proxy.bodies()[0], ensure_ascii=False)
    assert sent[0] == {"type": "text", "text": "password: «REDACTADO»"} and sent[1] == image
    assert result.redacted == {"password": 4}
    assert json.dumps(content) == original  # los mensajes de quien llama no se tocan


@pytest.mark.asyncio
async def test_without_redaction_the_text_goes_as_is() -> None:
    proxy = _Proxy()

    result = await _ask(_client(proxy, redact_credentials=False), content=f"password: {SECRET}")

    assert SECRET in proxy.bodies()[0]["messages"][0]["content"] and result.redacted == {}


@pytest.mark.asyncio
async def test_falls_back_once_to_json_object_and_remembers_it() -> None:
    proxy = _Proxy(httpx.Response(400, json={"error": "response_format not supported"}), _reply(), _reply())
    client = _client(proxy)

    async with client:
        first = await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])
        second = await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert [body["response_format"]["type"] for body in proxy.bodies()] == ["json_schema", "json_object", "json_object"]
    assert first.response_format == second.response_format == "json_object"


@pytest.mark.asyncio
async def test_400_also_without_schema_is_an_error() -> None:
    proxy = _Proxy(httpx.Response(400), httpx.Response(400))

    with pytest.raises(AiError, match="400"):
        await _ask(_client(proxy))


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["no es json", '{"otra": 1}', "[1, 2]"])
async def test_responses_are_always_validated(content: str) -> None:
    """La misma respuesta también en la repetición de G71 (3.1.0): sigue siendo un error."""
    with pytest.raises(AiResponseError):
        await _ask(_client(_Proxy(_reply(content), _reply(content))))


# --- G71: salida estructurada ignorada (3.1.0) -----------------------------------------------------------------------


def _schema_prompt(body: dict) -> str | None:
    """El mensaje del sistema con el esquema de G71, si la petición lo lleva."""
    contents = [message["content"] for message in body["messages"] if message["role"] == "system"]
    return next((content for content in contents if json.dumps(SCHEMA, ensure_ascii=False) in content), None)


@pytest.mark.asyncio
async def test_non_json_reply_is_repeated_once_with_the_schema_in_the_system_message() -> None:
    proxy = _Proxy(_reply("Claro: **ok** es verdadero."), _reply())
    messages = [{"role": "system", "content": "Clasifica"}, {"role": "user", "content": "Responde JSON"}]

    async with _client(proxy) as client:
        result = await client.complete_json("classify", messages, schema=SCHEMA, parse=lambda data: data["ok"])

    first, second = proxy.bodies()
    assert first["response_format"]["type"] == "json_schema"
    assert _schema_prompt(first) is None
    assert second["response_format"] == {"type": "json_object"}
    assert [message["role"] for message in second["messages"]] == ["system", "system", "user"]
    assert second["messages"][0]["content"] == "Clasifica"
    assert _schema_prompt(second) == second["messages"][1]["content"]
    assert (result.value, result.response_format, result.schema_in_prompt) == (True, "json_object", True)


@pytest.mark.asyncio
async def test_the_model_is_remembered_and_goes_straight_to_the_schema_in_the_prompt(caplog) -> None:
    proxy = _Proxy(_reply("respuesta-en-prosa"), _reply(), _reply())
    client = _client(proxy, tasks={"classify": TaskSettings(model="sin-formato")})

    async with client:
        await client.complete_json("classify", [{"role": "user", "content": "uno"}], schema=SCHEMA, parse=lambda data: data["ok"])
        second = await client.complete_json("classify", [{"role": "user", "content": "dos"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert len(proxy.requests) == 3
    assert second.schema_in_prompt is True
    assert proxy.bodies()[2]["response_format"] == {"type": "json_object"}
    assert _schema_prompt(proxy.bodies()[2])
    assert "sin-formato" in caplog.text
    assert "respuesta-en-prosa" not in caplog.text  # el aviso, sin el contenido


@pytest.mark.asyncio
async def test_still_not_json_is_unsupported_structured_output_without_the_reply() -> None:
    leaked = f"La clave es {SECRET}"
    proxy = _Proxy(_reply(leaked), _reply(leaked), _reply(leaked))
    client = _client(proxy, tasks={"classify": TaskSettings(model="markdown-siempre")})

    async with client:
        with pytest.raises(AiStructuredOutputUnsupportedError) as error:
            await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])
        with pytest.raises(AiStructuredOutputUnsupportedError):  # ya recordado: una sola petición más
            await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert isinstance(error.value, AiResponseError)
    assert (error.value.task, error.value.model) == ("classify", "markdown-siempre")
    assert SECRET not in str(error.value)
    assert "clave" not in str(error.value)
    assert len(proxy.requests) == 3


@pytest.mark.asyncio
async def test_a_reply_cut_by_max_tokens_is_not_retried_nor_remembered() -> None:
    cut = httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": tr'}, "finish_reason": "length"}]})
    proxy = _Proxy(cut, _reply())

    async with _client(proxy) as client:
        with pytest.raises(AiResponseError, match="max_tokens") as error:
            await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])
        result = await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert not isinstance(error.value, AiStructuredOutputUnsupportedError)
    assert len(proxy.requests) == 2
    assert result.response_format == "json_schema"
    assert result.schema_in_prompt is False


@pytest.mark.asyncio
async def test_a_cut_reported_as_stop_is_detected_by_completion_tokens() -> None:
    """Ollama informa `stop` aunque corte por `max_tokens` (comprobado con LiteLLM 1.110.1): cuenta `completion_tokens`."""
    cut = httpx.Response(
        200,
        json={"choices": [{"message": {"content": '{"ok": tr'}, "finish_reason": "stop"}], "usage": {"completion_tokens": 1024}},
    )
    proxy = _Proxy(cut)

    async with _client(proxy) as client:
        with pytest.raises(AiResponseError, match="max_tokens") as error:
            await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert not isinstance(error.value, AiStructuredOutputUnsupportedError)
    assert len(proxy.requests) == 1  # sin el reintento de G71


@pytest.mark.asyncio
async def test_below_max_tokens_a_non_json_stop_reply_still_retries() -> None:
    prose = httpx.Response(200, json={"choices": [{"message": {"content": "Claro: ok"}, "finish_reason": "stop"}], "usage": {"completion_tokens": 3}})
    proxy = _Proxy(prose, _reply())

    async with _client(proxy) as client:
        result = await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert result.schema_in_prompt is True
    assert len(proxy.requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ['```json\n{"ok": true}\n```', '\n```\n{"ok": true}\n```  \n'])
async def test_json_in_a_single_code_block_is_accepted_without_retrying(content: str) -> None:
    proxy = _Proxy(_reply(content))

    result = await _ask(_client(proxy))

    assert (result.value, result.schema_in_prompt, len(proxy.requests)) == (True, False, 1)


@pytest.mark.asyncio
async def test_text_around_a_code_block_is_not_json() -> None:
    proxy = _Proxy(_reply('Aquí va:\n```json\n{"ok": true}\n```'), _reply())

    result = await _ask(_client(proxy))

    assert result.schema_in_prompt is True
    assert len(proxy.requests) == 2


OWN_JSON = '```json\n{"respuesta": [{"afirmacion": "El corte duró dos horas", "fuente": "S1"}]}\n```'


@pytest.mark.asyncio
async def test_own_json_in_a_code_block_is_repeated_with_the_schema_and_remembered(caplog) -> None:
    """G74: Claude por GitHub Copilot ignora json_schema y escribe su propio JSON en una valla."""
    proxy = _Proxy(_reply(OWN_JSON), _reply('```json\n{"ok": true}\n```'), _reply())
    client = _client(proxy, tasks={"classify": TaskSettings(model="claude-copilot")})

    async with client:
        first = await client.complete_json("classify", [{"role": "user", "content": "uno"}], schema=SCHEMA, parse=lambda data: data["ok"])
        second = await client.complete_json("classify", [{"role": "user", "content": "dos"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert (first.value, first.response_format, first.schema_in_prompt) == (True, "json_object", True)
    assert second.schema_in_prompt is True
    assert len(proxy.requests) == 3  # la segunda llamada va directa con el esquema
    assert proxy.bodies()[0]["response_format"]["type"] == "json_schema"
    assert _schema_prompt(proxy.bodies()[1])
    assert _schema_prompt(proxy.bodies()[2])
    assert "claude-copilot" in caplog.text
    assert "afirmacion" not in caplog.text  # el aviso, sin el contenido


@pytest.mark.asyncio
async def test_own_json_in_a_code_block_that_still_fails_parse_is_a_response_error() -> None:
    proxy = _Proxy(_reply(OWN_JSON), _reply(OWN_JSON))

    with pytest.raises(AiResponseError, match="no cumple su esquema") as caught:
        await _ask(_client(proxy))

    assert not isinstance(caught.value, AiStructuredOutputUnsupportedError)
    assert len(proxy.requests) == 2


#: Lo que contestó Claude Sonnet 4.6 por GitHub Copilot a la prueba de conexión (2026-12-08), con el esquema ya en el
#: mensaje del sistema: una frase, el JSON en una valla y otra frase (G76).
CHATTY_JSON = '✅ **Conexión exitosa**\n\n```json\n{\n  "ok": true\n}\n```\n\nListo, la prueba de conexión fue exitosa.'


@pytest.mark.asyncio
async def test_json_in_a_code_block_between_sentences_counts_once_the_schema_is_in_the_prompt() -> None:
    """G76: con el esquema en el mensaje del sistema, vale el bloque de código aunque haya texto antes y después."""
    proxy = _Proxy(_reply(CHATTY_JSON), _reply(CHATTY_JSON))

    result = await _ask(_client(proxy))

    assert (result.value, result.response_format, result.schema_in_prompt) == (True, "json_object", True)
    assert len(proxy.requests) == 2
    assert _schema_prompt(proxy.bodies()[1])


@pytest.mark.asyncio
async def test_json_between_sentences_is_not_accepted_with_json_schema() -> None:
    """G76 solo en el paso 3: con json_schema, texto suelto alrededor del JSON es un modelo que ignora el formato."""
    proxy = _Proxy(_reply(CHATTY_JSON), _reply())

    result = await _ask(_client(proxy))

    assert result.schema_in_prompt is True
    assert len(proxy.requests) == 2


@pytest.mark.asyncio
async def test_the_first_code_block_with_json_wins() -> None:
    chatty = 'Primero un ejemplo:\n\n```\nno es JSON\n```\n\nY la respuesta:\n\n```json\n{"ok": true}\n```'
    proxy = _Proxy(_reply("Hola"), _reply(chatty))

    result = await _ask(_client(proxy))

    assert result.value is True


@pytest.mark.asyncio
async def test_sentences_with_a_code_block_that_is_not_json_are_still_unsupported() -> None:
    proxy = _Proxy(_reply("Hola"), _reply("Aquí va:\n\n```\nok = true\n```\n\nListo."))

    with pytest.raises(AiStructuredOutputUnsupportedError):
        await _ask(_client(proxy))

    assert len(proxy.requests) == 2


@pytest.mark.asyncio
async def test_json_without_a_code_block_that_fails_parse_is_not_repeated() -> None:
    proxy = _Proxy(_reply('{"respuesta": []}'))

    with pytest.raises(AiResponseError, match="no cumple su esquema"):
        await _ask(_client(proxy))

    assert len(proxy.requests) == 1


@pytest.mark.asyncio
async def test_400_fallback_and_schema_in_prompt_combine() -> None:
    proxy = _Proxy(httpx.Response(400), _reply("no"), _reply())

    result = await _ask(_client(proxy))

    assert [body["response_format"]["type"] for body in proxy.bodies()] == ["json_schema", "json_object", "json_object"]
    assert _schema_prompt(proxy.bodies()[1]) is None
    assert _schema_prompt(proxy.bodies()[2])
    assert result.schema_in_prompt is True


@pytest.mark.asyncio
async def test_broken_chat_format_is_still_a_plain_response_error() -> None:
    proxy = _Proxy(httpx.Response(200, json={"choices": []}), _reply())

    with pytest.raises(AiResponseError) as error:
        await _ask(_client(proxy))

    assert not isinstance(error.value, AiStructuredOutputUnsupportedError)
    assert len(proxy.requests) == 1


# --- deployment_model (3.1.0, H1) ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deployment_model_comes_from_the_litellm_header() -> None:
    chat = httpx.Response(
        200,
        json={"model": "doc-organize-classify", "choices": [{"message": {"content": '{"ok": true}'}}]},
        headers={"x-litellm-model-name": "qwen2.5:14b"},
    )
    vectors = httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]}, headers={"x-litellm-model-name": "bge-m3"})
    proxy = _Proxy(chat, vectors, _reply())

    async with _client(proxy) as client:
        answered = await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])
        embedded = await client.embed_detailed(["uno"])
        plain = await client.complete_json("classify", [{"role": "user", "content": "JSON"}], schema=SCHEMA, parse=lambda data: data["ok"])

    assert (answered.served_model, answered.deployment_model) == ("doc-organize-classify", "qwen2.5:14b")
    assert embedded.deployment_model == "bge-m3"
    assert plain.deployment_model is None


@pytest.mark.asyncio
async def test_rejected_key_is_an_auth_error() -> None:
    with pytest.raises(AiAuthError):
        await _ask(_client(_Proxy(httpx.Response(401))))


@pytest.mark.asyncio
async def test_rate_limit_is_retried(monkeypatch) -> None:
    async def no_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(_http_client_base.asyncio, "sleep", no_sleep)
    proxy = _Proxy(httpx.Response(429), _reply())

    result = await _ask(_client(proxy, rate_limit_retries=2))

    assert result.value is True
    assert len(proxy.requests) == 2


# --- complete_with_tools y embed -------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_complete_with_tools_returns_the_assistant_message() -> None:
    call = {"id": "1", "type": "function", "function": {"name": "buscar", "arguments": "{}"}}
    proxy = _Proxy(httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}}]}))
    tools = [{"type": "function", "function": {"name": "buscar", "parameters": {"type": "object"}}}]

    async with _client(proxy) as client:
        message, _ = await client.complete_with_tools("agent", [{"role": "user", "content": f"clave = {SECRET}"}], tools)

    assert message["tool_calls"] == [call]
    assert proxy.bodies()[0]["tools"] == tools
    assert SECRET not in proxy.requests[0].content.decode("utf-8")


@pytest.mark.asyncio
async def test_complete_with_tools_joins_choices_split_by_the_provider() -> None:
    """G75: GitHub Copilot devuelve con Claude el texto en una choice y los tool_calls en otra."""
    first = {"id": "a", "type": "function", "function": {"name": "buscar", "arguments": '{"consulta": "preaviso"}'}}
    second = {"id": "b", "type": "function", "function": {"name": "leer", "arguments": "{}"}}
    payload = {
        "choices": [
            {"finish_reason": "tool_calls", "message": {"role": "assistant", "content": "Voy a buscarlo.", "provider_specific_fields": {"x": 1}}},
            {"finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [first]}},
            {"finish_reason": "tool_calls", "message": {"role": "assistant", "content": "", "tool_calls": [second]}},
        ],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4},
    }
    proxy = _Proxy(httpx.Response(200, json=payload))

    async with _client(proxy) as client:
        message, usage = await client.complete_with_tools("agent", [{"role": "user", "content": "plazo"}], [])

    assert message["role"] == "assistant"
    assert message["content"] == "Voy a buscarlo."
    assert message["tool_calls"] == [first, second]
    assert message["provider_specific_fields"] == {"x": 1}
    assert (usage.prompt_tokens, usage.completion_tokens) == (9, 4)
    assert "tool_calls" not in payload["choices"][0]["message"]  # no modifica la respuesta


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{"choices": []}, {"choices": [{"finish_reason": "stop"}]}, {"error": "x"}, []])
async def test_complete_with_tools_without_any_message_is_a_response_error(payload: object) -> None:
    proxy = _Proxy(httpx.Response(200, json=payload))

    async with _client(proxy) as client:
        with pytest.raises(AiResponseError, match="no trae mensaje"):
            await client.complete_with_tools("agent", [{"role": "user", "content": "plazo"}], [])


@pytest.mark.asyncio
async def test_embed_keeps_order_redacts_and_checks_the_count() -> None:
    proxy = _Proxy(
        httpx.Response(200, json={"data": [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}]}),
        httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]}),
    )

    async with _client(proxy) as client:
        vectors = await client.embed(["uno", f"password: {SECRET}"])
        with pytest.raises(AiResponseError):
            await client.embed(["a", "b"])
        assert await client.embed([]) == []

    assert vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert proxy.bodies()[0]["model"] == "doc-organize-embed"
    assert SECRET not in proxy.requests[0].content.decode("utf-8")


# --- settings_from_env -----------------------------------------------------------------------------------------------


def test_settings_from_env_reads_the_2_0_variables() -> None:
    settings = settings_from_env(
        {
            "DOC_ORGANIZE_LITELLM_BASE_URL": "http://localhost:4000",
            "DOC_ORGANIZE_LITELLM_VIRTUAL_KEY": "sk-general",
            "DOC_ORGANIZE_LITELLM_MODEL_CLASSIFY": "qwen",
            "DOC_ORGANIZE_LITELLM_VIRTUAL_KEY_ENRICH": "sk-enrich",
        }
    )

    assert settings is not None
    assert (settings.model_for("classify"), settings.key_for("classify")) == ("qwen", "sk-general")
    assert (settings.model_for("enrich"), settings.key_for("enrich")) == ("doc-organize-enrich", "sk-enrich")


def test_without_base_url_there_is_no_ai_and_without_key_it_is_an_error() -> None:
    assert settings_from_env({}) is None
    with pytest.raises(AiConfigurationError, match="VIRTUAL_KEY"):
        settings_from_env({"DOC_ORGANIZE_LITELLM_BASE_URL": "http://x"})


def test_1_x_variables_fail_loudly_with_their_replacement() -> None:
    environ = {
        "DOC_ORGANIZE_LITELLM_BASE_URL": "http://x",
        "DOC_ORGANIZE_LITELLM_VIRTUAL_KEY": "k",
        "DOC_ORGANIZE_LITELLM_TAXONOMY_CLASSIFICATION_MODEL": "viejo",
        "DOC_ORGANIZE_LITELLM_ENRICHMENT_VIRTUAL_KEY": "k2",
    }

    with pytest.raises(AiConfigurationError) as error:
        settings_from_env(environ)

    message = str(error.value)
    assert "DOC_ORGANIZE_LITELLM_TAXONOMY_CLASSIFICATION_MODEL → DOC_ORGANIZE_LITELLM_MODEL_CLASSIFY" in message
    assert "DOC_ORGANIZE_LITELLM_ENRICHMENT_VIRTUAL_KEY → DOC_ORGANIZE_LITELLM_VIRTUAL_KEY_ENRICH" in message
    assert "k2" not in message and "viejo" not in message  # nunca los valores
    assert legacy_variables({"DOC_ORGANIZE_LITELLM_BASE_URL": "x"}) == {}  # la del proxy de 2.0 (y del uso) no es antigua


def test_keys_never_show_in_repr() -> None:
    settings = AiSettings(base_url="u", virtual_key="sk-general-secreta", tasks={"classify": TaskSettings(model="m", virtual_key="sk-tarea-secreta")})

    assert "secreta" not in repr(settings) and "secreta" not in str(settings)


# --- PromptRegistry --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("task", ["classify", "enrich", "taxonomy_design"])
def test_builtin_prompts_load_with_their_provenance(task: str) -> None:
    template = PromptRegistry().get(task)  # type: ignore[arg-type]

    provenance = template.provenance("modelo-x")
    assert (provenance.task, provenance.prompt_id, provenance.version, provenance.source, provenance.model) == (
        task,
        task,
        {"classify": "4"}.get(task, "2"),
        "builtin",
        "modelo-x",
    )
    assert len(provenance.sha256) == 64


def test_project_prompt_overrides_the_builtin_and_dollars_in_values_are_safe(tmp_path) -> None:
    folder = tmp_path / ".doc_organize" / "prompts"
    folder.mkdir(parents=True)
    (folder / "enrich.md").write_text("---\nid: enrich-vd\nversion: 3\n---\n## system\nDescribe.\n## user\n$title: $content\n", encoding="utf-8")

    template = PromptRegistry(tmp_path).get("enrich")
    messages = template.render(title="Coste", content="vale $100 y ${VAR}")

    assert (template.prompt_id, template.version, template.source) == ("enrich-vd", "3", "project")
    assert messages == [{"role": "system", "content": "Describe."}, {"role": "user", "content": "Coste: vale $100 y ${VAR}"}]


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("sin front matter", "front matter"),
        ("---\nid: x\n---\n## system\na\n## user\nb\n", "version"),
        ("---\nid: x\nversion: 1\n---\n## system\nsolo system\n", "secciones"),
    ],
)
def test_malformed_project_prompts_are_rejected(tmp_path, text: str, match: str) -> None:
    folder = tmp_path / ".doc_organize" / "prompts"
    folder.mkdir(parents=True)
    (folder / "classify.md").write_text(text, encoding="utf-8")

    with pytest.raises(AiConfigurationError, match=match):
        PromptRegistry(tmp_path).get("classify")


def test_missing_placeholder_and_unknown_task() -> None:
    with pytest.raises(AiConfigurationError, match="marcador"):
        PromptRegistry().get("classify").render(title="T")
    with pytest.raises(AiConfigurationError, match="no tiene el prompt"):
        PromptRegistry().get("agent")  # los agentes tienen prompts con nombre
    with pytest.raises(AiConfigurationError, match="no válido"):
        PromptRegistry().get("agent", "../classify")
    with pytest.raises(AiConfigurationError, match="desconocida"):
        PromptRegistry().get("otra")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_timeout_and_retries_per_task() -> None:
    """2.0.0: una tarea lenta (borrador, agente) puede tener su propio timeout y sus reintentos."""
    seen: list[float] = []

    def offline(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"]["read"])
        raise httpx.ConnectError("sin red")

    settings = AiSettings(
        base_url="https://proxy.test",
        virtual_key="sk-general",
        timeout_s=30,
        retries=0,
        retry_backoff_s=0,
        rate_limit_retries=0,
        tasks={"taxonomy_design": TaskSettings(model="lento", timeout_s=600, retries=2)},
    )
    with pytest.raises(AiConnectionError):
        await _ask(LlmClient(settings, transport=httpx.MockTransport(offline)), task="taxonomy_design")
    assert seen == [600, 600, 600]  # un intento y dos reintentos, con su timeout

    seen.clear()
    with pytest.raises(AiConnectionError):
        await _ask(LlmClient(settings, transport=httpx.MockTransport(offline)), task="classify")
    assert seen == [30]  # las demás tareas, con lo general
    assert (settings.timeout_for("enrich"), settings.retries_for("enrich"), settings.max_documents_for("enrich")) == (30, 0, None)


def test_default_model_alias() -> None:
    assert [default_model_alias(task) for task in ("classify", "taxonomy_design")] == ["doc-organize-classify", "doc-organize-taxonomy-design"]
    assert AiSettings(base_url="https://proxy.test", virtual_key="sk").model_for("agent") == default_model_alias("agent")
