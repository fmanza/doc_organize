"""
Cliente único de IA (2.0.0, G1): todo lo que doc_organize envía a un modelo sale por aquí.

Sustituye a los cuatro clientes de 1.x. Un solo punto de salida permite aplicar a todas las tareas lo mismo:

- **Redacción** de credenciales de cada mensaje antes de enviarlo (D7), con el recuento de lo redactado en el resultado.
- **Salida estructurada**: `json_schema` estricto con el esquema de la tarea (p. ej. un `enum` con los slugs de cada eje);
  si el proxy no lo admite (HTTP 400), se cae **una vez** a `json_object` y se recuerda para ese modelo. Si el modelo
  ignora el formato en silencio y responde con algo que no es JSON (3.1.0, G71), se repite **una vez** con el esquema en
  un mensaje del sistema y se recuerda; si sigue sin ser JSON, `AiStructuredOutputUnsupportedError`. La respuesta se
  **valida siempre** con el esquema (en Python), también tras las caídas.
- **Streaming de texto** (`stream_text`, 3.1.0, G66) con el uso final y cancelación limpia, y de **JSON**
  (`stream_json`, 3.4.0): la escalera de formatos de `complete_json`, con el JSON en bruto según llega y el valor
  validado al final.
- **Reintentos** de transporte y ante 429/503 (`AiHttpClientBase`, D5) y `metadata.tags` para el proxy.
- **Modelo y clave por tarea** (`AiSettings`).
- **Capacidades del modelo** de una tarea (`model_info`, 2.16.0), según `GET /model/info` del proxy.
- **Recuento de tokens** de una petición antes de enviarla (`count_tokens`, 3.0.0), según `POST /utils/token_counter`.
- **Modelo del despliegue** (`deployment_model`, 3.1.0): LiteLLM reescribe el campo `model` de la respuesta al alias
  pedido, así que el modelo real se lee de la cabecera `x-litellm-model-name`.
"""

import asyncio
import json
import math
import re

from collections import Counter
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Final, Literal, Self

import httpx

from doc_organize.ai._http_client_base import AiHttpClientBase
from doc_organize.ai.cache import AiResultCache, cache_key
from doc_organize.core.exceptions import AiAuthError, AiConnectionError, AiError, AiResponseError, AiStructuredOutputUnsupportedError
from doc_organize.core.models import EMBEDDING_TASKS, AiSettings, AiTask
from doc_organize.security.credentials import redact_credentials
from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

ResponseFormat = Literal["json_schema", "json_object"]
Message = dict[str, Any]

#: Cabecera del LiteLLM Proxy con el modelo del despliegue que respondió (el `model` del cuerpo es el alias, H1).
DEPLOYMENT_MODEL_HEADER: Final = "x-litellm-model-name"

#: Ruta del chat (OpenAI) en el LiteLLM Proxy.
_CHAT_COMPLETIONS: Final = "/chat/completions"

#: Mensaje del sistema de la repetición de `complete_json` cuando el modelo ignora el formato (G71).
_SCHEMA_PROMPT: Final = (
    "Responde solo con un objeto JSON válido que cumpla este esquema JSON, sin texto antes ni después y sin bloques de código:\n{schema}"
)

#: Cómo empieza un texto que puede ser JSON en `stream_json` (objeto, lista o la valla de un bloque de código).
_JSON_STARTS: Final = frozenset("{[`")

#: Una respuesta que es entera un bloque de código Markdown (```json … ```): se acepta su contenido como JSON (D-2).
_FENCED_JSON: Final = re.compile(r"\A\s*```[A-Za-z]*[ \t]*\r?\n(?P<body>.*?)\r?\n[ \t]*```\s*\Z", re.DOTALL)

#: Un bloque de código Markdown en cualquier parte del texto (G76): solo se busca con el esquema en el mensaje del
#: sistema, cuando el modelo escribe una frase antes o después del JSON.
_EMBEDDED_FENCE: Final = re.compile(r"```[A-Za-z]*[ \t]*\r?\n(?P<body>.*?)\r?\n[ \t]*```", re.DOTALL)

#: `type` y `code` de un error del proxy que pueden ir en un mensaje: cortos y sin espacios (nunca texto libre).
_SAFE_ERROR_TOKEN: Final = re.compile(r"\A[A-Za-z0-9_.-]{1,64}\Z")


@dataclass(frozen=True)
class _Reply:
    """Respuesta JSON del proxy y el modelo del despliegue que dicen sus cabeceras (interno)."""

    payload: Any
    deployment_model: str | None = None


class _NotJson:
    """Marca de `_json_content`: la respuesta trae texto, pero no es JSON (interno)."""


_NOT_JSON: Final = _NotJson()


