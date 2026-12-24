# Cliente único de IA (2.0)

`LlmClient` es, desde 2.0.0, el único camino por el que doc_organize envía algo a un modelo. Sustituye a los cuatro
clientes de 1.x (clasificación, clasificación por manifiesto, enriquecimiento y borrador de taxonomía); ver
[De 1.x a 2.0](../guides/migracion_2_0.md).

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    A[settings_from_env / AiSettings] --> C[LlmClient]
    B[PromptRegistry: prompt de la tarea] --> C
    S[Servicios: classify_document, enrich_document, draft_taxonomy] --> C
    C --> R[Redacción de credenciales]
    R --> K{¿Está en AiResultCache?}
    K -->|sí| V[Validación con parse]
    K -->|no| P[LiteLLM Proxy: json_schema estricto]
    P -->|HTTP 400| J[Una vez: json_object]
    P --> T{¿Es JSON?}
    J --> T
    T -->|sí| V
    T -->|no, 3.1.0| E[Una vez: esquema en el mensaje del sistema]
    V -->|"bloque de código que no pasa parse, 3.4.2"| E
    E -->|JSON| V
    E -->|sigue sin serlo| X[AiStructuredOutputUnsupportedError]
    V --> L[LlmResult]
```

```python
from doc_organize.ai import LlmClient, PromptRegistry, settings_from_env

settings = settings_from_env()  # None si la IA no está configurada
async with LlmClient(settings) as client:
    messages = PromptRegistry(project.root_path).get("enrich").render(max_keywords=8, title=title, content=text)
    result = await client.complete_json("enrich", messages, schema=esquema, parse=validar)
