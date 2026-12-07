# AUDIT_CODE · 3.1.0 (G66, G71 y H1)

Rama `feat/llm-stream-structured`, sobre `b2d43c7` (3.0.0). Auditoría del código de IMPLEMENT contra el
[PLAN](PLAN.md) aprobado («GO con las recomendaciones», D-1 a D-6).

## Alcance

| Fichero | Cambio |
|---|---|
| `src/doc_organize/ai/llm_client.py` | G71 (escalera de `complete_json`), G66 (`stream_text` y lector SSE), H1 (`deployment_model`) |
| `src/doc_organize/ai/_http_client_base.py` | `_stream` (gestor de contexto), `_send_with_rate_limit`, `_raise_for_status` e `_issue` extraídos de `_request`/`_send` |
| `src/doc_organize/core/exceptions.py` | `AiStructuredOutputUnsupportedError(AiResponseError)` |
| `src/doc_organize/__init__.py`, `ai/__init__.py` | Exportaciones nuevas y su bloque `TYPE_CHECKING` |
| `tests/unit/test_llm_client_stream.py` (nuevo) | 31 tests de G66 |
| `tests/unit/test_llm_client.py`, `test_ai_count_tokens.py`, `test_public_api.py` | G71, H1, `WEB_NAMES` |
| `docs/api/llm_client.md`, `docs/api/publica.md`, `CHANGELOG.md` | Documentación y `[Unreleased]` |

Quedan fuera del commit, como pide el PLAN: `deploy/litellm/docker-compose.override.yml` y
`docs/guides/litellm_proxy_setup.md` (cambios locales previos).

