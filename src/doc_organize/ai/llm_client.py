"""
Cliente único de IA (2.0.0, G1): todo lo que doc_organize envía a un modelo sale por aquí.

Sustituye a los cuatro clientes de 1.x. Un solo punto de salida permite aplicar a todas las tareas lo mismo:

- **Redacción** de credenciales de cada mensaje antes de enviarlo (D7), con el recuento de lo redactado en el resultado.
- **Salida estructurada**: `json_schema` estricto con el esquema de la tarea (p. ej. un `enum` con los slugs de cada eje);
  si el proxy no lo admite (HTTP 400), se cae **una vez** a `json_object` y se recuerda para ese modelo. La respuesta se
  **valida siempre** con el esquema (en Python), también tras la caída.
- **Reintentos** de transporte y ante 429/503 (`AiHttpClientBase`, D5) y `metadata.tags` para el proxy.
- **Modelo y clave por tarea** (`AiSettings`).
- **Capacidades del modelo** de una tarea (`model_info`, 2.16.0), según `GET /model/info` del proxy.
- **Recuento de tokens** de una petición antes de enviarla (`count_tokens`, 3.0.0), según `POST /utils/token_counter`.
"""

import json

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Literal, Self

import httpx

from doc_organize.ai._http_client_base import AiHttpClientBase
from doc_organize.ai.cache import AiResultCache, cache_key
from doc_organize.core.exceptions import AiAuthError, AiConnectionError, AiError, AiResponseError
from doc_organize.core.models import EMBEDDING_TASKS, AiSettings, AiTask
from doc_organize.security.credentials import redact_credentials
from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