```

### Qué hace en cada llamada

- **Redacta** las credenciales de cada mensaje antes de enviarlo (`AiSettings.redact_credentials`, por defecto
  activado) y devuelve el recuento por regla en `LlmResult.redacted`. Si el contenido es una lista de partes, redacta el
  texto de cada una (4.2.0). No lo detecta todo:
  [qué se le escapa](../functional/context.md#credenciales-en-el-texto-170).
- Pide **`json_schema` estricto** con el esquema de la tarea. Si el proxy lo rechaza (HTTP 400), cae **una vez** a
  `json_object` y lo recuerda para ese modelo. Si el modelo ignora el formato y responde con algo que no es JSON (3.1.0),
  repite **una vez** con el esquema en un mensaje del sistema y lo recuerda; si sigue sin serlo,
  `AiStructuredOutputUnsupportedError` (ver [Salida estructurada ignorada](#salida-estructurada-ignorada-310)). La
  respuesta se **valida siempre** con `parse`; si no vale, `AiResponseError`.
- Reintentos de transporte y ante 429/503 con `Retry-After` (D5); `metadata.tags` con `doc_organize`, `task:<tarea>` y
  las de `AiSettings.tags`.
- Errores: `AiAuthError` (clave rechazada), `AiConnectionError` (red o timeout), `AiResponseError` (respuesta no válida;
  su subclase `AiStructuredOutputUnsupportedError` desde 3.1.0) y `AiError` (cualquier otro).

`complete_with_tools` (una vuelta de conversación con herramientas, para los agentes) y `embed(texts, *, task="embed")`
(embeddings; `task="dedup"` para los duplicados por contenido, cualquier otra tarea lanza `ValueError`) siguen las
mismas reglas. Desde 3.4.2, si el proveedor reparte el mensaje del asistente en varias `choices` (GitHub Copilot con
Claude pone el texto en una y los `tool_calls` en otra), `complete_with_tools` las une: el primer texto y todos los
`tool_calls` en orden (G75). `embed_detailed` (2.2.0) devuelve además el modelo pedido y el que contestó (`EmbeddingResult`).

`model_info(task)` (2.16.0) lee las capacidades del modelo de la tarea del proxy (ver
[Capacidades del modelo](#capacidades-del-modelo-2160)).

`count_tokens(task, messages)` (3.0.0) cuenta los tokens de entrada de una petición antes de enviarla (ver
[Recuento de tokens](#recuento-de-tokens-300)).

`stream_text(task, messages)` (3.1.0) entrega el texto según llega, con el uso al final (ver
[Streaming de texto](#streaming-de-texto-310)). `LlmResult`, `EmbeddingResult` y el evento final del streaming dicen
además el modelo del despliegue que respondió (`deployment_model`, ver
[Modelo del despliegue](#modelo-del-despliegue-310)).

`stream_json(task, messages, schema=, parse=)` (3.4.0) es `complete_json` en streaming: el JSON en bruto según llega y
el valor validado al final (ver [Streaming de JSON](#streaming-de-json-340)).

## 2. API Reference

### Autodoc

::: doc_organize.ai.llm_client
    options:
      show_root_heading: false
      members:
        - LlmClient
        - LlmResult
        - ModelInfo
        - TokenCount
        - LlmTextDelta
        - LlmStreamEnd
        - LlmJsonEnd
        - DEPLOYMENT_MODEL_HEADER

::: doc_organize.ai.partial_json
    options:
      show_root_heading: false
      members:
        - parse_partial_json

::: doc_organize.ai.settings
    options:
      show_root_heading: false
      members:
        - settings_from_env
        - legacy_variables

### Contratos

#### Configuración

`AiSettings`: un LiteLLM Proxy, una clave general y un modelo (y si se quiere una clave propia, D12) por **tarea**:
`classify`, `enrich`, `taxonomy_design`, `agent`, `embed`, `dedup` (2.2.0, duplicados por contenido; `embed` y `dedup`
son tareas de embeddings, `EMBEDDING_TASKS`) y `answer` (2.16.0, respuestas fundamentadas: ver
[Respuestas fundamentadas](grounding.md)). Una tarea sin configurar usa el alias recomendado `doc-organize-<tarea>`
(con guiones: `doc-organize-taxonomy-design`); los alias se recomiendan pero no se exigen. Cada respuesta tiene un tope de tokens
(`TaskSettings.max_tokens`; por defecto `DEFAULT_MAX_TOKENS`: 1024 en `classify`, 512 en `enrich`, 4096 en
`taxonomy_design` y en `agent`, 2048 en `answer`) que corta las respuestas que se desbocan; una respuesta cortada no pasa la validación y cuenta como
fallo.

| Variable de entorno | Para qué |
|---|---|
| `DOC_ORGANIZE_LITELLM_BASE_URL` | URL del proxy |
| `DOC_ORGANIZE_LITELLM_VIRTUAL_KEY` | Clave general |
| `DOC_ORGANIZE_LITELLM_MODEL_<TAREA>` | Modelo de la tarea (`CLASSIFY`, `ENRICH`, `TAXONOMY_DESIGN`, `AGENT`, `EMBED`, `DEDUP`, `ANSWER`) |
| `DOC_ORGANIZE_LITELLM_VIRTUAL_KEY_<TAREA>` | Clave propia de la tarea (opcional) |

Las variables de 1.x (`DOC_ORGANIZE_LITELLM_CLASSIFICATION_*`, `_TAXONOMY_CLASSIFICATION_*`, `_ENRICHMENT_*`,
`_TAXONOMY_MANIFEST_DRAFT_*`) **ya no se leen**: si alguna está definida, `settings_from_env` lanza
`AiConfigurationError` con la equivalente de cada una (D15). Así una actualización sin reconfigurar no deja la IA
desactivada en silencio.

#### Ajustes por tarea

Cada tarea puede tener, en `TaskSettings`, además de su modelo y su clave:

| Campo | Para qué |
|---|---|
| `max_tokens` | Tope de tokens de la respuesta (por defecto, `DEFAULT_MAX_TOKENS`) |
| `timeout_s` | Timeout de cada llamada de la tarea (por defecto, el de `AiSettings`): un borrador de taxonomía o un agente con un modelo local tardan más que una clasificación |
| `retries` | Reintentos de transporte de la tarea (por defecto, los de `AiSettings`) |
| `max_documents` | Documentos como mucho por construcción en la fase de la tarea (`classify`, `enrich`); con `ContextBuilder.build(ai_max_documents=)`, manda el menor |

`default_model_alias(task)` da el alias que se usa si la tarea no tiene modelo configurado (`doc-organize-<tarea>`).

```python
settings = AiSettings(
    base_url="http://localhost:4000", virtual_key=clave,
    tasks={
        "classify": TaskSettings(model="clasificador", max_documents=200),
        "enrich": TaskSettings(model="clasificador", max_documents=50),
        "taxonomy_design": TaskSettings(model="grande", timeout_s=600, retries=1),
    },
)
```

#### La tarea `answer` (2.16.0)

Para responder preguntas sobre los documentos con citas (el chat de doc_organize_web). Tiene su propio modelo
(`doc-organize-answer` por defecto), clave, `max_tokens` y timeout: no reutiliza `agent`, para que la configuración y el
presupuesto vayan aparte. `DEFAULT_MAX_TOKENS["answer"]` es 2048: una cita de 300 caracteres son unos 75–90 tokens, así
que caben unas 8 afirmaciones con dos citas cada una sin reservar media ventana de un modelo de 8k (como haría 4096).
Si hace falta más, se sube con `TaskSettings(max_tokens=)`.

La librería **no trae prompt** para `answer`: lo compone quien llama, que además lo versiona. `PromptRegistry().get("answer")`
lanza `AiConfigurationError` y lo explica (salvo que el proyecto tenga `.doc_organize/prompts/answer.md`). La llamada es
`complete_json("answer", mensajes, schema=grounded_answer_schema(), parse=GroundedAnswer.model_validate)` y la
comprobación de las citas, `validate_citations` (ver [Respuestas fundamentadas](grounding.md)). `check_environment`
comprueba `answer` solo si tiene modelo o clave propios.

#### Capacidades del modelo (2.16.0)

`await client.model_info(task)` devuelve un `ModelInfo` con la ventana de entrada (`max_input_tokens`), la salida
máxima (`max_output_tokens`), si admite herramientas (`supports_function_calling`) y si admite salida estructurada
(`supports_response_schema`) del modelo de la tarea. Cada campo es `None` si el proxy no lo dice.

Lo verificado en el código de LiteLLM (1.112.2, `litellm/proxy/proxy_server.py`, `model_info_v1`):

- `GET /model/info` (también `/v1/model/info`) exige la clave (`user_api_key_auth`), que va en la cabecera
  `Authorization`, nunca en la URL.
- Responde `{"data": [{"model_name", "litellm_params", "model_info"}, ...]}` con los modelos que puede usar esa clave.
  Con un proxy de un solo modelo (`litellm --model`), `data` es un objeto, no una lista.
- **No filtra por nombre**: solo admite `litellm_model_id`, el id de un despliegue. `model_info` pide la lista y se queda
  con las entradas cuyo `model_name` es el modelo configurado para la tarea (`model_for`).
- En `model_info` están `max_input_tokens`, `max_output_tokens`, `supports_function_calling` y
  `supports_response_schema` (`ModelInfoBase` y `ProviderSpecificModelInfo` en `litellm/types/utils.py`). Lo que diga el
  `model_info` del `config.yaml` del proxy prevalece sobre su mapa de modelos. No se usa `max_tokens`, que en LiteLLM
  unas veces es la salida y otras la ventana.

Si el alias tiene varios despliegues, un campo solo se da si lo dicen todos: el menor de los números, y `True` solo si
todos lo admiten. `ModelInfo.deployments` dice cuántos hay. Con `0` (`found` es `False`), el proxy no lista el modelo
para esa clave.

Son datos de configuración, no una medida: Ollama corta en silencio con un `num_ctx` pequeño aunque el modelo admita
más. Compara `LlmResult.usage.prompt_tokens` con lo estimado tras cada llamada.

```python
info = await client.model_info("answer")
if info.max_input_tokens is not None and tokens_estimados > info.max_input_tokens:
    ...  # recorta las fuentes o avisa
