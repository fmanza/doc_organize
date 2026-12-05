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
    P --> V
    J --> V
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
  activado) y devuelve el recuento por regla en `LlmResult.redacted`.
- Pide **`json_schema` estricto** con el esquema de la tarea. Si el proxy lo rechaza (HTTP 400), cae **una vez** a
  `json_object` y lo recuerda para ese modelo. La respuesta se **valida siempre** con `parse`; si no vale,
  `AiResponseError`.
- Reintentos de transporte y ante 429/503 con `Retry-After` (D5); `metadata.tags` con `doc_organize`, `task:<tarea>` y
  las de `AiSettings.tags`.
- Errores: `AiAuthError` (clave rechazada), `AiConnectionError` (red o timeout), `AiResponseError` (respuesta no válida)
  y `AiError` (cualquier otro).

`complete_with_tools` (una vuelta de conversación con herramientas, para los agentes) y `embed(texts, *, task="embed")`
(embeddings; `task="dedup"` para los duplicados por contenido, cualquier otra tarea lanza `ValueError`) siguen las
mismas reglas. `embed_detailed` (2.2.0) devuelve además el modelo pedido y el que contestó (`EmbeddingResult`).

`model_info(task)` (2.16.0) lee las capacidades del modelo de la tarea del proxy (ver
[Capacidades del modelo](#capacidades-del-modelo-2160)).

`count_tokens(task, messages)` (3.0.0) cuenta los tokens de entrada de una petición antes de enviarla (ver
[Recuento de tokens](#recuento-de-tokens-300)).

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
estricto, o `json_object` si el modelo ya lo rechazó en la sesión.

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

#### Servicios por tarea

| Servicio | Tarea | Devuelve |
|---|---|---|
| `classify_document(llm, prompts, *, axes, title, content, profile="")` | `classify` | `ClassificationAnswer`: por eje pedido (`AxisRequest.from_axis(eje)` o `AxisRequest.from_slugs(clave, slugs)`), un `AxisAnswer` con sus `choices` (`AxisChoice`: `slug`, `confidence`, `evidence`, `evidence_verified`; uno como mucho, o 5 si el eje es múltiple) y `reasoning`. El esquema lleva un `enum` con los slugs de cada eje; un valor fuera del catálogo se descarta |
| `enrich_document(llm, prompts, *, title, content, profile="")` | `enrich` | `DocumentEnrichmentResult` (descripción y hasta 8 palabras clave, limpias), a partir del extracto (hasta `MAX_CONTENT_CHARS`) entre delimitadores |
| `draft_taxonomy(llm, prompts, documents)` | `taxonomy_design` | `TaxonomyManifestDraftResult` sin slugs repetidos, con descripciones y un perfil inicial (`profile`: contexto, reglas de desempate y glosario); `.to_manifest()` y `render_taxonomy_manifest_markdown` para revisarlo (el perfil va en las secciones del cuerpo) |

Todos devuelven `LlmResult` (`value`, `model`, `response_format`, `usage`, `redacted`, `cached`, `served_model`);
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