ResponseFormat = Literal["json_schema", "json_object"]
Message = dict[str, Any]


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
        served_model (str | None): Modelo que dice la respuesta que contestó (campo `model`; el que hay detrás del alias,
            según el proxy), 2.2.0; `None` si no lo dice o salió de la caché.
    """

    value: T
    model: str
    response_format: ResponseFormat
    usage: LlmUsage = field(default_factory=LlmUsage)
    redacted: dict[str, int] = field(default_factory=dict)
    cached: bool = False
    served_model: str | None = None


@dataclass(frozen=True)
class EmbeddingResult:
    """Resultado de `LlmClient.embed_detailed` (2.2.0).

    Attributes:
        vectors (list[list[float]]): Un vector por texto, en el mismo orden.
        model (str): Modelo pedido para la tarea.
        served_model (str | None): Modelo que dice la respuesta que contestó, si lo dice.
    """

    vectors: list[list[float]]
    model: str
    served_model: str | None = None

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
            AiResponseError: La respuesta no es JSON o no pasa `parse`.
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
        payload, response_format = await self._chat_with_fallback(task, model, sent, schema, schema_name or task)
        data = self._content(task, payload)
        value = self._parse(task, data, parse)
        if cache is not None and key is not None:
            cache.put(key, data, response_format=response_format)
        return LlmResult(
            value=value, model=model, response_format=response_format, usage=_usage(payload), redacted=redacted, served_model=_served_model(payload)
        )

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
            logger.warning(f"Una entrada de la caché de IA de '{task}' ya no es válida: se vuelve a preguntar")
            return None

    async def _chat_with_fallback(
        self, task: AiTask, model: str, sent: list[Message], schema: dict[str, Any], schema_name: str
    ) -> tuple[dict[str, Any], ResponseFormat]:
        """Pide `json_schema` estricto; si el proxy lo rechaza (400), cae **una vez** a `json_object` y lo recuerda."""
        response_format: ResponseFormat = "json_object" if model in self._no_schema else "json_schema"
        payload = await self._chat(task, model, sent, self._format(response_format, schema, schema_name))
        if payload is None:
            self._no_schema.add(model)
            logger.warning(f"El modelo '{model}' no admite la salida json_schema estricta: se usa json_object con validación")
            response_format = "json_object"
            payload = await self._chat(task, model, sent, self._format(response_format, schema, schema_name))
            if payload is None:
                raise AiError(f"El LiteLLM Proxy rechazó la petición de '{task}' (HTTP 400)")
        return payload, response_format

    def cache_key_for(self, task: AiTask, messages: Sequence[Message], schema: dict[str, Any]) -> str:
        """La clave de caché que tendría esta petición (con los mensajes ya redactados), sin enviar nada."""
        sent, _ = self._redact(messages)
        return cache_key(task, self.model_for(task), sent, schema, redacted=self.settings.redact_credentials)

    async def complete_with_tools(self, task: AiTask, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> tuple[Message, LlmUsage]:
        """Una vuelta de conversación con herramientas (agentes, M8): el mensaje del asistente, con `tool_calls` si las
        pide, y los tokens. El texto de los mensajes se redacta igual que en `complete_json`.

        Raises:
            AiAuthError, AiConnectionError, AiError: Como `complete_json`; `AiResponseError` si no hay mensaje.
        """
        model = self.model_for(task)
        sent, _ = self._redact(messages)
        body: dict[str, Any] = {"model": model, "messages": sent, "tools": list(tools), "temperature": 0}
        max_tokens = self.settings.max_tokens_for(task)
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        payload = await self._post(task, "/chat/completions", body)
        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AiResponseError(f"La respuesta de '{task}' no trae mensaje") from exc
        return message, _usage(payload)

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
        payload = await self._post(task, "/embeddings", {"model": model, "input": inputs})
        try:
            data = sorted(payload["data"], key=lambda item: item["index"])
            vectors = [[float(value) for value in item["embedding"]] for item in data]
        except (KeyError, TypeError, ValueError) as exc:
            raise AiResponseError("La respuesta de embeddings no tiene el formato esperado") from exc
        if len(vectors) != len(texts):
            raise AiResponseError(f"Se pidieron {len(texts)} embeddings y llegaron {len(vectors)}")
        return EmbeddingResult(vectors=vectors, model=model, served_model=_served_model(payload))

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
                sesión). El proxy decide si lo cuenta.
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
            response_format: ResponseFormat = "json_object" if model in self._no_schema else "json_schema"
            body["response_format"] = self._format(response_format, schema, schema_name or task)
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

    # --- Internos ------------------------------------------------------------------------------------------------------

    def _redact(self, messages: Sequence[Message]) -> tuple[list[Message], dict[str, int]]:
        if not self.settings.redact_credentials:
            return [dict(message) for message in messages], {}
        counts: Counter[str] = Counter()
        sent = []
        for message in messages:
            content = message.get("content")
            if isinstance(content, str):
                result = redact_credentials(content)
                counts.update(finding.rule for finding in result.findings)
                message = {**message, "content": result.text}
            sent.append(dict(message))
        return sent, dict(sorted(counts.items()))

    @staticmethod
    def _format(response_format: ResponseFormat, schema: dict[str, Any], name: str) -> dict[str, Any]:
        if response_format == "json_object":
            return {"type": "json_object"}
        return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}

    async def _chat(self, task: AiTask, model: str, messages: list[Message], response_format: dict[str, Any]) -> dict[str, Any] | None:
        """`None` si el proxy respondió 400 (no admite el formato pedido)."""
        body: dict[str, Any] = {"model": model, "messages": messages, "response_format": response_format, "temperature": 0}
        max_tokens = self.settings.max_tokens_for(task)
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        payload = await self._post(task, "/chat/completions", body, allow_bad_request=response_format["type"] == "json_schema")
        if payload is not None and not isinstance(payload, dict):
            raise AiResponseError(f"La respuesta de '{task}' no es un objeto JSON")
        return payload

    async def _post(self, task: AiTask, url: str, body: dict[str, Any], *, allow_bad_request: bool = False) -> Any:
        body = {**body, "metadata": {"tags": ["doc_organize", f"task:{task}", *self.settings.tags]}}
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
            return response.json()
        except ValueError as exc:
            raise AiResponseError(f"La respuesta de '{task}' no es JSON") from exc

    @staticmethod
    def _content(task: AiTask, payload: Any) -> Any:
        try:
            return json.loads(payload["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise AiResponseError(f"La respuesta de '{task}' no es el JSON esperado") from exc

    @staticmethod
    def _parse[T](task: AiTask, data: Any, parse: Callable[[Any], T]) -> T:
        try:
            return parse(data)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise AiResponseError(f"La respuesta de '{task}' no cumple su esquema: {type(exc).__name__}") from exc


def _usage(payload: Any) -> LlmUsage:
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


def _served_model(payload: Any) -> str | None:
    """El campo `model` de una respuesta del proxy (formato OpenAI), si viene y no está vacío."""
    model = payload.get("model") if isinstance(payload, dict) else None
    return model if isinstance(model, str) and model.strip() else None


def _text_field(payload: Mapping[str, Any], key: str) -> str | None:
    """El texto de `key` en una respuesta del proxy, si viene y no está vacío."""
    value = payload.get(key)
    return value if isinstance(value, str) and value.strip() else None


__all__ = ["EmbeddingResult", "LlmClient", "LlmResult", "LlmUsage", "ModelInfo", "ResponseFormat", "TokenCount"]