```

#### Recuento de tokens (3.0.0)

`await client.count_tokens(task, messages, *, tools=None, schema=None, schema_name=None, call_endpoint=False)` devuelve
un `TokenCount` con los tokens de entrada (`total_tokens`) de la petición que se enviaría, sin llamar al modelo ni gastar
tokens. Los mensajes se redactan igual que en `complete_json` (`TokenCount.redacted`). Con `tools` o `schema` se envían
las mismas herramientas o el mismo `response_format` que la llamada real. El `response_format` es `json_schema`
estricto, o `json_object` si el modelo ya lo rechazó en la sesión. Si el modelo ya ignoró el formato en la sesión
(3.1.0), se cuenta también el mensaje del sistema con el esquema, como en la llamada real.

Lo verificado en el código de LiteLLM (rama `main`, 2026-12, `litellm/proxy/proxy_server.py`, `token_counter`):

- `POST /utils/token_counter` exige la clave (`user_api_key_auth`), que va en la cabecera `Authorization`, nunca en la
  URL. El cuerpo es `TokenCountRequest`: `model` obligatorio, `messages`, `tools`, `response_format` y otros opcionales.
- El proxy resuelve el alias con su router. Cuenta con el modelo del despliegue (`litellm_params.model` sin el prefijo
  del proveedor), que devuelve en `model_used`, y suma las herramientas y el formato de chat que sabe añadir.
- Por defecto cuenta en local (`count_source = "local_estimate"`) con el tokenizador que elige `select_tokenizer`:
  `huggingface_tokenizer` para los modelos que conoce o con `custom_tokenizer` en su `model_info`, y
  `openai_tokenizer` para los de OpenAI y como respaldo para todos los demás (cl100k, una aproximación).
- Con `?call_endpoint=true` (`call_endpoint=True`) usa la API de recuento del proveedor si la tiene (Anthropic, Google,
  etc.): `count_source = "provider"` (`TokenCount.from_provider`), exacto. Si no la tiene, estima en local.
- Un contenido que no sabe contar es un 400 (`AiError`). Las versiones antiguas de LiteLLM sin `count_source` dan
  `None` en ese campo.

Uso en el chat: antes de llamar, comparar con la ventana (`ModelInfo.max_input_tokens`). Después de llamar, comparar con
`LlmResult.usage.prompt_tokens`: si el modelo ha recibido claramente menos, hubo truncado. Ollama corta en silencio con
un `num_ctx` pequeño. Con un tokenizador de respaldo el recuento es aproximado, así que conviene dejar margen.

```python
count = await client.count_tokens("answer", mensajes, schema=grounded_answer_schema())
info = await client.model_info("answer")
if info.max_input_tokens is not None and count.total_tokens > info.max_input_tokens:
    ...  # recorta las fuentes o avisa