@dataclass(frozen=True)
class LlmUsage:
    """Tokens de una llamada, según el proxy (`None` si no los informa)."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass(frozen=True)
class LlmResult[T]:
    """Resultado validado de `LlmClient.complete_json`.

    Attributes:
        value (T): La respuesta ya validada (lo que devuelve `parse`).
        model (str): Modelo pedido para la tarea.
        response_format (str): `json_schema` o `json_object` (si el modelo no admite el esquema).
        usage (LlmUsage): Tokens de la llamada.
        redacted (dict[str, int]): Credenciales redactadas por regla en lo enviado (sin valores).
        cached (bool): Si salió de la caché de resultados (`AiResultCache`), sin llamar al modelo.
        served_model (str | None): Modelo que dice la respuesta que contestó (campo `model`), 2.2.0; `None` si no lo
            dice o salió de la caché. LiteLLM (1.110) reescribe ese campo al alias pedido: el modelo real está en
            `deployment_model`.
        schema_in_prompt (bool): Si el esquema fue en un mensaje del sistema porque el modelo ignora `json_schema`
            (3.1.0, G71); entonces `response_format` es `json_object`. `False` si salió de la caché.
        deployment_model (str | None): Modelo del despliegue que respondió según la cabecera `x-litellm-model-name`
            del LiteLLM Proxy (3.1.0); `None` si no la trae o salió de la caché.
    """

    value: T
    model: str
    response_format: ResponseFormat
    usage: LlmUsage = field(default_factory=LlmUsage)
    redacted: dict[str, int] = field(default_factory=dict)
    cached: bool = False
    served_model: str | None = None
    schema_in_prompt: bool = False
    deployment_model: str | None = None


@dataclass(frozen=True)
class EmbeddingResult:
    """Resultado de `LlmClient.embed_detailed` (2.2.0).

    Attributes:
        vectors (list[list[float]]): Un vector por texto, en el mismo orden.
        model (str): Modelo pedido para la tarea.
        served_model (str | None): Modelo que dice la respuesta que contestó, si lo dice.
        deployment_model (str | None): Modelo del despliegue según la cabecera `x-litellm-model-name` (3.1.0), si la trae.
    """

    vectors: list[list[float]]
    model: str
    served_model: str | None = None
    deployment_model: str | None = None

    @property
    def dimension(self) -> int | None:
        """Dimensión de los vectores (`None` sin vectores)."""
        return len(self.vectors[0]) if self.vectors else None


@dataclass(frozen=True)
class ModelInfo:
    """Capacidades del modelo de una tarea según el LiteLLM Proxy (`LlmClient.model_info`, 2.16.0).

    Cada campo es `None` si el proxy no lo dice (o no lo dice para todos los despliegues del alias). Son los datos que
    el proxy tiene configurados o de su mapa de modelos, no una medida: un modelo local puede tener una ventana efectiva
    menor (Ollama corta en silencio con un `num_ctx` pequeño), así que conviene comparar `LlmUsage.prompt_tokens` con lo
    estimado tras cada llamada.

    Attributes:
        task (AiTask): Tarea consultada.
        model (str): Alias (o modelo) configurado para la tarea, el que se buscó.
        deployments (int): Despliegues del proxy con ese nombre que ve la clave de la tarea; `0` = el proxy no lo lista
            para esa clave (todos los demás campos son `None`).
        max_input_tokens (int | None): Ventana de entrada, en tokens.
        max_output_tokens (int | None): Salida máxima, en tokens.
        supports_function_calling (bool | None): Si admite herramientas (function calling).
        supports_response_schema (bool | None): Si admite salida estructurada con esquema (`json_schema`).

    Example:
        >>> info = ModelInfo(task="answer", model="doc-organize-answer", deployments=1, max_input_tokens=128000)
        >>> info.found, info.supports_function_calling
        (True, None)
    """

    task: AiTask
    model: str
    deployments: int = 0
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    supports_function_calling: bool | None = None
    supports_response_schema: bool | None = None

    @property
    def found(self) -> bool:
        """Si el proxy lista el modelo para la clave de la tarea."""
        return self.deployments > 0


@dataclass(frozen=True)
class TokenCount:
    """Tokens de entrada de una petición según el LiteLLM Proxy (`LlmClient.count_tokens`, 3.0.0, G70).

    Es el recuento del proxy, no una llamada al modelo: no gasta tokens. Cuánto fiarse lo dicen `count_source` y
    `tokenizer_type`. `"provider"` es la API de recuento del proveedor (con `call_endpoint=True`) y es exacto. Con
    `"local_estimate"` el proxy cuenta en local: con el tokenizador del modelo si lo conoce (`huggingface_tokenizer`, o
    `openai_tokenizer` para modelos de OpenAI) y, si no, con el de OpenAI (cl100k) como aproximación. Un modelo local
    (Ollama) suele caer en esa aproximación, así que conviene seguir comparando con `LlmUsage.prompt_tokens`.

    Attributes:
        task (AiTask): Tarea contada.
        model (str): Alias (o modelo) configurado para la tarea, el que se envió.
        total_tokens (int): Tokens de entrada (mensajes, herramientas y el formato de chat que el proxy sepa añadir).
        model_used (str | None): Modelo para el que contó el proxy (el del despliegue detrás del alias, sin el prefijo
            del proveedor), si lo dice.
        tokenizer_type (str | None): Tokenizador usado según el proxy (p. ej. `openai_tokenizer`,
            `huggingface_tokenizer`), si lo dice.
        count_source (str | None): De dónde sale el recuento según el proxy (`provider`, `token_count_model` o
            `local_estimate`); `None` si el proxy no lo dice (versiones anteriores de LiteLLM).
        redacted (dict[str, int]): Credenciales redactadas por regla en lo enviado (sin valores), como en `LlmResult`.

    Example:
        >>> count = TokenCount(task="answer", model="doc-organize-answer", total_tokens=1830, count_source="provider")
        >>> count.from_provider, count.total_tokens
        (True, 1830)
    """

    task: AiTask
    model: str
    total_tokens: int
    model_used: str | None = None
    tokenizer_type: str | None = None
    count_source: str | None = None
    redacted: dict[str, int] = field(default_factory=dict)

    @property
    def from_provider(self) -> bool:
        """Si lo contó la API de recuento del proveedor (exacto) y no una estimación local del proxy."""
        return self.count_source == "provider"


@dataclass(frozen=True)
class LlmTextDelta:
    """Un trozo de texto de `LlmClient.stream_text` (3.1.0, G66), en el orden en que llega.

    Attributes:
        text (str): El texto nuevo; nunca vacío.
        kind (str): Siempre `"delta"`, para distinguirlo de `LlmStreamEnd` sin `isinstance`.

    Example:
        >>> LlmTextDelta("Hola").kind
        'delta'
    """

    text: str
    kind: Literal["delta"] = "delta"


@dataclass(frozen=True)
class LlmStreamEnd:
    """Último evento de `LlmClient.stream_text` (3.1.0, G66): el texto entero, el uso y el modelo que respondió.

    Llega siempre al final de un stream que termina bien; si algo falla, en su lugar hay una excepción.

    Attributes:
        task (AiTask): Tarea de la llamada.
        model (str): Alias (o modelo) configurado para la tarea, el que se envió.
        text (str): Todo el texto recibido, unido.
        usage (LlmUsage): Tokens de la llamada según el último fragmento de uso del proxy; cada campo es `None` si no
            lo dio (p. ej. con un proveedor que no admite `stream_options`).
        finish_reason (str | None): Por qué terminó el modelo (`stop`, `length`…), si lo dijo.
        served_model (str | None): Campo `model` de los fragmentos. LiteLLM (1.110) lo reescribe al alias pedido.
        deployment_model (str | None): Modelo del despliegue según la cabecera `x-litellm-model-name`, si la trae.
        redacted (dict[str, int]): Credenciales redactadas por regla en lo enviado (sin valores), como en `LlmResult`.
        kind (str): Siempre `"end"`.

    Example:
        >>> end = LlmStreamEnd(task="answer", model="doc-organize-answer", text="Hola", finish_reason="stop")
        >>> end.kind, end.usage.completion_tokens
        ('end', None)
    """

    task: AiTask
    model: str
    text: str
    usage: LlmUsage = field(default_factory=LlmUsage)
    finish_reason: str | None = None
    served_model: str | None = None
    deployment_model: str | None = None
    redacted: dict[str, int] = field(default_factory=dict)
    kind: Literal["end"] = "end"


LlmStreamEvent = LlmTextDelta | LlmStreamEnd
"""Evento de `LlmClient.stream_text` (3.1.0, G66): varios `LlmTextDelta` y, al final, un `LlmStreamEnd`."""


@dataclass(frozen=True)
class LlmJsonEnd[T]:
    """Último evento de `LlmClient.stream_json` (3.4.0): el valor validado, el texto recibido y lo que se sabe de la llamada.

    Llega siempre al final de un stream que termina bien y con un JSON que pasa `parse`; si no, en su lugar hay una
    excepción.

    Attributes:
        task (AiTask): Tarea de la llamada.
        model (str): Alias (o modelo) configurado para la tarea, el que se envió.
        value (T): La respuesta validada (lo que devuelve `parse`), como `LlmResult.value`.
        text (str): El JSON recibido, en bruto (la unión de los `LlmTextDelta`).
        response_format (str): `json_schema` o `json_object`, como en `LlmResult`.
        usage (LlmUsage): Tokens de la llamada según el último fragmento de uso del proxy (`None` si no lo dio).
        finish_reason (str | None): Por qué terminó el modelo, si lo dijo.
        served_model (str | None): Campo `model` de los fragmentos. LiteLLM (1.110) lo reescribe al alias pedido.
        deployment_model (str | None): Modelo del despliegue según la cabecera `x-litellm-model-name`, si la trae.
        redacted (dict[str, int]): Credenciales redactadas por regla en lo enviado (sin valores).
        schema_in_prompt (bool): Si el esquema fue en un mensaje del sistema porque el modelo ignora `json_schema`
            (G71), como en `LlmResult`.
        kind (str): Siempre `"end"`.

    Example:
        >>> end = LlmJsonEnd(task="answer", model="doc-organize-answer", value={"ok": True}, text='{"ok": true}')
        >>> end.kind, end.response_format, end.value
        ('end', 'json_schema', {'ok': True})
    """

    task: AiTask
    model: str
    value: T
    text: str
    response_format: ResponseFormat = "json_schema"
    usage: LlmUsage = field(default_factory=LlmUsage)
    finish_reason: str | None = None
    served_model: str | None = None
    deployment_model: str | None = None
    redacted: dict[str, int] = field(default_factory=dict)
    schema_in_prompt: bool = False
    kind: Literal["end"] = "end"


LlmJsonStreamEvent = LlmTextDelta | LlmJsonEnd[Any]
"""Evento de `LlmClient.stream_json` (3.4.0): varios `LlmTextDelta` con el JSON en bruto y, al final, un `LlmJsonEnd`."""


class _NotJsonStart:
    """Marca de `_json_stream_events`: lo primero que escribe el modelo no es JSON (interno)."""


_NOT_JSON_START: Final = _NotJsonStart()


@dataclass
class _StreamState:
    """Lo acumulado de un stream de `stream_text` (interno)."""

    parts: list[str] = field(default_factory=list)
    usage: LlmUsage = field(default_factory=LlmUsage)
    finish_reason: str | None = None
    served_model: str | None = None
    done: bool = False

    def consume(self, chunk: dict[str, Any]) -> str:
        """Guarda lo que trae `chunk` (formato OpenAI) y devuelve su texto nuevo (`""` si no trae)."""
        if self.served_model is None:
            self.served_model = _served_model(chunk)
        if isinstance(chunk.get("usage"), dict):
            self.usage = _usage(chunk)
        choices = chunk.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        self.finish_reason = _text_field(choice, "finish_reason") or self.finish_reason
        delta = choice.get("delta")
        text = delta.get("content") if isinstance(delta, dict) else None
        if not isinstance(text, str) or not text:
            return ""
        self.parts.append(text)
        return text


class LlmClient:
    """Cliente único del LiteLLM Proxy para todas las tareas de IA (2.0.0).

    Example:
        >>> import asyncio, httpx
        >>> from doc_organize.core.models import AiSettings
        >>> def proxy(request):  # un proxy falso
        ...     return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})
        >>> async def main():
        ...     settings = AiSettings(base_url="https://proxy.test", virtual_key="sk-x")
        ...     async with LlmClient(settings, transport=httpx.MockTransport(proxy)) as client:
        ...         result = await client.complete_json(
        ...             "classify", [{"role": "user", "content": "Responde JSON"}],
        ...             schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
        ...             parse=lambda data: data["ok"],
        ...         )
        ...     return result.value, result.response_format
        >>> asyncio.run(main())
        (True, 'json_schema')
    """

    def __init__(self, settings: AiSettings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self._http = AiHttpClientBase(
            base_url=settings.base_url,
            timeout_s=settings.timeout_s,
            logger=logger,
            auth_error_cls=AiAuthError,
            connection_error_cls=AiConnectionError,
            generic_error_cls=AiError,
            transport=transport,
            retries=settings.retries,
            backoff_s=settings.retry_backoff_s,
            rate_limit_retries=settings.rate_limit_retries,
            max_retry_wait_s=settings.max_retry_wait_s,
        )
        #: Modelos que han rechazado `json_schema` en esta sesión: se les pide `json_object` directamente.
        self._no_schema: set[str] = set()
        #: Modelos que ignoraron la salida estructurada en esta sesión (G71): el esquema va en un mensaje del sistema.
        self._schema_in_prompt: set[str] = set()
        #: Modelos que rechazaron `stream_options` en esta sesión (G66): sus streams van sin uso final.
        self._no_stream_usage: set[str] = set()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None) -> None:
        await self._http.__aexit__(exc_type, exc, traceback)

    def model_for(self, task: AiTask) -> str:
        """El modelo de `task` según la configuración."""
        return self.settings.model_for(task)

    async def complete_json[T](
        self,
        task: AiTask,
        messages: Sequence[Message],
        *,
        schema: dict[str, Any],
        parse: Callable[[Any], T],
        schema_name: str | None = None,
        on_redacted: Callable[[dict[str, int]], None] | None = None,
        cache: AiResultCache | None = None,
    ) -> LlmResult[T]:
        """Pide una respuesta JSON para `task` y la valida.

        Escalera de formatos (G71, 3.1.0):

        1. `json_schema` estricto (o `json_object`, si el modelo ya dio HTTP 400 con él en esta sesión).
        2. HTTP 400 → `json_object`, una vez, y se recuerda para el modelo.
        3. La respuesta trae texto que no es JSON → una sola repetición con `json_object` y el esquema en un mensaje del
           sistema; se recuerda para el modelo, cuyas llamadas siguientes empiezan aquí (`LlmResult.schema_in_prompt`).
        4. Sigue sin ser JSON → `AiStructuredOutputUnsupportedError`.

        Una respuesta que es entera un bloque de código Markdown (```` ```json … ``` ````) cuenta como JSON. Si además
        no pasa `parse`, el modelo ignoró el formato pedido y escribió su propio JSON (Claude por GitHub Copilot): se
        repite una vez con el esquema en el mensaje del sistema y se recuerda, como en el paso 3 (G74, 3.4.2). En ese
        paso 3, si el modelo escribe una frase antes o después del bloque de código, vale el primer bloque con JSON
        (G76, 3.4.4); en el paso 1 no, para no aceptar texto suelto de un modelo que sí respeta `json_schema`. Una
        respuesta cortada por `max_tokens` (`finish_reason == "length"`) no se repite ni marca el modelo: es un
        `AiResponseError`. El JSON sin bloque de código que no pasa `parse` tampoco se repite.

        Args:
            task: Tarea (elige modelo y clave).
            messages: Mensajes `system`/`user`; su texto se redacta antes de enviarlo si `redact_credentials`.
            schema: Esquema JSON de la respuesta: se envía como `json_schema` estricto.
            parse: Valida y convierte el JSON recibido (lanza `ValueError`/`TypeError`/`KeyError` si no vale).
            schema_name: Nombre del esquema para el proxy (por defecto, la tarea).
            on_redacted: Recibe lo redactado (recuento por regla) **antes** de enviar, aunque la llamada falle después:
                así quien llama puede anotarlo por documento (`Context.credential_findings`). No se llama si el
                resultado sale de la caché (no se envía nada).
            cache: Caché de resultados: si ya tiene esta petición exacta (`cache_key_for`), se devuelve sin llamar
                (`LlmResult.cached`), validada otra vez; si no, se guarda la respuesta tras validarla.

        Returns:
            `LlmResult` con el valor validado, el formato usado, los tokens y lo redactado.

        Raises:
            AiAuthError: Clave rechazada (401/403).
            AiConnectionError: Red o timeout, tras los reintentos.
            AiStructuredOutputUnsupportedError: El modelo no devuelve JSON ni con el esquema en el mensaje del sistema
                (es un `AiResponseError`).
            AiResponseError: La respuesta no tiene el formato de chat, se cortó por `max_tokens` o no pasa `parse`.
            AiError: Cualquier otro error del proxy.
        """
        model = self.model_for(task)
        sent, redacted = self._redact(messages)
        key = cache_key(task, model, sent, schema, redacted=self.settings.redact_credentials) if cache is not None else None
        if cache is not None and key is not None:
            cached = self._from_cache(task, model, cache, key, parse)
            if cached is not None:
                return cached
        if redacted and on_redacted is not None:
            on_redacted(redacted)
        reply, response_format, data, value, in_prompt = await self._structured_reply(task, model, sent, schema, schema_name or task, parse)
        if cache is not None and key is not None:
            cache.put(key, data, response_format=response_format)
        return LlmResult(
            value=value,
            model=model,
            response_format=response_format,
            usage=_usage(reply.payload),
            redacted=redacted,
            served_model=_served_model(reply.payload),
            schema_in_prompt=in_prompt,
            deployment_model=reply.deployment_model,
        )

    async def _structured_reply[T](
        self, task: AiTask, model: str, sent: list[Message], schema: dict[str, Any], schema_name: str, parse: Callable[[Any], T]
    ) -> tuple[_Reply, ResponseFormat, Any, T, bool]:
        """Pasos 1–4 de `complete_json` (G71, G74): la respuesta, su formato, su JSON, el valor validado y si el esquema
        fue en `system`.

        Lo último sale de esta llamada y no del conjunto `_schema_in_prompt`, que otra llamada a la vez puede cambiar.
        """
        if model not in self._schema_in_prompt:
            reply, response_format = await self._chat_with_fallback(task, model, sent, schema, schema_name)
            data = self._json_content(task, reply.payload, self.settings.max_tokens_for(task))
            if not isinstance(data, _NotJson):
                if not _is_fenced(reply.payload):
                    return reply, response_format, data, self._parse(task, data, parse), False
                try:
                    return reply, response_format, data, self._parse(task, data, parse), False
                except AiResponseError:
                    reason = "devolvió JSON propio en un bloque de código"  # G74
            else:
                reason = "no devolvió JSON"
            self._schema_in_prompt.add(model)
            # Sin el contenido de la respuesta: puede traer texto de los documentos.
            logger.warning(
                "El modelo '%s' de '%s' %s con %s: se repite con el esquema en el mensaje del sistema", model, task, reason, response_format
            )
        reply = await self._chat_schema_in_prompt(task, model, sent, schema, schema_name)
        data = self._json_content(task, reply.payload, self.settings.max_tokens_for(task), embedded=True)
        if isinstance(data, _NotJson):
            raise _unsupported(task, model)
        return reply, "json_object", data, self._parse(task, data, parse), True

    async def _chat_schema_in_prompt(self, task: AiTask, model: str, sent: list[Message], schema: dict[str, Any], schema_name: str) -> _Reply:
        """Paso 3 de `complete_json` (G71): `json_object` con el esquema en un mensaje del sistema."""
        reply = await self._chat(task, model, _with_schema_prompt(sent, schema), self._format("json_object", schema, schema_name))
        if reply is None:  # no ocurre: el 400 solo se admite con `json_schema`
            raise AiError(f"El LiteLLM Proxy rechazó la petición de '{task}' (HTTP 400)")
        return reply

    def _from_cache[T](self, task: AiTask, model: str, cache: AiResultCache, key: str, parse: Callable[[Any], T]) -> LlmResult[T] | None:
        """El resultado guardado para `key`, validado otra vez; `None` si no está o ya no es válido."""
        hit = cache.get(key)
        if hit is None:
            return None
        data, stored_format = hit
        response_format: ResponseFormat = "json_object" if stored_format == "json_object" else "json_schema"
        try:
            return LlmResult(value=self._parse(task, data, parse), model=model, response_format=response_format, cached=True)
        except AiResponseError:
            logger.warning("Una entrada de la caché de IA de '%s' ya no es válida: se vuelve a preguntar", task)
            return None

    async def _chat_with_fallback(
        self, task: AiTask, model: str, sent: list[Message], schema: dict[str, Any], schema_name: str
    ) -> tuple[_Reply, ResponseFormat]:
        """Pide `json_schema` estricto; si el proxy lo rechaza (400), cae **una vez** a `json_object` y lo recuerda."""
        response_format: ResponseFormat = "json_object" if model in self._no_schema else "json_schema"
        reply = await self._chat(task, model, sent, self._format(response_format, schema, schema_name))
        if reply is None:
            self._no_schema.add(model)
            logger.warning("El modelo '%s' no admite la salida json_schema estricta: se usa json_object con validación", model)
            response_format = "json_object"
            reply = await self._chat(task, model, sent, self._format(response_format, schema, schema_name))
            if reply is None:
                raise AiError(f"El LiteLLM Proxy rechazó la petición de '{task}' (HTTP 400)")
        return reply, response_format

    def cache_key_for(self, task: AiTask, messages: Sequence[Message], schema: dict[str, Any]) -> str:
        """La clave de caché que tendría esta petición (con los mensajes ya redactados), sin enviar nada."""
        sent, _ = self._redact(messages)
        return cache_key(task, self.model_for(task), sent, schema, redacted=self.settings.redact_credentials)

    async def complete_with_tools(self, task: AiTask, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> tuple[Message, LlmUsage]:
        """Una vuelta de conversación con herramientas (agentes, M8): el mensaje del asistente, con `tool_calls` si las
        pide, y los tokens. El texto de los mensajes se redacta igual que en `complete_json`.

        Nunca se piden varias respuestas (`n`), así que varias `choices` son una sola repartida: GitHub Copilot
        devuelve con Claude el texto en la primera y los `tool_calls` en otra. Se unen en un mensaje: el de la primera
        `choice`, con el primer texto que haya y todos los `tool_calls` en orden (G75, 3.4.2).

        Raises:
            AiAuthError, AiConnectionError, AiError: Como `complete_json`; `AiResponseError` si no hay mensaje.
        """
        model = self.model_for(task)
        sent, _ = self._redact(messages)
        body: dict[str, Any] = {"model": model, "messages": sent, "tools": list(tools), "temperature": 0}
        max_tokens = self.settings.max_tokens_for(task)
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        payload = (await self._post(task, _CHAT_COMPLETIONS, body)).payload
        return _assistant_message(task, payload), _usage(payload)

    async def embed(self, texts: Sequence[str], *, task: AiTask = "embed") -> list[list[float]]:
        """Embeddings de `texts`, redactados antes de enviarlos y en el mismo orden.

        Args:
            texts: Textos.
            task: Tarea de embeddings (`EMBEDDING_TASKS`): `embed` (contexto, por defecto) o `dedup` (2.2.0, duplicados
                por contenido, con su propio modelo y clave).

        Raises:
            ValueError: `task` no es de embeddings.
            AiAuthError, AiConnectionError, AiError: Como `complete_json`; `AiResponseError` si faltan vectores.
        """
        return (await self.embed_detailed(texts, task=task)).vectors

    async def embed_detailed(self, texts: Sequence[str], *, task: AiTask = "embed") -> EmbeddingResult:
        """Como `embed`, con el modelo pedido y el que dice la respuesta que contestó (2.2.0, para probar un modelo).

        Raises:
            ValueError: `task` no es de embeddings.
            AiAuthError: Como en `embed`.
            AiConnectionError: Como en `embed`.
            AiResponseError: Como en `embed`.
        """
        if task not in EMBEDDING_TASKS:
            raise ValueError(f"'{task}' no es una tarea de embeddings")
        model = self.model_for(task)
        if not texts:
            return EmbeddingResult(vectors=[], model=model)
        inputs = [redact_credentials(text).text if self.settings.redact_credentials else text for text in texts]
        reply = await self._post(task, "/embeddings", {"model": model, "input": inputs})
        payload = reply.payload
        try:
            data = sorted(payload["data"], key=lambda item: item["index"])
            vectors = [[float(value) for value in item["embedding"]] for item in data]
        except (KeyError, TypeError, ValueError) as exc:
            raise AiResponseError("La respuesta de embeddings no tiene el formato esperado") from exc
        if len(vectors) != len(texts):
            raise AiResponseError(f"Se pidieron {len(texts)} embeddings y llegaron {len(vectors)}")
        return EmbeddingResult(vectors=vectors, model=model, served_model=_served_model(payload), deployment_model=reply.deployment_model)

    async def model_info(self, task: AiTask) -> ModelInfo:
        """Capacidades del modelo de `task` según `GET /model/info` del LiteLLM Proxy (2.16.0, L-22).

        Busca, entre los modelos que el proxy lista para la clave de la tarea (en la cabecera, nunca en la URL), los de
        nombre (`model_name`) igual al modelo configurado (`model_for`): `/model/info` no filtra por nombre, solo por id
        de despliegue. De cada uno lee `model_info.max_input_tokens`, `max_output_tokens`, `supports_function_calling`
        y `supports_response_schema` (los de `config.yaml` del proxy, si los tiene, o los de su mapa de modelos). Con
        varios despliegues, un campo solo se da si lo dicen todos: el menor de los números y `True` solo si todos lo
        admiten. No usa el `max_tokens` del proxy, que en LiteLLM unas veces es la salida y otras la ventana.

        Returns:
            `ModelInfo`; con `deployments == 0` si el proxy no lista el modelo para esa clave.

        Raises:
            AiAuthError: Clave rechazada (401/403).
            AiConnectionError: Red o timeout, tras los reintentos.
            AiResponseError: La respuesta no es JSON o no trae la lista `data`.
            AiError: Cualquier otro error del proxy (p. ej. 404 si no tiene `/model/info`).

        Example:
            >>> import asyncio, httpx
            >>> from doc_organize.core.models import AiSettings
            >>> def proxy(request):
            ...     return httpx.Response(200, json={"data": [{"model_name": "doc-organize-answer", "model_info": {
            ...         "max_input_tokens": 128000, "max_output_tokens": 16384,
            ...         "supports_function_calling": True, "supports_response_schema": True}}]})
            >>> async def main():
            ...     settings = AiSettings(base_url="https://proxy.test", virtual_key="sk-x")
            ...     async with LlmClient(settings, transport=httpx.MockTransport(proxy)) as client:
            ...         return await client.model_info("answer")
            >>> info = asyncio.run(main())
            >>> info.max_input_tokens, info.max_output_tokens, info.supports_response_schema
            (128000, 16384, True)
        """
        model = self.model_for(task)
        response = await self._http._request(
            "GET",
            "/model/info",
            headers={"Authorization": f"Bearer {self.settings.key_for(task)}"},
            retries=self.settings.retries_for(task),
            timeout=self.settings.timeout_for(task),
            timeout_message=f"Timeout consultando /model/info del LiteLLM Proxy para '{task}'",
            connection_message=f"Error de red consultando /model/info del LiteLLM Proxy para '{task}'",
            auth_message=f"El LiteLLM Proxy rechazó la clave de '{task}' en /model/info (HTTP {{status_code}})",
            error_message=f"El LiteLLM Proxy devolvió HTTP {{status_code}} en /model/info para '{task}'",
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise AiResponseError(f"La respuesta de /model/info para '{task}' no es JSON") from exc
        entries = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(entries, Mapping):  # el proxy con un solo modelo (`litellm --model`) devuelve un objeto
            entries = [entries]
        if not isinstance(entries, list):
            raise AiResponseError(f"La respuesta de /model/info para '{task}' no trae la lista 'data'")
        infos: list[Mapping[str, Any]] = []
        for entry in entries:
            if isinstance(entry, Mapping) and entry.get("model_name") == model:
                info = entry.get("model_info")
                infos.append(info if isinstance(info, Mapping) else {})
        return ModelInfo(
            task=task,
            model=model,
            deployments=len(infos),
            max_input_tokens=_common_limit(infos, "max_input_tokens"),
            max_output_tokens=_common_limit(infos, "max_output_tokens"),
            supports_function_calling=_common_flag(infos, "supports_function_calling"),
            supports_response_schema=_common_flag(infos, "supports_response_schema"),
        )

    async def count_tokens(
        self,
        task: AiTask,
        messages: Sequence[Message],
        *,
        tools: Sequence[dict[str, Any]] | None = None,
        schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        call_endpoint: bool = False,
    ) -> TokenCount:
        """Tokens de entrada de una petición de `task` según `POST /utils/token_counter` del LiteLLM Proxy (3.0.0, G70).

        Cuenta lo que se enviaría: los mensajes redactados igual que en `complete_json` y `complete_with_tools`, con el
        modelo configurado (`model_for`) y la clave de la tarea en la cabecera, nunca en la URL. No llama al modelo ni
        gasta tokens. Sirve para saber, antes de llamar, si el contexto cabe en la ventana (`model_info`) y, después,
        para detectar un truncado comparando con `LlmUsage.prompt_tokens`.

        Args:
            task: Tarea (elige modelo y clave).
            messages: Mensajes, como en `complete_json`; no puede estar vacío.
            tools: Herramientas, como en `complete_with_tools`, si la llamada las lleva.
            schema: Esquema de `complete_json`, si la llamada lo lleva: se envía el mismo `response_format` que
                enviaría `complete_json` (`json_schema` estricto, o `json_object` si el modelo ya lo rechazó en esta
                sesión). Si el modelo ya ignoró la salida estructurada en esta sesión (3.1.0, G71), también el mensaje del
                sistema con el esquema. El proxy decide si cuenta el `response_format`.
            schema_name: Nombre del esquema, como en `complete_json` (por defecto, la tarea).
            call_endpoint: Pedir al proxy la API de recuento del proveedor (Anthropic, Google, etc.) en vez de su
                tokenizador local; si el proveedor no la tiene, el proxy estima en local. `TokenCount.count_source`
                dice qué hizo.

        Returns:
            `TokenCount` con el total y lo que el proxy diga del tokenizador.

        Raises:
            ValueError: `messages` está vacío.
            AiAuthError: Clave rechazada (401/403).
            AiConnectionError: Red o timeout, tras los reintentos.
            AiResponseError: La respuesta no es JSON, no trae `total_tokens` entero o el proxy marca el recuento como
                fallido (`error`).
            AiError: Cualquier otro error del proxy (p. ej. 400 si no puede contar ese contenido, o 404 si no tiene
                `/utils/token_counter`).

        Example:
            >>> import asyncio, httpx
            >>> from doc_organize.core.models import AiSettings
            >>> def proxy(request):
            ...     return httpx.Response(200, json={"total_tokens": 42, "request_model": "doc-organize-answer",
            ...         "model_used": "qwen2.5", "tokenizer_type": "openai_tokenizer", "count_source": "local_estimate"})
            >>> async def main():
            ...     settings = AiSettings(base_url="https://proxy.test", virtual_key="sk-x")
            ...     async with LlmClient(settings, transport=httpx.MockTransport(proxy)) as client:
            ...         return await client.count_tokens("answer", [{"role": "user", "content": "Hola"}])
            >>> count = asyncio.run(main())
            >>> count.total_tokens, count.tokenizer_type, count.from_provider
            (42, 'openai_tokenizer', False)
        """
        if not messages:
            raise ValueError("count_tokens necesita al menos un mensaje")
        model = self.model_for(task)
        sent, redacted = self._redact(messages)
        body: dict[str, Any] = {"model": model, "messages": sent}
        if tools is not None:
            body["tools"] = list(tools)
        if schema is not None:
            body["messages"], body["response_format"] = self._structured_request(model, sent, schema, schema_name or task)
        response = await self._http._request(
            "POST",
            "/utils/token_counter",
            json=body,
            params={"call_endpoint": "true"} if call_endpoint else None,
            headers={"Authorization": f"Bearer {self.settings.key_for(task)}"},
            retries=self.settings.retries_for(task),
            timeout=self.settings.timeout_for(task),
            timeout_message=f"Timeout consultando /utils/token_counter del LiteLLM Proxy para '{task}'",
            connection_message=f"Error de red consultando /utils/token_counter del LiteLLM Proxy para '{task}'",
            auth_message=f"El LiteLLM Proxy rechazó la clave de '{task}' en /utils/token_counter (HTTP {{status_code}})",
            error_message=f"El LiteLLM Proxy devolvió HTTP {{status_code}} en /utils/token_counter para '{task}'",
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise AiResponseError(f"La respuesta de /utils/token_counter para '{task}' no es JSON") from exc
        if not isinstance(payload, Mapping):
            raise AiResponseError(f"La respuesta de /utils/token_counter para '{task}' no es un objeto JSON")
        if payload.get("error") is True:
            raise AiResponseError(f"El LiteLLM Proxy no pudo contar los tokens de '{task}' (HTTP {payload.get('status_code')})")
        total = payload.get("total_tokens")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise AiResponseError(f"La respuesta de /utils/token_counter para '{task}' no trae 'total_tokens' entero")
        return TokenCount(
            task=task,
            model=model,
            total_tokens=total,
            model_used=_text_field(payload, "model_used"),
            tokenizer_type=_text_field(payload, "tokenizer_type"),
            count_source=_text_field(payload, "count_source"),
            redacted=redacted,
        )

    async def stream_text(
        self,
        task: AiTask,
        messages: Sequence[Message],
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
        chunk_timeout_s: float | None = None,
        on_redacted: Callable[[dict[str, int]], None] | None = None,
    ) -> AsyncGenerator[LlmStreamEvent]:
        """Pide texto a `task` y lo entrega según llega (3.1.0, G66): varios `LlmTextDelta` y un `LlmStreamEnd`.

        Usa `POST /chat/completions` del LiteLLM Proxy con `stream: true` y `stream_options.include_usage`, con el
        modelo y la clave de la tarea (en la cabecera) y los mensajes redactados igual que en `complete_json`. Va por el
        mismo transporte que el resto de llamadas (el inyectado, si lo hay): una petición por stream.

        Hasta que llega la respuesta, se comporta como las demás llamadas (reintentos de transporte y ante 429/503, mismo
        mapeo de errores). Si el proxy rechaza `stream_options` (HTTP 400), se repite una vez sin él y, si funciona, se
        recuerda para el modelo: su uso puede quedar vacío. Una vez empezado el stream no se reintenta nada.

        Cerrar: si se cancela la tarea que itera, la respuesta y su conexión se cierran. Para salir antes de tiempo
        (`break`) y cerrar en el acto, itera dentro de `contextlib.aclosing(client.stream_text(...))`.

        Args:
            task: Tarea (elige modelo, clave y timeout).
            messages: Mensajes, como en `complete_json`; no puede estar vacío.
            max_tokens: Tope de la respuesta; `None` = el de la tarea (`AiSettings.max_tokens_for`).
            temperature: Temperatura (0 por defecto, como `complete_json`).
            chunk_timeout_s: Segundos máximos entre dos líneas del stream (los `: ping` del proxy cuentan); `None` = el
                timeout de la tarea. La espera hasta el primer fragmento la cubre el timeout de la tarea (o este, si es
                mayor).
            on_redacted: Recibe lo redactado (recuento por regla) antes de enviar, como en `complete_json`.

        Yields:
            `LlmTextDelta` por cada trozo de texto y, al terminar bien, un `LlmStreamEnd` con todo el texto, el uso, el
            motivo de fin y el modelo que respondió.

        Raises:
            ValueError: `messages` está vacío, `max_tokens` < 1 o `chunk_timeout_s` <= 0 (al empezar a iterar).
            AiAuthError: Clave rechazada (401/403), antes o durante el stream.
            AiConnectionError: Red o timeout (también entre fragmentos), o el stream se cortó antes de terminar.
            AiResponseError: Un fragmento no es JSON.
            AiError: Cualquier otro error del proxy, antes o durante el stream. El mensaje lleva solo el código y el tipo
                del error, nunca su texto.

        Example:
            >>> import asyncio, contextlib, httpx
            >>> from doc_organize.core.models import AiSettings
            >>> sse = (b'data: {"choices": [{"delta": {"content": "Ho"}}]}\\n\\n'
            ...        b'data: {"choices": [{"delta": {"content": "la"}, "finish_reason": "stop"}]}\\n\\n'
            ...        b'data: {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}\\n\\n'
            ...        b'data: [DONE]\\n\\n')
            >>> def proxy(request):
            ...     return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
            >>> async def main():
            ...     settings = AiSettings(base_url="https://proxy.test", virtual_key="sk-x")
            ...     async with LlmClient(settings, transport=httpx.MockTransport(proxy)) as client:
            ...         stream = client.stream_text("answer", [{"role": "user", "content": "Saluda"}])
            ...         async with contextlib.aclosing(stream) as events:
            ...             return [event async for event in events]
            >>> events = asyncio.run(main())
            >>> len(events), events[0].text, events[-1].kind, events[-1].text
            (3, 'Ho', 'end', 'Hola')
            >>> events[-1].usage.completion_tokens, events[-1].finish_reason
            (2, 'stop')
        """
        _check_stream_args(messages, max_tokens, chunk_timeout_s)
        model = self.model_for(task)
        sent, redacted = self._redact(messages)
        if redacted and on_redacted is not None:
            on_redacted(redacted)
        gap_s = chunk_timeout_s if chunk_timeout_s is not None else self.settings.timeout_for(task)
        body = self._stream_body(task, model, sent, max_tokens, temperature)
        wants_usage = model not in self._no_stream_usage
        if wants_usage:
            async with self._open_stream(task, {**body, "stream_options": {"include_usage": True}}, gap_s, allow_bad_request=True) as response:
                if response.status_code != 400:
                    # `aclosing`: si quien itera cierra este generador, el de los eventos se cierra ya, no al recogerlo.
                    async with aclosing(self._stream_events(task, model, response, gap_s, redacted, body.get("max_tokens"))) as events:
                        async for event in events:
                            yield event
                    return
        async with self._open_stream(task, body, gap_s, allow_bad_request=False) as response:
            if wants_usage:
                self._no_stream_usage.add(model)
                logger.warning("El modelo '%s' no admite stream_options: sus streams de '%s' van sin el uso final", model, task)
            async with aclosing(self._stream_events(task, model, response, gap_s, redacted, body.get("max_tokens"))) as events:
                async for event in events:
                    yield event

    async def stream_json[T](
        self,
        task: AiTask,
        messages: Sequence[Message],
        *,
        schema: dict[str, Any],
        parse: Callable[[Any], T],
        schema_name: str | None = None,
        chunk_timeout_s: float | None = None,
        on_redacted: Callable[[dict[str, int]], None] | None = None,
    ) -> AsyncGenerator[LlmTextDelta | LlmJsonEnd[T]]:
        """Pide una respuesta JSON para `task` y la entrega según llega (3.4.0): `LlmTextDelta` y un `LlmJsonEnd`.

        Es `complete_json` en streaming: la misma petición (mensajes redactados, `json_schema` estricto, temperatura 0 y
        el `max_tokens` de la tarea) y la misma escalera de formatos, con `stream: true`. Los `LlmTextDelta` traen el
        JSON **en bruto**, sin validar (para mostrar el avance, `parse_partial_json` sobre lo recibido); el
        `LlmJsonEnd` final trae el valor ya validado con `parse`. Verificado contra LiteLLM Proxy 1.110.1 con Ollama
        (`qwen3.5:9b`) y GitHub Copilot (`gpt-4.1`): los dos respetan `json_schema` en streaming.

        Escalera de formatos (como `complete_json`):

        1. `json_schema` estricto (o `json_object`, o el esquema en el mensaje del sistema, si el modelo ya lo pidió en
           esta sesión).
        2. HTTP 400 al abrir con `json_schema` → `json_object`, una vez, y se recuerda. Otro 400 con `stream_options`
           → sin él (el uso puede quedar vacío), y se recuerda, como en `stream_text`.
        3. Lo primero que escribe el modelo no es JSON (ni `{`, ni `[`, ni la valla de un bloque de código) → se corta
           ese stream **antes de entregar nada** y se repite una vez con el esquema en un mensaje del sistema, y se
           recuerda (G71). Así nunca hay que deshacer texto ya entregado. Lo mismo si empieza con la valla de un bloque
           de código: un modelo que respeta el formato pedido no la escribe, y Claude por GitHub Copilot escribe ahí su
           propio JSON (G74, 3.4.2). Con el esquema en el mensaje del sistema, la valla se acepta; y si el modelo
           empieza con una frase, el stream se lee entero **sin entregar fragmentos** y vale el primer bloque de código
           con JSON (G76, 3.4.4): con esos modelos no hay avance, pero sí respuesta.
        4. Sigue sin JSON → `AiStructuredOutputUnsupportedError`.

        A diferencia de `complete_json`, un texto que empieza como JSON pero no lo es al terminar no se repite: ya se
        entregó, así que es un `AiResponseError`. Tampoco hay caché de resultados. Cerrar y cancelar, como en
        `stream_text`.

        Args:
            task: Tarea (elige modelo, clave, timeout y `max_tokens`).
            messages: Mensajes, como en `complete_json`; no puede estar vacío.
            schema: Esquema JSON de la respuesta, como en `complete_json`.
            parse: Valida y convierte el JSON recibido al final, como en `complete_json`.
            schema_name: Nombre del esquema para el proxy (por defecto, la tarea).
            chunk_timeout_s: Segundos máximos entre dos líneas del stream, como en `stream_text`.
            on_redacted: Recibe lo redactado antes de enviar, como en `complete_json`.

        Yields:
            `LlmTextDelta` por cada trozo del JSON y, al terminar bien, un `LlmJsonEnd` con el valor validado.

        Raises:
            ValueError: `messages` está vacío o `chunk_timeout_s` <= 0 (al empezar a iterar).
            AiAuthError: Clave rechazada (401/403), antes o durante el stream.
            AiConnectionError: Red o timeout (también entre fragmentos), o el stream se cortó antes de terminar.
            AiStructuredOutputUnsupportedError: El modelo no empieza con JSON ni con el esquema en el mensaje del
                sistema (es un `AiResponseError`).
            AiResponseError: Un fragmento no es JSON, el texto empezó como JSON pero no lo es, se cortó por
                `max_tokens` o no pasa `parse`.
            AiError: Cualquier otro error del proxy, antes o durante el stream (solo su código y su tipo).

        Example:
            >>> import asyncio, contextlib, httpx
            >>> from doc_organize.core.models import AiSettings
            >>> sse = (b'data: {"choices": [{"delta": {"content": "{\\\\"ok\\\\": "}}]}\\n\\n'
            ...        b'data: {"choices": [{"delta": {"content": "true}"}, "finish_reason": "stop"}]}\\n\\n'
            ...        b'data: [DONE]\\n\\n')
            >>> def proxy(request):
            ...     return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
            >>> async def main():
            ...     settings = AiSettings(base_url="https://proxy.test", virtual_key="sk-x")
            ...     schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
            ...     async with LlmClient(settings, transport=httpx.MockTransport(proxy)) as client:
            ...         stream = client.stream_json("classify", [{"role": "user", "content": "¿Vale?"}], schema=schema,
            ...                                     parse=lambda data: data["ok"])
            ...         async with contextlib.aclosing(stream) as events:
            ...             return [event async for event in events]
            >>> events = asyncio.run(main())
            >>> [event.text for event in events[:-1]], events[-1].value, events[-1].response_format
            (['{"ok": ', 'true}'], True, 'json_schema')
        """
        _check_stream_args(messages, None, chunk_timeout_s)
        model = self.model_for(task)
        sent, redacted = self._redact(messages)
        if redacted and on_redacted is not None:
            on_redacted(redacted)
        gap_s = chunk_timeout_s if chunk_timeout_s is not None else self.settings.timeout_for(task)
        name = schema_name or task
        in_prompt = model in self._schema_in_prompt
        while True:
            end: LlmStreamEnd | None = None
            async with (
                self._open_json_stream(task, model, sent, schema, name, gap_s, in_prompt=in_prompt) as (response, response_format, limit),
                aclosing(self._json_stream_events(task, model, response, gap_s, redacted, limit, fence_ok=in_prompt)) as events,
            ):
                async for event in events:
                    if isinstance(event, _NotJsonStart):
                        break
                    if isinstance(event, LlmStreamEnd):
                        end = event
                    else:
                        yield event
            data = _NOT_JSON if end is None else _stream_json_content(task, end.text, end.finish_reason, embedded=in_prompt)
            if end is not None and not isinstance(data, _NotJson):
                yield LlmJsonEnd(
                    task=task,
                    model=model,
                    value=self._parse(task, data, parse),
                    text=end.text,
                    response_format=response_format,
                    usage=end.usage,
                    finish_reason=end.finish_reason,
                    served_model=end.served_model,
                    deployment_model=end.deployment_model,
                    redacted=redacted,
                    schema_in_prompt=in_prompt,
                )
                return
            if in_prompt:
                raise _unsupported(task, model)
            self._schema_in_prompt.add(model)
            in_prompt = True
            # Sin el contenido de la respuesta: puede traer texto de los documentos.
            logger.warning(
                "El modelo '%s' de '%s' no empezó con JSON (o lo hizo con un bloque de código) en streaming: se repite con el esquema en el mensaje del sistema",
                model,
                task,
            )

    @asynccontextmanager
    async def _open_json_stream(
        self, task: AiTask, model: str, sent: list[Message], schema: dict[str, Any], name: str, gap_s: float, *, in_prompt: bool
    ) -> AsyncIterator[tuple[httpx.Response, ResponseFormat, int | None]]:
        """Abre el stream de `stream_json` con la escalera de formatos (pasos 1 y 2): la respuesta, el formato y el
        `max_tokens` enviado."""
        messages = _with_schema_prompt(sent, schema) if in_prompt else sent
        response_format: ResponseFormat = "json_object" if in_prompt or model in self._no_schema else "json_schema"
        usage = model not in self._no_stream_usage
        base = self._stream_body(task, model, messages, None, 0.0)
        while True:
            body = {**base, "response_format": self._format(response_format, schema, name)}
            if usage:
                body["stream_options"] = {"include_usage": True}
            retry = response_format == "json_schema" or usage
            async with self._open_stream(task, body, gap_s, allow_bad_request=retry) as response:
                if response.status_code != 400:
                    yield response, response_format, base.get("max_tokens")
                    return
            if response_format == "json_schema":
                self._no_schema.add(model)
                logger.warning("El modelo '%s' no admite la salida json_schema estricta en streaming: se usa json_object con validación", model)
                response_format = "json_object"
            else:
                self._no_stream_usage.add(model)
                logger.warning("El modelo '%s' no admite stream_options: sus streams de '%s' van sin el uso final", model, task)
                usage = False

    @classmethod
    async def _json_stream_events(
        cls,
        task: AiTask,
        model: str,
        response: httpx.Response,
        gap_s: float,
        redacted: dict[str, int],
        limit: int | None,
        *,
        fence_ok: bool,
    ) -> AsyncGenerator[LlmTextDelta | LlmStreamEnd | _NotJsonStart]:
        """Los eventos de `_stream_events`, sin entregar nada hasta saber si el texto empieza como JSON (paso 3); la
        valla de un bloque de código solo cuenta como JSON si `fence_ok` (G74).

        Con `fence_ok` (el esquema ya va en el mensaje del sistema), un texto que empieza con una frase no se corta: se
        lee entero sin entregar fragmentos, y al final `stream_json` busca el bloque de código con el JSON (G76)."""
        pending: list[str] = []
        started = buffering = False
        async with aclosing(cls._stream_events(task, model, response, gap_s, redacted, limit)) as events:
            async for event in events:
                if isinstance(event, LlmStreamEnd) or started:
                    yield event
                    continue
                if buffering:
                    continue
                pending.append(event.text)
                head = "".join(pending).lstrip()
                if not head:
                    continue
                if head[0] not in _JSON_STARTS or (head[0] == "`" and not fence_ok):
                    if fence_ok:
                        buffering = True
                        continue
                    yield _NOT_JSON_START
                    return
                started = True
                yield LlmTextDelta("".join(pending))

    def _stream_body(self, task: AiTask, model: str, sent: list[Message], max_tokens: int | None, temperature: float) -> dict[str, Any]:
        """El cuerpo de `stream_text`, sin `stream_options`."""
        body: dict[str, Any] = {"model": model, "messages": sent, "stream": True, "temperature": temperature, "metadata": self._metadata(task)}
        limit = max_tokens if max_tokens is not None else self.settings.max_tokens_for(task)
        if limit is not None:
            body["max_tokens"] = limit
        return body

    def _open_stream(
        self, task: AiTask, body: dict[str, Any], gap_s: float, *, allow_bad_request: bool
    ) -> AbstractAsyncContextManager[httpx.Response]:
        """Abre el stream de `stream_text`; el `read` de httpx nunca es menor que el timeout entre fragmentos."""
        timeout_s = self.settings.timeout_for(task)
        return self._http._stream(
            "POST",
            _CHAT_COMPLETIONS,
            json=body,
            headers={"Authorization": f"Bearer {self.settings.key_for(task)}"},
            allow_statuses=frozenset({400}) if allow_bad_request else frozenset(),
            retries=self.settings.retries_for(task),
            timeout=httpx.Timeout(timeout_s, read=max(timeout_s, gap_s)),
            timeout_message=f"Timeout abriendo el stream de '{task}' en el LiteLLM Proxy",
            connection_message=f"Error de red abriendo el stream de '{task}' en el LiteLLM Proxy",
            auth_message=f"El LiteLLM Proxy rechazó la clave de '{task}' (HTTP {{status_code}})",
            error_message=f"El LiteLLM Proxy devolvió HTTP {{status_code}} al abrir el stream de '{task}'",
        )

    @staticmethod
    async def _stream_events(
        task: AiTask, model: str, response: httpx.Response, gap_s: float, redacted: dict[str, int], limit: int | None = None
    ) -> AsyncGenerator[LlmStreamEvent]:
        """Los eventos de un stream ya abierto (formato SSE de OpenAI, L1–L4); `limit` es el `max_tokens` enviado."""
        state = _StreamState()
        async with aclosing(_sse_data(response, gap_s, task)) as events:
            async for data in events:
                if data.strip() == "[DONE]":
                    state.done = True
                    break
                text = state.consume(_stream_chunk(task, data))
                if text:
                    yield LlmTextDelta(text)
        if not state.done and state.finish_reason is None:
            raise AiConnectionError(f"El stream de '{task}' se cortó antes de terminar")
        yield LlmStreamEnd(
            task=task,
            model=model,
            text="".join(state.parts),
            usage=state.usage,
            finish_reason=_finish_reason(state.finish_reason, state.usage, limit),
            served_model=state.served_model,
            deployment_model=_deployment_model(response.headers),
            redacted=redacted,
        )

    # --- Internos ------------------------------------------------------------------------------------------------------

    def _redact(self, messages: Sequence[Message]) -> tuple[list[Message], dict[str, int]]:
        if not self.settings.redact_credentials:
            return [dict(message) for message in messages], {}
        counts: Counter[str] = Counter()
        sent = []
        for message in messages:
            sent.append({**message, "content": _redact_content(message["content"], counts)} if "content" in message else dict(message))
        return sent, dict(sorted(counts.items()))

    def _structured_request(self, model: str, sent: list[Message], schema: dict[str, Any], name: str) -> tuple[list[Message], dict[str, Any]]:
        """Los mensajes y el `response_format` que `complete_json` enviaría hoy a `model` (para `count_tokens`)."""
        if model in self._schema_in_prompt:  # G71: el esquema va en el mensaje del sistema
            return _with_schema_prompt(sent, schema), self._format("json_object", schema, name)
        response_format: ResponseFormat = "json_object" if model in self._no_schema else "json_schema"
        return sent, self._format(response_format, schema, name)

    @staticmethod
    def _format(response_format: ResponseFormat, schema: dict[str, Any], name: str) -> dict[str, Any]:
        if response_format == "json_object":
            return {"type": "json_object"}
        return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}

    async def _chat(self, task: AiTask, model: str, messages: list[Message], response_format: dict[str, Any]) -> _Reply | None:
        """`None` si el proxy respondió 400 (no admite el formato pedido)."""
        body: dict[str, Any] = {"model": model, "messages": messages, "response_format": response_format, "temperature": 0}
        max_tokens = self.settings.max_tokens_for(task)
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        reply = await self._post_or_400(task, _CHAT_COMPLETIONS, body, allow_bad_request=response_format["type"] == "json_schema")
        if reply is not None and not isinstance(reply.payload, dict):
            raise AiResponseError(f"La respuesta de '{task}' no es un objeto JSON")
        return reply

    def _metadata(self, task: AiTask) -> dict[str, Any]:
        """`metadata.tags` de cada petición, para el proxy."""
        return {"tags": ["doc_organize", f"task:{task}", *self.settings.tags]}

    async def _post(self, task: AiTask, url: str, body: dict[str, Any]) -> _Reply:
        reply = await self._post_or_400(task, url, body, allow_bad_request=False)
        if reply is None:  # no ocurre: sin `allow_bad_request`, un 400 lanza AiError
            raise AiError(f"El LiteLLM Proxy devolvió HTTP 400 para '{task}'")
        return reply

    async def _post_or_400(self, task: AiTask, url: str, body: dict[str, Any], *, allow_bad_request: bool) -> _Reply | None:
        """La respuesta JSON del proxy; `None` si respondió 400 y `allow_bad_request`."""
        body = {**body, "metadata": self._metadata(task)}
        response = await self._http._request(
            "POST",
            url,
            json=body,
            headers={"Authorization": f"Bearer {self.settings.key_for(task)}"},
            allow_statuses=frozenset({400}) if allow_bad_request else frozenset(),
            retries=self.settings.retries_for(task),
            timeout=self.settings.timeout_for(task),
            timeout_message=f"Timeout consultando el LiteLLM Proxy para '{task}'",
            connection_message=f"Error de red consultando el LiteLLM Proxy para '{task}'",
            auth_message=f"El LiteLLM Proxy rechazó la clave de '{task}' (HTTP {{status_code}})",
            error_message=f"El LiteLLM Proxy devolvió HTTP {{status_code}} para '{task}'",
        )
        if response.status_code == 400:
            return None
        try:
            payload = response.json()
        except ValueError as exc:
            raise AiResponseError(f"La respuesta de '{task}' no es JSON") from exc
        return _Reply(payload=payload, deployment_model=_deployment_model(response.headers))

    @staticmethod
    def _json_content(task: AiTask, payload: Any, max_tokens: int | None = None, *, embedded: bool = False) -> Any:
        """El JSON del mensaje del asistente, o `_NOT_JSON` si trae texto que no lo es (G71).

        Con `embedded` (paso 3, el esquema ya va en el mensaje del sistema) también vale el primer bloque de código con
        JSON aunque haya texto antes o después (G76, 3.4.4).

        Raises:
            AiResponseError: La respuesta no tiene el formato de chat (sin `choices`, `message` o `content` de texto), o
                el texto no es JSON porque se cortó por `max_tokens` (`finish_reason == "length"` o, como Ollama dice
                `stop` aunque corte, `completion_tokens` llegó a `max_tokens`): eso no se arregla repitiendo con el esquema.
        """
        try:
            choice = payload["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AiResponseError(f"La respuesta de '{task}' no es el JSON esperado") from exc
        if not isinstance(content, str):
            raise AiResponseError(f"La respuesta de '{task}' no es el JSON esperado")
        for text in (content, *_fenced_body(content)):
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                continue
        if embedded and not isinstance(found := _embedded_json(content), _NotJson):
            return found
        if isinstance(choice, dict) and _finish_reason(_text_field(choice, "finish_reason"), _usage(payload), max_tokens) == "length":
            raise AiResponseError(f"La respuesta de '{task}' se cortó por max_tokens antes de terminar el JSON")
        return _NOT_JSON

    @staticmethod
    def _parse[T](task: AiTask, data: Any, parse: Callable[[Any], T]) -> T:
        try:
            return parse(data)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise AiResponseError(f"La respuesta de '{task}' no cumple su esquema: {type(exc).__name__}") from exc


def _redact_content(content: Any, counts: Counter[str]) -> Any:
    """El contenido de un mensaje sin credenciales: un texto o una lista de partes (4.2.0), de las que se redactan los textos
    (`text`) y lo que lleven dentro (`content`). Lo demás (imágenes, ficheros) queda igual. No modifica el original."""
    if isinstance(content, str):
        result = redact_credentials(content)
        counts.update(finding.rule for finding in result.findings)
        return result.text
    if isinstance(content, list | tuple):
        return [_redact_content(part, counts) for part in content]
    if isinstance(content, Mapping):
        return {key: _redact_content(value, counts) if key in ("text", "content") else value for key, value in content.items()}
    return content


def _with_schema_prompt(messages: list[Message], schema: dict[str, Any]) -> list[Message]:
    """`messages` con el esquema en un mensaje `system` justo después de los `system` iniciales (G71)."""
    instruction: Message = {"role": "system", "content": _SCHEMA_PROMPT.format(schema=json.dumps(schema, ensure_ascii=False))}
    index = 0
    while index < len(messages) and messages[index].get("role") == "system":
        index += 1
    return [*messages[:index], instruction, *messages[index:]]


def _is_fenced(payload: Any) -> bool:
    """El mensaje de `payload` es entero un bloque de código Markdown (G74). `payload` ya pasó `_json_content`."""
    content = payload["choices"][0]["message"]["content"]
    return isinstance(content, str) and bool(_fenced_body(content))


def _assistant_message(task: AiTask, payload: object) -> Message:
    """El mensaje del asistente de `complete_with_tools`, con las `choices` repartidas unidas (G75).

    Raises:
        AiResponseError: No hay ninguna `choice` con mensaje.
    """
    choices = payload.get("choices") if isinstance(payload, dict) else None
    found: list[Message] = []
    if isinstance(choices, list):
        found = [choice["message"] for choice in choices if isinstance(choice, dict) and isinstance(choice.get("message"), dict)]
    if not found:
        raise AiResponseError(f"La respuesta de '{task}' no trae mensaje")
    if len(found) == 1:
        return found[0]
    message = dict(found[0])
    message["content"] = next(
        (part["content"] for part in found if isinstance(part.get("content"), str) and part["content"]), found[0].get("content")
    )
    calls = [call for part in found if isinstance(part.get("tool_calls"), list) for call in part["tool_calls"]]
    if calls:
        message["tool_calls"] = calls
    return message


def _embedded_json(content: str) -> Any:
    """El JSON (objeto o lista) del primer bloque de código de `content` que lo tenga, aunque haya texto antes o después
    (G76); `_NOT_JSON` si no hay ninguno.

    >>> _embedded_json('✅ Hecho:\\n\\n```json\\n{"ok": true}\\n```\\n\\nListo.')
    {'ok': True}
    >>> _embedded_json("Sin bloque") is _NOT_JSON, _embedded_json("```\\nno es json\\n```") is _NOT_JSON
    (True, True)
    """
    for match in _EMBEDDED_FENCE.finditer(content):
        try:
            data = json.loads(match.group("body"))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict | list):
            return data
    return _NOT_JSON


def _fenced_body(content: str) -> tuple[str, ...]:
    """El contenido de `content` si es entero un bloque de código Markdown (```` ```json … ``` ````); si no, nada."""
    match = _FENCED_JSON.match(content)
    return (match.group("body"),) if match else ()


def _unsupported(task: AiTask, model: str) -> AiStructuredOutputUnsupportedError:
    """El error del paso 4 de `complete_json` (G71), sin el contenido de la respuesta."""
    return AiStructuredOutputUnsupportedError(
        f"El modelo '{model}' de '{task}' no devuelve JSON ni con json_schema ni con el esquema en el mensaje del sistema: "
        "no admite salida estructurada",
        task=task,
        model=model,
    )


def _stream_json_content(task: AiTask, text: str, finish_reason: str | None, *, embedded: bool = False) -> Any:
    """El JSON del texto de `stream_json`, o `_NOT_JSON` si el modelo no escribió nada (paso 3).

    Con `embedded` (el esquema ya va en el mensaje del sistema) también vale el primer bloque de código con JSON aunque
    haya texto antes o después, y un texto que no empezó como JSON y no lo trae es `_NOT_JSON` (G76).

    Raises:
        AiResponseError: Se cortó por `max_tokens` (`finish_reason`, ya corregido con el uso) o el texto empezó como
            JSON pero no lo es.
    """
    for candidate in (text, *_fenced_body(text)):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    if embedded and not isinstance(found := _embedded_json(text), _NotJson):
        return found
    if finish_reason == "length":
        raise AiResponseError(f"La respuesta de '{task}' se cortó por max_tokens antes de terminar el JSON")
    if not text.strip() or (embedded and text.lstrip()[0] not in _JSON_STARTS):
        return _NOT_JSON
    raise AiResponseError(f"La respuesta en streaming de '{task}' empezó como JSON pero no lo es")


def _deployment_model(headers: httpx.Headers) -> str | None:
    """El modelo del despliegue según la cabecera `x-litellm-model-name` del LiteLLM Proxy (H1), si viene y no está vacía."""
    value = headers.get(DEPLOYMENT_MODEL_HEADER, "").strip()
    return value or None


def _check_stream_args(messages: Sequence[Message], max_tokens: int | None, chunk_timeout_s: float | None) -> None:
    """Los `ValueError` de `stream_text`."""
    if not messages:
        raise ValueError("stream_text necesita al menos un mensaje")
    if max_tokens is not None and max_tokens < 1:
        raise ValueError("max_tokens debe ser 1 o más")
    if chunk_timeout_s is not None and not (0 < chunk_timeout_s < math.inf):
        raise ValueError("chunk_timeout_s debe ser un número positivo finito")


async def _sse_data(response: httpx.Response, gap_s: float, task: AiTask) -> AsyncGenerator[str]:
    """El `data` de cada evento SSE de `response` (L1, L2): sin comentarios (`: ping`) y con sus líneas `data:` unidas.

    Raises:
        AiConnectionError: Pasan más de `gap_s` segundos sin una línea, o falla la red.
    """
    lines = response.aiter_lines()
    pending: list[str] = []
    try:
        while (line := await _next_line(lines, gap_s, task)) is not None:
            if not line:
                if pending:
                    yield "\n".join(pending)
                pending = []
            elif line.startswith("data:"):
                pending.append(line.removeprefix("data:").removeprefix(" "))
        if pending:
            yield "\n".join(pending)
    finally:
        close = getattr(lines, "aclose", None)  # `aiter_lines` es un generador: cerrarlo ya, no al recogerlo
        if close is not None:
            await close()


async def _next_line(lines: AsyncIterator[str], gap_s: float, task: AiTask) -> str | None:
    """La siguiente línea del stream, o `None` si terminó; con una espera de `gap_s` segundos como mucho."""
    try:
        async with asyncio.timeout(gap_s):
            return await anext(lines)
    except StopAsyncIteration:
        return None
    except TimeoutError as exc:
        raise AiConnectionError(f"El stream de '{task}' pasó más de {gap_s:g} s sin datos") from exc
    except httpx.HTTPError as exc:
        reason = "Timeout" if isinstance(exc, httpx.TimeoutException) else "Error de red"
        raise AiConnectionError(f"{reason} leyendo el stream de '{task}' del LiteLLM Proxy") from exc


def _stream_chunk(task: AiTask, data: str) -> dict[str, Any]:
    """Un fragmento del stream como JSON; un `{"error": ...}` del proxy (L4) se lanza como excepción."""
    try:
        chunk = json.loads(data)
    except json.JSONDecodeError as exc:
        # Sin encadenar: `exc.doc` lleva el fragmento entero. El motivo basta para diagnosticar.
        raise AiResponseError(f"Un fragmento del stream de '{task}' no es JSON ({exc.msg})") from None
    if not isinstance(chunk, dict):
        raise AiResponseError(f"Un fragmento del stream de '{task}' no es un objeto JSON")
    if "error" in chunk:
        raise _stream_error(task, chunk["error"])
    return chunk


def _stream_error(task: AiTask, error: object) -> AiError:
    """La excepción de un error a mitad de stream (L4): con su código y su tipo, nunca con su texto."""
    details = error if isinstance(error, dict) else {}
    code = _safe_token(details.get("code"))
    kind = _safe_token(details.get("type"))
    described = ", ".join(f"{name} {value}" for name, value in (("código", code), ("tipo", kind)) if value)
    message = f"El LiteLLM Proxy cortó el stream de '{task}' con un error" + (f" ({described})" if described else "")
    return AiAuthError(message) if code in {"401", "403"} else AiError(message)


def _safe_token(value: object) -> str | None:
    """`value` como texto si es un código o tipo corto y sin espacios (`_SAFE_ERROR_TOKEN`); si no, `None`."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    return value if isinstance(value, str) and _SAFE_ERROR_TOKEN.match(value) else None