> **Nota (2026-12-07, tras abrir el PR #157)**: el usuario pidió incluir esos cambios locales en el PR de 3.1.0. Van en un segundo commit, con la guía corregida para el comportamiento de G71 (dos párrafos citaban «no es el JSON esperado», que ya no es el error).

## Comprobaciones

| Comprobación | Resultado |
|---|---|
| `ruff check src tests` | Sin errores |
| `ruff format src tests` | Sin cambios pendientes |
| `mypy src` | Sin errores (100 ficheros) |
| `pytest` (completo) | 1735 pasan y 13 se saltan, dos veces: antes de la auditoría y tras los hallazgos 1, 2, 4 y 5. El 3 (causa sin encadenar) se comprobó después con `test_llm_client_stream.py` (31 pasan) |
| Tests tocados | `test_llm_client.py`, `test_llm_client_stream.py`, `test_ai_count_tokens.py`, `test_public_api.py`, `test_library_architecture.py` y `test_content_dedup.py`: 171 pasan y 1 se salta |
| Doctests | Los de `llm_client` y `exceptions` pasan (`test_docstring_examples_run`) |
| `zensical build --strict` | Sin problemas |
| Avisos | Ninguno nuevo. El único `PytestUnraisableExceptionWarning` es de openpyxl y ya existía |

## Hallazgos de la auditoría (corregidos)

1. **`schema_in_prompt` con llamadas concurrentes**: se calculaba como `model in self._schema_in_prompt`. Con dos
   llamadas a la vez, si una marca el modelo mientras la otra recibe JSON con `json_schema`, la segunda decía `True`
   sin serlo. Ahora `_structured_reply` devuelve si esta llamada concreta puso el esquema en `system`.
2. **Cierre del generador interno**: `stream_text` iteraba `_stream_events` con un `async for` simple. Si quien itera
   cierra `stream_text` (`aclosing` + `break`), la respuesta se cerraba, pero el generador interno quedaba suspendido
   hasta que lo recogiera el recolector. Ahora va dentro de `aclosing`, igual que `_sse_data` y `aiter_lines`: todo se
   cierra en el acto.
3. **Fragmento en la causa de la excepción**: `json.JSONDecodeError.doc` guarda el fragmento entero, y con `from exc`
   viajaba en `__cause__`. Ahora se lanza `from None`, con solo el motivo (`exc.msg`). Hay un test que lo comprueba.
4. **Complejidad de `count_tokens`** (Sonar S3776, 17 > 15, por la rama de G71): la elección de mensajes y formato pasa
   a `_structured_request`.
5. **Literal repetido** `"/chat/completions"` (S1192): constante `_CHAT_COMPLETIONS`.
6. **Ejemplo de la docstring de `stream_text`**: la salida `['Ho', 'la', 'Hola']` rompía `zensical build --strict`, que
   la leía como una referencia Markdown. Ahora el ejemplo devuelve una tupla.

## Revisión por categorías

### Bugs potenciales

- **`stream_text` y el 400 de `stream_options`**: la primera respuesta se cierra al salir de su `async with` antes de
  abrir la segunda. El modelo solo se recuerda si la segunda abre bien (el `add` está dentro del cuerpo). Si un 400 se
  debe a otra causa (por ejemplo, un `max_tokens` fuera de rango), la repetición también da 400 → `AiError`, y el
  modelo no queda marcado. Hay test.
- **`[DONE]` sin `finish_reason` o al revés**: los dos casos cierran bien. Sin ninguno de los dos →
  `AiConnectionError`. Hay tests.
- **Error a mitad de stream (L4)**: se lanza al leer `{"error": …}`, antes del `[DONE]` que lo sigue. Los deltas
  anteriores ya se han entregado, como en cualquier stream. Hay test.
- **`_send_with_rate_limit` con `stream=True`**: cierra cada respuesta 429/503 antes de reintentar. Si no, la conexión
  quedaría abierta.
- **`_stream` con un error HTTP**: `_raise_for_status` está dentro del `try`, así que el `finally` cierra la respuesta
  también cuando lanza.

### Edge cases

- Pings (`: ping`), otros campos SSE (`event:`, `id:`) y líneas `data:` seguidas (se unen con `\n`). Hay test con el
  cuerpo partido en trozos arbitrarios.
- `\r\n`: lo resuelve `aiter_lines` de httpx. Comprobado a mano con httpx 0.29.
- Un `data` que no es JSON o que no es un objeto → `AiResponseError`.
- `chunk_timeout_s` igual a 0, infinito o NaN → `ValueError`. NaN pasaría con `<= 0`, por eso se valida con
  `0 < x < inf`.
- `code` y `type` de un error con espacios o de más de 64 caracteres se omiten del mensaje. Un `code` entero (403) se
  acepta.
- G71: respuesta cortada por `length`, formato de chat roto y JSON que no pasa `parse` no repiten. Un bloque de código
  entero sí se acepta, pero no con texto alrededor. 400 seguido de un texto que no es JSON combina los dos pasos. Todo
  con tests.

### Rendimiento

- Por cada línea del stream, un `asyncio.timeout`: coste constante y pequeño frente a la latencia del modelo.
- G71 añade como mucho una petición la primera vez por modelo y sesión. Después, una sola petición, como antes.
- `_StreamState.parts` acumula el texto para `LlmStreamEnd.text`: memoria proporcional a la respuesta, acotada por
  `max_tokens`.

### Seguridad

- **Clave**: va solo en la cabecera `Authorization`. Ni la URL, ni los mensajes de error, ni los logs la llevan. Test
  con `caplog` sobre el logger `doc_organize`; httpx registra la URL por su cuenta en INFO, como en el resto de
  llamadas.
- **Errores del proveedor**: el mensaje lleva solo `code` y `type` cuando cumplen `_SAFE_ERROR_TOKEN`, nunca
  `message`. Test con una cadena con forma de clave dentro del error.
- **Contenido**: el aviso de G71 y el de `stream_options` no llevan texto de la respuesta ni de los mensajes. El error
  de G71 tampoco. Hay tests.
- **Redacción**: `stream_text` usa el mismo `_redact` que `complete_json`, y `on_redacted` se llama antes de enviar.
  Test que comprueba el orden.
- **Causa encadenada**: los errores de red encadenan la excepción de httpx (`from exc`), igual que `_send` desde 2.0.
  Su `request` lleva las cabeceras, pero `str()` y la traza no las muestran. No cambia respecto a lo existente.

### Tipado

- `stream_text` es un `AsyncGenerator[LlmStreamEvent, None]`. `LlmStreamEvent` es una unión de dataclasses congeladas
  con `kind` literal, que mypy discrimina.
- `_stream` es un `asynccontextmanager` que devuelve `AsyncIterator[httpx.Response]`.
- `getattr(lines, "aclose", None)`: `aiter_lines` está tipado como `AsyncIterator`, sin `aclose`. En ejecución es un
  generador.
- `mypy src` está limpio, con `warn_unused_ignores`, y no se añade ningún `type: ignore` en `src`.

### Compatibilidad

- Ninguna firma pública cambia. Los campos nuevos de `LlmResult` y `EmbeddingResult` van al final y tienen valor por
  defecto.
- `AiStructuredOutputUnsupportedError` es una subclase de `AiResponseError`: un `except AiResponseError` sigue
  capturándolo.
- **Cambio de comportamiento** (documentado en el CHANGELOG): una respuesta que no es JSON genera una petición más antes
  del error. Quien contaba peticiones o usaba un `MockTransport` con una sola respuesta lo nota.
  `test_responses_are_always_validated` se ajustó a eso.
- `FakeLlmClient` (tests) lee `response_format.json_schema`. Ninguno de sus usos devuelve texto que no sea JSON, así que
  no le afecta.

### Deuda técnica

- `model_info` tenía complejidad cognitiva 17 antes de esta rama. No se toca, porque es ajeno a los huecos.
- Si el consumidor sale con `break` sin `aclosing`, la conexión queda abierta hasta que el recolector cierre el
  generador. Es inherente a los generadores asíncronos y está documentado en la docstring y en la guía, con un ejemplo.
- `_StreamState` es mutable e interno. No se expone.

## PENDIENTE DE VERIFICAR (condición 2 del veredicto)

El proxy local (LiteLLM v1.110.1, `litellm-litellm-1`) está en marcha y responde a `/health/liveliness`. **No se ha
podido verificar contra él**: el script de comprobación necesitaba la clave maestra de `deploy/litellm/.env` y el modo
automático denegó leerla. Queda pendiente:

- si los proveedores configurados (`ollama_chat/`; `github_copilot/` y `anthropic/` gastan cuota) aceptan
  `stream_options` (si no, el código repite sin él);
- en qué fragmento llega el uso: con `choices: []` o pegado al último. El código toma el último que llegue, así que
  funciona en los dos casos;
- el valor real de `x-litellm-model-name`, con y sin streaming.

Ninguno de los tres bloquea: el código tolera cualquiera de las respuestas posibles. Pero el CHANGELOG lo marca como
pendiente hasta comprobarlo.

## Veredicto

**GO** para el PR de 3.1.0 a `develop`, con lo pendiente de verificar anotado.