```

#### Salida estructurada ignorada (3.1.0)

Algunos modelos aceptan `json_schema` sin protestar y responden igualmente en Markdown o en prosa: el proxy no da un
400, así que la caída a `json_object` no se activa. Desde 3.1.0, `complete_json` sigue esta escalera:

1. `json_schema` estricto, o `json_object` si el modelo ya dio un 400 en la sesión.
2. Un 400 → `json_object`, una vez, y se recuerda para ese modelo.
3. La respuesta trae texto que no es JSON → se repite **una vez** con `json_object` y un mensaje del sistema con el
   esquema (detrás de los mensajes `system` iniciales). Se recuerda el modelo: sus llamadas siguientes de la sesión van
   directas a este paso, con una sola petición. Queda un aviso en el log, sin el contenido de la respuesta.
4. Sigue sin ser JSON → `AiStructuredOutputUnsupportedError`: el modelo no sirve para salida estructurada. Es una
   subclase de `AiResponseError` (quien ya la capturaba sigue funcionando), con `task` y `model`, y su mensaje no lleva
   el contenido de la respuesta.

Cuándo **no** se repite:

- La respuesta se cortó por `max_tokens`: `AiResponseError`, sin repetir ni recordar el modelo. Cuenta como corte
  `finish_reason == "length"` y también que `completion_tokens` llegue a `max_tokens`, porque Ollama informa `stop`
  aunque corte (ver la verificación de abajo). Repetir con el esquema no lo arregla, y un `max_tokens` corto no debe marcar como incompatible a un modelo que
  sí cumple.
- La respuesta no tiene el formato de chat (sin `choices`, `message` o `content` de texto): `AiResponseError`, como
  antes.
- El JSON es válido pero no pasa `parse`: `AiResponseError`, como antes. El problema no es el formato.

Una respuesta que es **entera** un bloque de código Markdown (` ```json … ``` `) se acepta como JSON en cualquier paso y
se valida igual. Con texto alrededor del bloque no es JSON. Desde 3.4.2 (G74), si ese bloque no pasa `parse` en el
primer paso, el modelo ignoró el formato pedido y escribió su propio JSON (Claude por GitHub Copilot): se repite una vez
con el esquema en el mensaje del sistema y se recuerda. Un JSON sin bloque que no pasa `parse` no se repite.

Desde 3.4.4 (G76), en ese paso con el esquema en el mensaje del sistema también vale el **primer bloque de código con
JSON aunque haya texto antes o después**: Claude Sonnet 4.6 por GitHub Copilot contesta con una frase, el JSON en una
valla y otra frase. En el primer paso (`json_schema`) no: texto suelto alrededor del JSON sigue contando como formato
ignorado, para no aceptarlo de un modelo que sí respeta el esquema. Si ningún bloque trae JSON,
`AiStructuredOutputUnsupportedError`, como antes.

`LlmResult.schema_in_prompt` dice si el esquema fue en el mensaje del sistema (entonces `response_format` es
`json_object`).

```python
from doc_organize import AiStructuredOutputUnsupportedError

try:
    result = await client.complete_json("answer", mensajes, schema=grounded_answer_schema(), parse=GroundedAnswer.model_validate)
except AiStructuredOutputUnsupportedError as error:
    ...  # el modelo de error.task (error.model) no sirve para esta tarea: elegir otro