def _finish_reason(reported: str | None, usage: LlmUsage, limit: int | None) -> str | None:
    """`"length"` si el proveedor lo dice o si `completion_tokens` llegó a `limit` (el `max_tokens` enviado); si no, lo dicho.

    Ollama (comprobado con LiteLLM Proxy 1.110.1, `qwen2.5-coder:14b` y `qwen3.5:9b`) informa `stop` aunque corte por
    `max_tokens`; Copilot informa `length`. Sin `limit` o sin el uso, no hay con qué comparar.

    Example:
        >>> _finish_reason("stop", LlmUsage(completion_tokens=40), 40), _finish_reason("stop", LlmUsage(completion_tokens=7), 40)
        ('length', 'stop')
    """
    if reported != "length" and limit is not None and usage.completion_tokens is not None and usage.completion_tokens >= limit:
        return "length"
    return reported


def _usage(payload: object) -> LlmUsage:
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict):
        return LlmUsage()
    return LlmUsage(prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"))


def _common_limit(infos: Sequence[Mapping[str, Any]], key: str) -> int | None:
    """El menor valor entero positivo de `key` si todos los despliegues lo dicen; si no, `None`."""
    values = [info.get(key) for info in infos]
    if not values or not all(isinstance(value, int) and not isinstance(value, bool) and value > 0 for value in values):
        return None
    return min(int(value) for value in values if isinstance(value, int))


def _common_flag(infos: Sequence[Mapping[str, Any]], key: str) -> bool | None:
    """`True`/`False` si todos los despliegues dicen `key` (`True` solo si todos lo admiten); si no, `None`."""
    values = [info.get(key) for info in infos]
    if not values or not all(isinstance(value, bool) for value in values):
        return None
    return all(values)


def _served_model(payload: object) -> str | None:
    """El campo `model` de una respuesta del proxy (formato OpenAI), si viene y no está vacío."""
    model = payload.get("model") if isinstance(payload, dict) else None
    return model if isinstance(model, str) and model.strip() else None


def _text_field(payload: Mapping[str, Any], key: str) -> str | None:
    """El texto de `key` en una respuesta del proxy, si viene y no está vacío."""
    value = payload.get(key)
    return value if isinstance(value, str) and value.strip() else None


__all__ = [
    "DEPLOYMENT_MODEL_HEADER",
    "EmbeddingResult",
    "LlmClient",
    "LlmJsonEnd",
    "LlmJsonStreamEvent",
    "LlmResult",
    "LlmStreamEnd",
    "LlmStreamEvent",
    "LlmTextDelta",
    "LlmUsage",
    "ModelInfo",
    "ResponseFormat",
    "TokenCount",
]