```

#### Streaming de texto (3.1.0)

```python
async def stream_text(
    task, messages, *, max_tokens=None, temperature=0.0, chunk_timeout_s=None, on_redacted=None
) -> AsyncGenerator[LlmStreamEvent, None]
```

Pide texto a la tarea y lo entrega según llega: varios `LlmTextDelta(text)` y, si todo va bien, un `LlmStreamEnd` al
final con todo el texto (`text`), el uso (`usage`), el motivo de fin (`finish_reason`), el campo `model` de los
fragmentos (`served_model`), el modelo del despliegue (`deployment_model`) y lo redactado (`redacted`). Si algo falla,
en vez del evento final hay una excepción. Los dos eventos tienen `kind` (`"delta"` o `"end"`) para distinguirlos sin
`isinstance`.

- **Petición**: `POST /chat/completions` con `stream: true` y `stream_options: {"include_usage": true}`, el modelo y la
  clave de la tarea (en la cabecera `Authorization`), los mensajes redactados como en `complete_json` y
  `metadata.tags`. `max_tokens=None` usa el de la tarea; `temperature` es 0 por defecto. Va por el mismo transporte que
  el resto de llamadas (el inyectado, si lo hay): una petición por stream.
- **Antes del stream** se comporta como las demás llamadas: reintentos de transporte, espera compartida ante 429/503 con
  `Retry-After`, `AiAuthError` ante 401/403 y `AiError` ante cualquier otro error. Si el proxy rechaza `stream_options`
  (400), se repite una vez sin él y, si funciona, se recuerda para el modelo: su `usage` puede quedar vacío.
- **Durante el stream** no se reintenta nada (se duplicaría texto). Un error del proxy a mitad (`{"error": …}`) es
  `AiAuthError` con el código 401/403 y `AiError` con cualquier otro; el mensaje lleva solo el código y el tipo del
  error, nunca su texto. Un fragmento que no es JSON es `AiResponseError`. Un corte sin `[DONE]` ni `finish_reason`, un
  fallo de red o más de `chunk_timeout_s` segundos sin ninguna línea (los `: ping` del proxy cuentan) son
  `AiConnectionError`.
- **`chunk_timeout_s`**: `None` usa el timeout de la tarea. La espera hasta el primer fragmento la cubre el timeout de la
  tarea (o este, si es mayor): el proxy no envía las cabeceras hasta tenerlo.
- **Cierre**: si se cancela la tarea que itera, la respuesta y su conexión se cierran. Para salir antes de tiempo
  (`break`) y cerrar en el acto, itera dentro de `contextlib.aclosing`; sin él, la conexión queda abierta hasta que el
  recolector cierre el generador.
- **Validación**: `ValueError` si `messages` está vacío, si `max_tokens` es menor que 1 o si `chunk_timeout_s` no es un
  número positivo finito (al empezar a iterar).
- **Logs**: nunca llevan el texto de los mensajes ni de los fragmentos, la URL ni la clave.

```python
from contextlib import aclosing

async with LlmClient(settings) as client:
    async with aclosing(client.stream_text("answer", mensajes, chunk_timeout_s=60)) as eventos:
        async for evento in eventos:
            if evento.kind == "delta":
                await enviar_al_navegador(evento.text)
            else:
                registrar_uso(evento.usage, evento.deployment_model)
```

Lo verificado en el código de LiteLLM Proxy **1.110.1** (la versión de `deploy/litellm`; etiqueta `v1.110.1`,
`litellm/proxy/proxy_server.py` y `litellm/proxy/common_request_processing.py`):

| # | Hecho |
|---|---|
| L1 | Un evento SSE `data: <json>` por fragmento y `data: [DONE]` al final |
| L2 | Puede intercalar comentarios `: ping` para mantener viva la conexión |
| L3 | Un error antes del primer fragmento llega como respuesta JSON con su código HTTP, no como SSE |
| L4 | Un error a mitad de stream llega como `data: {"error": {...}}`, seguido de `data: [DONE]` |
| L5 | Respeta el `stream_options: {"include_usage": true}` del cliente y no quita el fragmento de uso |
| L6 | Reescribe el `model` de cada fragmento al alias pedido; el modelo real va en la cabecera `x-litellm-model-name` |
| L7 | Las cabeceras del stream se resuelven tras esperar el primer fragmento |

**Verificado contra un proxy en marcha** (LiteLLM Proxy 1.110.1, 2026-12-07) con Ollama (`qwen2.5-coder:14b`,
`qwen3.5:9b` y el alias `doc-organize-enrich`) y GitHub Copilot (alias `bench-answer-copilot` →
`github_copilot/gpt-4.1`):

| Punto | Resultado |
|---|---|
| `stream_options` | Lo aceptan los dos proveedores (200, sin la repetición sin él) |
| Fragmento del uso | El último antes de `[DONE]`, aparte: `choices: []` y después del que trae `finish_reason` |
| `x-litellm-model-name` | El despliegue con su proveedor: `ollama_chat/qwen2.5-coder:14b`, `github_copilot/gpt-4.1`. El campo `model` (`served_model`) trae el alias. Igual con y sin stream |
| Corte por `max_tokens` | Copilot informa `finish_reason: "length"`; Ollama, `"stop"`. Por eso `stream_text` y `complete_json` cuentan como corte que `completion_tokens` llegue a `max_tokens`: entonces `LlmStreamEnd.finish_reason` es `"length"` |
| Modelos de razonamiento (Ollama `qwen3.5:9b`) | El razonamiento llega en `delta.reasoning_content`, que `stream_text` no entrega: solo `content`. Con un `max_tokens` bajo, todo se va en razonamiento y el stream termina sin ningún `LlmTextDelta` y con `text` vacío |

Límites que quedan: sin `max_tokens` (el de la tarea es `None` si se configura así) no se puede detectar un corte que
el proveedor informe como `stop`; y para streaming conviene un modelo sin razonamiento o un `max_tokens` holgado.

#### Streaming de JSON (3.4.0)

```python
async def stream_json(
    task, messages, *, schema, parse, schema_name=None, chunk_timeout_s=None, on_redacted=None,
) -> AsyncGenerator[LlmTextDelta | LlmJsonEnd[T], None]
```

Es `complete_json` en streaming, para mostrar una respuesta estructurada mientras el modelo la escribe sin cambiar la
petición: los mismos mensajes redactados, `json_schema` estricto, temperatura 0 y el `max_tokens` de la tarea, con
`stream: true` y `stream_options.include_usage`. Entrega varios `LlmTextDelta(text)` con el JSON **en bruto** y, si
todo va bien, un `LlmJsonEnd` con el valor ya validado por `parse` (`value`), el texto entero, el formato usado, el uso,
el motivo de fin, los modelos (`served_model`, `deployment_model`), lo redactado y `schema_in_prompt`
(`LlmJsonStreamEvent = LlmTextDelta | LlmJsonEnd`). Lo que no sea el `LlmJsonEnd` no está validado.

La escalera de formatos es la de `complete_json` (ver [Salida estructurada ignorada](#salida-estructurada-ignorada-310)),
con dos diferencias que impone el streaming:

| Caso | `complete_json` | `stream_json` |
|---|---|---|
| HTTP 400 con `json_schema` | `json_object`, una vez, y se recuerda | Igual (y otro 400 con `stream_options` → sin él, como `stream_text`) |
| El modelo no responde con JSON | Lo ve al final: repite con el esquema en el mensaje del sistema | Lo ve en el **primer carácter** que no sea espacio: si no es `{` ni `[`, corta el stream **sin haber entregado nada** y repite con el esquema en el mensaje del sistema; se recuerda igual |
| Responde con un bloque de código (3.4.2, G74) | Lo acepta si pasa `parse`; si no, repite con el esquema en el mensaje del sistema | Sin el esquema en el mensaje del sistema, la valla cuenta como formato ignorado: corta y repite como arriba. Con él, la valla se acepta |
| Texto antes o después de un bloque de código, con el esquema en el mensaje del sistema (3.4.4, G76) | Vale el primer bloque con JSON | No corta: lee el stream entero **sin entregar `LlmTextDelta`** y al final vale el primer bloque con JSON. Con esos modelos no hay avance, pero sí respuesta |
| Empieza como JSON pero no lo es al final | Repite con el esquema | `AiResponseError`: el texto ya se entregó |
| Corte por `max_tokens` | `AiResponseError` | `AiResponseError` (con la misma corrección de `finish_reason` para Ollama) |
| Caché de resultados | `cache=` | No hay |

Las peticiones cortadas en el paso del esquema no dan uso: el `usage` del `LlmJsonEnd` es el de la petición que
respondió. Cerrar y cancelar, como en `stream_text`: `contextlib.aclosing(...)` para salir con `break`.

Para pintar el avance, `parse_partial_json(texto)` lee lo recibido hasta ahora: cierra la cadena, los objetos y las
listas abiertos, descarta el último elemento si está a medias de una forma que no se puede cerrar (una clave sin
valor, un número o un literal cortados) y quita la valla de un bloque de código. Devuelve `None` si aún no hay nada
que leer. Lo que devuelve puede cambiar con el siguiente trozo (una cadena crece, un valor de `enum` está a medias);
no depende del orden de las claves (Copilot las escribe en orden alfabético, así que `citations` llega antes que
`text`).

```python
from contextlib import aclosing

from doc_organize import GroundedAnswer, LlmJsonEnd, grounded_answer_schema, parse_partial_json

recibido = ""
async with aclosing(
    client.stream_json("answer", mensajes, schema=grounded_answer_schema(), parse=GroundedAnswer.model_validate)
) as eventos:
    async for evento in eventos:
        if isinstance(evento, LlmJsonEnd):
            respuesta = evento.value  # GroundedAnswer validada: ahora se validan las citas
        else:
            recibido += evento.text
            borrador = parse_partial_json(recibido) or {}
            mostrar([claim.get("text", "") for claim in borrador.get("claims", []) if isinstance(claim, dict)])
```

**Verificado contra un proxy en marcha** (LiteLLM Proxy 1.110.1, 2026-12-07) con el esquema de
`grounded_answer_schema()`: Ollama (`bench-answer-qwen35-9b` → `ollama_chat/qwen3.5:9b`) y GitHub Copilot
(`bench-answer-copilot` → `github_copilot/gpt-4.1`) aceptan `json_schema` estricto con `stream: true`, entregan el
JSON por tokens (260 y 118 fragmentos) y es válido al terminar, con el uso en el último fragmento. Con `qwen3.5:9b` en
CPU el primer texto llega a los 11,7 s de una respuesta de 23 s; con `gpt-4.1`, a los 1,6 s de 2,1 s.

#### Modelo del despliegue (3.1.0)

LiteLLM reescribe el campo `model` de las respuestas al alias pedido (L6), así que `served_model` (2.2.0) suele dar el
alias y no el modelo de detrás. Desde 3.1.0, `LlmResult`, `EmbeddingResult` y `LlmStreamEnd` tienen además
`deployment_model`, leído de la cabecera `x-litellm-model-name` del proxy (`DEPLOYMENT_MODEL_HEADER`): el modelo del
despliegue que respondió. Es `None` si la cabecera no viene (otro proxy, o una respuesta de la caché de resultados).
`served_model` no cambia de significado.

#### Servicios por tarea

| Servicio | Tarea | Devuelve |
|---|---|---|
| `classify_document(llm, prompts, *, axes, title, content, profile="")` | `classify` | `ClassificationAnswer`: por eje pedido (`AxisRequest.from_axis(eje)` o `AxisRequest.from_slugs(clave, slugs)`), un `AxisAnswer` con sus `choices` (`AxisChoice`: `slug`, `confidence`, `evidence`, `evidence_verified`; uno como mucho, o 5 si el eje es múltiple) y `reasoning`. El esquema lleva un `enum` con los slugs de cada eje; un valor fuera del catálogo se descarta |
| `enrich_document(llm, prompts, *, title, content, profile="")` | `enrich` | `DocumentEnrichmentResult` (descripción y hasta 8 palabras clave, limpias), a partir del extracto (hasta `MAX_CONTENT_CHARS`) entre delimitadores |
| `draft_taxonomy(llm, prompts, documents)` | `taxonomy_design` | `TaxonomyManifestDraftResult` sin slugs repetidos, con descripciones y un perfil inicial (`profile`: contexto, reglas de desempate y glosario); `.to_manifest()` y `render_taxonomy_manifest_markdown` para revisarlo (el perfil va en las secciones del cuerpo) |

Todos devuelven `LlmResult` (`value`, `model`, `response_format`, `usage`, `redacted`, `cached`, `served_model` y,
desde 3.1.0, `schema_in_prompt` y `deployment_model`);
`classify_document` y `enrich_document` aceptan además `on_redacted` para anotar lo redactado por documento. `ContextBuilder.build(llm=..., ai_scope="unclassified", enrich=True)` los usa por
dentro. La clasificación envía el catálogo con nombres y descripciones, el perfil del proyecto y el extracto (ver
abajo); el enriquecimiento, el perfil y un extracto más corto (4000 caracteres, como en 1.x).

## 3. Componentes y Clases

### Caché de resultados

`AiResultCache(project_root)` guarda cada respuesta en `<raíz>/.doc_organize/ai_cache/`, bajo la huella de **lo que se
enviaría**: tarea, modelo, mensajes ya redactados (prompt, catálogo y documento), esquema y si se redactó. Con
`complete_json(..., cache=cache)` (o `classify_document(..., cache=)`/`enrich_document(..., cache=)`), una petición
idéntica a una ya hecha no llama al modelo: el resultado se vuelve a validar y sale con `LlmResult.cached=True`. Cambiar
el documento, el prompt (o su versión), el modelo, el catálogo o la redacción cambia la huella y se vuelve a preguntar.
Una entrada ilegible o que ya no pasa la validación se ignora.

`ContextBuilder.build(ai_cache=True)` (por defecto) la usa: **reconstruir un contexto sin cambios no hace ninguna
llamada**. Los documentos resueltos con la caché cuentan en `AiPhaseStats.cached`, no en `sent`, y no consumen
`ai_max_documents`. `ai_cache=False` la desactiva. `prune_ai_cache(project_root, max_age_days=90)` borra las entradas
que llevan ese tiempo sin usarse (leer una entrada renueva su fecha).

La caché guarda respuestas derivadas del contenido (justificaciones, descripciones), del texto ya redactado, nunca las
claves: trátala como `Conversión/`.

### Lo que recibe el modelo (2.0.0, M5)

Para que el modelo clasifique como lo haría alguien del proyecto, M5 cambia lo que se le envía en la tarea `classify`
(prompt versión 2):

- **`.json` completo** (`read_conversion_document`): título, fragmentos con su ruta de títulos de sección y huella del
  original (hasta 1.7 se descartaban los títulos).
- **Extracto** (`doc_organize.ai.excerpt.build_document_excerpt`, hasta 4500 caracteres): título, carpeta (dos niveles
  como mucho), metadatos, esquema de títulos, el comienzo con texto de verdad (sin portadas ni índices) y los fragmentos
  que mencionan términos del catálogo, aunque estén al final. Determinista; `EXCERPT_VERSION` identifica su forma.
- **Perfil del proyecto** (`ProjectProfile`, `TaxonomyManifest.profile`): las secciones `## Contexto del proyecto`,
  `## Reglas de desempate`, `## Glosario` y `## Ejemplos` del cuerpo del manifiesto o la plantilla, más las de
  `<raíz>/.doc_organize/profile.md`, que se añaden detrás (D11). Como mucho 8000 caracteres y 20 ejemplos, sin
  caracteres de control.
- **Catálogo con nombres y descripciones** (`render_catalog`): por eje, su nombre, si admite varios valores y qué
  clasifica, y cada valor con su nombre y descripción, una línea cada uno. El modelo solo puede responder slugs (`enum`).

El mensaje `system` lleva las instrucciones, el perfil y el catálogo (el mismo prefijo en todo el proyecto); el `user`,
solo el extracto entre `<<<DOCUMENTO` y `DOCUMENTO>>>` (el texto del documento no puede cerrar el bloque). El modelo
responde, por eje, `values`: una lista de `{value, confidence, evidence}`, donde `evidence` es un fragmento del
documento copiado tal cual (de 3 a 15 palabras). La cita se comprueba contra lo enviado, sin distinguir mayúsculas,
acentos ni espacios, sin las comillas que la rodeen y, si lleva puntos suspensivos, trozo a trozo
(`AxisChoice.evidence_verified`); **si no aparece, la confianza del valor queda justo por debajo del umbral del eje**
(D10): el valor se conserva en el contexto, con su cita, para revisarlo. En los ejes que solo etiquetan, los valores
por debajo del umbral del eje se descartan.

`render_prompt_preview(manifest)` devuelve los mensajes que recibiría el modelo con ese manifiesto, sin llamar a nadie:
para revisar el catálogo y el perfil antes de gastar llamadas.

### Prompts

`PromptRegistry` da el prompt de cada tarea: un `.md` empaquetado con front matter (`id`, `version`) y las secciones
`## system` y `## user`, con marcadores `$nombre`. Un proyecto puede sustituirlo con
`<raíz>/.doc_organize/prompts/<tarea>.md`. `PromptTemplate.provenance(modelo)` da el `PromptProvenance` (id, versión,
origen, SHA-256 y modelo) que se guardará en el contexto. Las instrucciones y el catálogo van en `system` y el documento
en `user`: el prefijo es el mismo entre documentos y el proveedor puede cachearlo.

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `httpx` (extra `ai`) | Cliente HTTP async de `LlmClient` | Sí | `doc_organize.ai` no se puede importar |
| LiteLLM Proxy (`DOC_ORGANIZE_LITELLM_BASE_URL`, `DOC_ORGANIZE_LITELLM_VIRTUAL_KEY`) | Enrutar cada tarea a su modelo | Sí, para llamar a un modelo | Sin `DOC_ORGANIZE_LITELLM_BASE_URL`, `settings_from_env()` devuelve `None`: la IA no está configurada |

## 5. Ejemplos Relacionados

- [Ejemplo: Cliente de IA sin red](../examples/llm-client.md): `AiSettings`/`TaskSettings` y `LlmClient` sobre `httpx.MockTransport`, con una llamada de `embed` y una de `complete_json`, la redacción de credenciales y `LlmResult`
