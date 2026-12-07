# PLAN · Huecos de doc_organize_web: streaming, salida estructurada, exclusiones en la caché y opciones de conversión (G66, G71, G47, G58, G60, G61)

Sesión `2026-12-07-huecos-web` · skill `new-feature` · base `develop` en `v3.0.0` (`b2d43c7`).

Origen: `doc_organize_web/docs/plan/DOC_ORGANIZE_GAPS.md` (estado 2026-12-05). G66 bloquea la fase 15 del chat de la web.

`develop` tiene cambios locales sin confirmar en `deploy/litellm/docker-compose.override.yml` y
`docs/guides/litellm_proxy_setup.md` (proveedor `github_copilot`). No son de esta sesión y no entran en ningún commit.

## Entregas

| Versión | Huecos | Rama | Por qué juntos |
|---|---|---|---|
| 3.1.0 | G66, G71 (y H1 si se aprueba) | `feat/llm-stream-structured` | Mismo fichero (`ai/llm_client.py`); G66 desbloquea la fase 15 |
| 3.2.0 | G47 | `feat/cache-exclusions` | Solo `cache/` |
| 3.3.0 | G58, G60 y la medición de G61 | `feat/conversion-options` | Mismas rutas: `converter.py`, `ScanOptions` y bloque `conversion` |

En este ciclo, G61 es **medir y decidir**. Si pasa la puerta, su implementación lleva un PLAN propio, porque toca el
contrato de salidas (ver §G61).

Cada versión:

- PR a `develop` (squash);
- `CHANGELOG.md` con el Gxx y su API exacta;
- `COMPATIBILITY.md` y `docs/api/publica.md`;
- `zensical build --strict` en verde.

## Inputs

| Input | Valor |
|---|---|
| Objetivo | Cerrar G66, G71, G47, G58 y G60, y medir G61, sin romper la API pública |
| Módulos | `ai/llm_client.py`, `ai/_http_client_base.py`, `core/exceptions.py`, `cache/cache_manager.py`, `cache/exclusions.py` (nuevo), `converter/converter.py`, `converter/ocr_scheduler.py`, `core/models.py` (`ScanOptions`), `scan/scan_command.py` (`_conversion_kwargs`), `__init__.py` |
| API pública | §Tipos y firmas públicos nuevos |
| Contrato de entrada | Mensajes como en `complete_json`; rutas de la caché absolutas y resueltas (como las guarda el escaneo); opciones de conversión validadas en `ScanOptions` |
| Contrato de salida | Eventos de stream tipados y finitos; excepciones públicas existentes (más una subclase nueva); consultas a la caché sin leerla entera; con las opciones por defecto, Markdown idéntico al de hoy |
| Reglas | Nada se quita ni cambia de firma; lo nuevo es opcional y está desactivado por defecto; secretos nunca en logs, excepciones ni eventos |
| Restricciones | Sin dependencias nuevas (`httpx` ya está en el extra `ai`); tests sin red, sin GPU y sin modelos descargados |
| Motores y formatos | LiteLLM Proxy (SSE), SQLite (`cache.db`), Markdown y `.json` de conversión (formato 2, cambios aditivos) |
| Archivos relevantes | Sí: los módulos de arriba y sus tests |

## Verificación de APIs externas

### LiteLLM Proxy v1.110.1

Es la versión fijada en `deploy/litellm/docker-compose.override.yml`. Se leyó el código de la etiqueta `v1.110.1`
(commit `47b394b`): `litellm/proxy/proxy_server.py` y `litellm/proxy/common_request_processing.py`.

| # | Hecho | Dónde |
|---|---|---|
| L1 | Chat Completions en streaming: un evento SSE `data: <json>\n\n` por fragmento y `data: [DONE]\n\n` al final | `async_data_generator`, `_format_streaming_sse_chunk`, `_OPENAI_STREAM_DONE_FRAME` |
| L2 | Puede intercalar comentarios `: ping\n\n` (keepalive) | `_STREAM_KEEPALIVE` |
| L3 | Un error antes del primer fragmento llega como respuesta JSON con su código HTTP, no como SSE | `create_response` («Error detected in first stream chunk… Returning JSON error response») |
| L4 | Un error a mitad de stream llega como `data: {"error": {...}}`, seguido de `data: [DONE]` | `async_data_generator`, rama `except Exception` |
| L5 | Si el cliente envía `stream_options: {"include_usage": true}`, el proxy lo respeta y no quita el fragmento de uso | `stream_usage_tracking_updates` |
| L6 | El `model` de cada fragmento se reescribe al alias que pidió el cliente (salvo en un fallback). El modelo real del despliegue va en la cabecera `x-litellm-model-name` | `_restamp_streaming_chunk_model`; `_get_deployment_model_name` («The router rewrites the response model field to the model-group alias…») |
| L7 | Las cabeceras del stream se resuelven después de esperar el primer fragmento | `create_response` (`resolved_headers`) |

PENDIENTE DE VERIFICAR contra un proxy en marcha (no basta con leer el código):

- **`stream_options` por proveedor**: si cada uno lo acepta (Ollama, `github_copilot/`). Mitigación: un 400 al abrir
  el stream se reintenta una vez sin `stream_options` (§G66).
- **Posición del uso**: si llega en un fragmento con `choices: []` o pegado al último. Mitigación: se toma el último
  `usage` que llegue, venga donde venga.
- **`x-litellm-model-name`**: su valor real, con y sin streaming (H1).

### Docling 2.156.0 y docling-core 2.109.0

Son las versiones del `.venv`, que coinciden con los mínimos de `pyproject.toml`.

| # | Hecho | Dónde |
|---|---|---|
| D1 | `PdfPipelineOptions.images_scale: float = 1.0` | `docling/datamodel/pipeline_options.py` |
| D2 | El preprocesado renderiza **cada página** a 1.0 y, además, a `images_scale`, aunque no se guarde ninguna imagen: cualquier valor distinto de 1.0 cuesta en todos los PDF | `PagePreprocessingModel._populate_page_images` |
| D3 | Los recortes de figura usan `images_scale`. La descripción de imágenes usa su propia escala (`picture_description_options.scale`) | `pipeline/standard_pdf_pipeline.py` (`generate_picture_images`) |
| D4 | `export_to_markdown(page_break_placeholder: str \| None = None)` y `save_as_markdown(..., page_break_placeholder=None)` | `docling_core/types/doc/document.py` |
| D5 | Docling marca cada salto como `#_#_DOCLING_DOC_PAGE_BREAK_{prev}_{next}_#_#` y luego sustituye todas las marcas por el mismo texto, así que **el número de página se pierde**. Solo hay salto cuando la página del siguiente elemento es mayor: una página sin contenido no deja marcador | `transforms/serializer/common.py` (`_iterate_items`, `_create_page_break`) y `markdown.py` (`serialize_doc`) |
| D6 | `save_as_json(filename, artifacts_dir=None, image_mode=EMBEDDED, indent=2, coord_precision=None, confid_precision=None)` y `load_from_json(filename)` | `docling_core/types/doc/document.py` |
| D7 | En un documento con grupos, Docling coloca el salto **después** del contenido de la página nueva. En PowerPoint (un grupo `chapter` por diapositiva) no hay salto entre la diapositiva 1 y la 2, y sobra uno al final. Numerar a partir de esos saltos hereda el mismo desplazamiento | Probado con un `.pptx` de 3 diapositivas convertido con Docling |
| D8 | Solo PDF, imágenes y PowerPoint tienen página: en PowerPoint, una por diapositiva. En Word (también con un salto de página explícito), HTML y Markdown, `doc.pages` está vacío y `prov` también | Probado convirtiendo un `.md`, un `.html`, un `.docx` y un `.pptx` sintéticos (pipeline simple, sin modelos) |
| D12 | **Corrige D8** (IMPLEMENT de 3.3.0): Excel también tiene páginas, una por hoja (un grupo `sheet` por hoja, con `prov` en su página). D8 no probó un `.xlsx` | Probado con un `.xlsx` sintético de dos hojas (pipeline simple); test `test_pptx_and_xlsx_get_one_marker_per_slide_and_sheet` |
| D9 | `MarkdownDocSerializer(doc=…, params=MarkdownParams())` da el mismo texto que `export_to_markdown()`. `serialize_doc(parts=…)` recibe las partes de primer nivel, y `SerializationResult.get_unique_doc_items()` (público) da los elementos de cada una con su `prov` | `transforms/serializer/markdown.py` y `base.py`; probado con documentos sintéticos y con el `.pptx` |
| D10 | `save_as_markdown(..., image_mode=REFERENCED)` hace una copia profunda con un método privado, `_with_pictures_refs`. Ese método recorre los `PictureItem` y `TrackItem`, toma la imagen con `get_image(doc=…)` (público) y la guarda como `image_{n:06}_{sha256(img.tobytes())}.png`; el contador avanza en cada figura, tenga imagen o no. Se reproduce con API pública: el Markdown sin marcadores sale **idéntico byte a byte** y las imágenes coinciden en nombre y en bytes | `types/doc/document.py` (`_with_pictures_refs`, `_make_copy_with_refmode`), `items/picture/picture.py` (`_image_to_hexhash`); probado con un documento sintético con figuras con y sin imagen |
| D11 | Con `escape_html=True` (el valor por defecto), un `<!--` en el texto del documento sale como `&lt;!--`: el documento no puede colar un marcador. La excepción son los bloques de código, que no se escapan | Probado con `export_to_markdown()` |

## G71 · Salida estructurada ignorada (3.1.0)

Escalera de `complete_json` (lo nuevo, en negrita):

1. `json_schema` estricto; o `json_object` si el modelo ya dio un 400 en la sesión (como hoy).
2. HTTP 400 → `json_object` una vez, y se recuerda (como hoy).
3. **La respuesta trae texto que no es JSON → una sola repetición con `json_object` y el esquema en un mensaje
   `system`. Se recuerda el modelo (`_schema_in_prompt`): sus llamadas siguientes van directas a este paso.**
4. **Sigue sin ser JSON → `AiStructuredOutputUnsupportedError`, subclase de `AiResponseError`, con `task` y `model` y
   sin el contenido de la respuesta.**

Reglas:

- **Respuesta cortada por `max_tokens`** (`finish_reason == "length"`): no cuenta como «no JSON». Sigue siendo
  `AiResponseError`, sin reintento y sin marcar el modelo. Si no, un `max_tokens` corto marcaría como incompatible un
  modelo que sí cumple.
- **Respuesta sin `choices` o sin `message`** (formato roto): tampoco cuenta. Sigue siendo `AiResponseError`, como hoy.
- **JSON válido que no pasa `parse`**: no se reintenta, como hoy. El problema no es el formato.
- **JSON dentro de un único bloque de código Markdown** (```` ```json … ``` ````): se acepta como JSON en cualquier
  paso (D-2) y se sigue validando con el esquema.
- **`count_tokens(schema=…)`**: para los modelos recordados, refleja el paso 3 (el mismo mensaje `system` y
  `json_object`), para contar lo que de verdad se envía.
- **`LlmResult`**: gana `schema_in_prompt: bool = False` (aditivo), que dice si el esquema fue en el mensaje del
  sistema.
- **Públicos**: `AiResponseError` y `AiStructuredOutputUnsupportedError` entran en `doc_organize.__all__`, en
  `WEB_NAMES` de `tests/unit/test_public_api.py` (el test que impide quitarlos) y en `docs/api/publica.md`.
- **Nombre con sufijo `Error`**: ruff tiene activada la familia `N` (regla N818), así que
  `AiStructuredOutputUnsupported` no pasaría el lint.

## G66 · Streaming en `LlmClient` (3.1.0)

```python
async def stream_text(
    self,
    task: AiTask,
    messages: Sequence[Message],
    *,
    max_tokens: int | None = None,          # None: el de la tarea (settings.max_tokens_for)
    temperature: float = 0.0,               # como complete_json y complete_with_tools
    chunk_timeout_s: float | None = None,   # None: el timeout de la tarea
    on_redacted: Callable[[dict[str, int]], None] | None = None,
) -> AsyncGenerator[LlmStreamEvent, None]
```

`ValueError` si `messages` está vacío, si `max_tokens` es menor que 1 o si `chunk_timeout_s` no es positivo.

Eventos (dataclasses congeladas de `doc_organize.ai.llm_client`):

```python
@dataclass(frozen=True)
class LlmTextDelta:
    text: str                      # nunca vacío
    kind: Literal["delta"] = "delta"

@dataclass(frozen=True)
class LlmStreamEnd:                # siempre el último evento, si no hay excepción
    task: AiTask
    model: str                     # alias configurado (model_for)
    text: str                      # todo el texto, unido
    usage: LlmUsage                # cada campo None si el proxy no lo da
    finish_reason: str | None = None
    served_model: str | None = None      # campo `model` de los fragmentos (por L6, suele ser el alias)
    deployment_model: str | None = None  # cabecera x-litellm-model-name (H1, D-3)
    redacted: dict[str, int] = field(default_factory=dict)
    kind: Literal["end"] = "end"

LlmStreamEvent = LlmTextDelta | LlmStreamEnd
```

Comportamiento:

- **Petición**: `POST /chat/completions` con:
  - `stream: true` y `stream_options: {"include_usage": true}`;
  - los mensajes redactados con `_redact`, como en `complete_json`;
  - `max_tokens`, `temperature` y `metadata.tags`;
  - la clave de la tarea en la cabecera.

  Usa el mismo `httpx.AsyncClient` y el mismo transporte inyectado: el envoltorio de la web que cuenta peticiones ve
  una petición por stream.
- **Apertura**: método nuevo `AiHttpClientBase._stream(...)`, un gestor de contexto asíncrono. Mientras no ha llegado
  la respuesta, aplica lo mismo que `_request`:
  - la espera compartida de 429/503 con `Retry-After`;
  - los reintentos de transporte;
  - 401/403 → `AiAuthError`;
  - cualquier otro error → `AiError`.

  El cuerpo del error se lee y se descarta, sin pasar a la excepción (como hoy).
- **400 con `stream_options`**: se repite una vez sin `stream_options`. El modelo solo se recuerda
  (`_no_stream_usage`) si esa repetición funciona; desde entonces su `usage` puede venir vacío.
- **Lectura SSE**:
  - se ignoran las líneas vacías, los comentarios (`:`, L2) y los campos que no son `data`;
  - varias líneas `data:` seguidas se unen con `\n` (norma SSE);
  - `[DONE]` termina el stream.

  De cada fragmento se toma:
  - `choices[0].delta.content` → un `LlmTextDelta`;
  - `finish_reason`;
  - el último `usage`;
  - el primer `model`.
- **Errores en el stream** (L4):
  - `{"error": …}` con código 401/403 → `AiAuthError`;
  - `{"error": …}` con cualquier otro código → `AiError`;
  - un `data` que no es JSON → `AiResponseError`;
  - un fallo de red → `AiConnectionError`.

  El mensaje de la excepción lleva solo el código y el tipo del error, nunca el texto del proveedor. Una vez
  empezado el stream no se reintenta nada, porque se duplicaría texto.
- **Corte sin `[DONE]`**: si ya llegó `finish_reason`, vale; si no, `AiConnectionError`.
- **Timeout entre fragmentos**: `asyncio.timeout(chunk_timeout_s)` por cada línea leída. Los `: ping` también cuentan
  como línea, porque indican que el proxy sigue vivo. Al vencer → `AiConnectionError`.
  - Va en asyncio y no en el `read` de httpx porque `MockTransport` y los transportes envueltos no aplican los
    timeouts de httpx.
  - El `read` de httpx se fija a `max(timeout de la tarea, chunk_timeout_s)` para que no salte antes.
  - El tiempo hasta el primer fragmento lo cubre el timeout de la tarea: el proxy no envía las cabeceras hasta
    tenerlo (L7).
- **Cancelación**: el cuerpo del generador está dentro de `async with self._http._stream(...)`. Si se cancela la tarea
  que itera, `CancelledError` sale en el `await` de la lectura, el contexto se cierra y httpx cierra la respuesta y la
  conexión. Si quien itera sale antes de tiempo (`break`), el cierre solo es inmediato con
  `contextlib.aclosing(...)`. La docstring y la guía lo dicen, con un ejemplo.
- **Logs**: nunca registran el texto de los mensajes ni de los fragmentos, la URL con parámetros ni la clave.

## H1 · `served_model` devuelve el alias (hallazgo fuera de los huecos pedidos)

Por L6, LiteLLM 1.110.1 reescribe el `model` de la respuesta al alias pedido. Pasa en streaming y, según el
comentario de `_get_deployment_model_name`, también sin él. Por tanto, `LlmResult.served_model` y
`EmbeddingResult.served_model` (2.2.0) probablemente dan el alias y no el modelo de detrás, que va en la cabecera
`x-litellm-model-name`.

Propuesta (D-3): añadir `deployment_model: str | None = None` (aditivo) en `LlmStreamEnd`, `LlmResult` y
`EmbeddingResult`, leído de esa cabecera. `served_model` no cambia de significado.

## G47 · Exclusiones en la caché (3.2.0)

`EntryFilter` (en `scanner/`) es interno, y `cache/` no puede importar `scanner/` porque están al mismo nivel (lo
comprueba `test_library_architecture.py`). Por eso se crea un tipo nuevo y público en `cache/exclusions.py`:

```python
@dataclass(frozen=True)
class CacheExclusions:
    roots: tuple[str, ...] = ()     # carpetas escaneadas (para los patrones), resueltas
    paths: tuple[str, ...] = ()     # rutas excluidas (carpeta o fichero), normalizadas
    patterns: tuple[str, ...] = ()  # fnmatch sobre cada tramo bajo su raíz, en minúsculas

    @classmethod
    def build(cls, *, roots: Iterable[str | Path] = (), exclude_paths: Iterable[str | Path] = (),
              ignore_patterns: Iterable[str] = ()) -> "CacheExclusions": ...
    @property
    def empty(self) -> bool: ...
    def covers(self, file_path: str) -> bool: ...
```

- **Criterio**: el mismo que `EntryFilter.covers_cached`, con la misma normalización que `ScanOptions.exclude_paths` e
  `ignore_patterns`:
  - comparación con `normcase`;
  - prefijo de ruta;
  - `fnmatch` sobre el nombre en minúsculas de cada tramo por debajo de la raíz.

  Un test parametrizado compara los dos con la misma batería de casos y falla si divergen. `EntryFilter` no se toca
  (sin refactor); que delegue en `CacheExclusions` queda como deuda.
- **Uso en la web**: `covers` sustituye al `PathFilter` de la web (su copia de `covers_cached`) cuando filtra lo que
  ya tiene en memoria.
- **`CacheManager`**:
  - `count_entries`, `load_cache_page`, `list_mime_types` y `list_subfolders` aceptan
    `exclude: CacheExclusions | None = None`, solo por nombre.
  - El filtro lo hace SQLite con una función `py_excluded(file_path, spec)`. `spec` es el JSON de las exclusiones y va
    como parámetro, sin texto del llamador en el SQL; se analiza una sola vez (`lru_cache`). Va como parámetro y no
    como una función registrada en cada consulta para que dos consultas a la vez en la misma conexión no se pisen.

    > **Nota (2026-12-07, IMPLEMENT de 3.2.0)**: en vez del JSON, el parámetro es una **ficha** corta de las exclusiones,
    > registradas en el `CacheManager` mientras dura la consulta (con un contador, por si dos consultas usan las mismas).
    > SQLite convierte el parámetro de texto en cada fila, y el `lru_cache` tendría que calcular su hash también en cada
    > fila: con muchas rutas excluidas, el coste sería de filas × tamaño de las exclusiones. Se mantiene lo que pedía el
    > PLAN: sin texto del llamador en el SQL, y dos consultas a la vez no se pisan. Ver AUDIT_CODE_3_2_0.md.
  - `delete_entries(paths: Iterable[str]) -> list[str]` borra por ruta exacta y devuelve, ordenadas, las que existían.
  - `delete_excluded(exclude: CacheExclusions) -> list[str]` borra las entradas cubiertas y las devuelve ordenadas. El
    SELECT y el DELETE van en una sola transacción, sin `RETURNING` (que exige SQLite 3.35).
  - Las dos lanzan `CacheError` en solo lectura, y con exclusiones vacías no borran nada.
- **Salidas en disco** (`.md`, `.json`, `img/<stem>/`): **no** se borran aquí (D-4), porque `CacheManager` no conoce
  `output_dir`. Las rutas devueltas sirven para borrarlas con `resolve_output_paths` y `resolve_images_dir`, que ya
  son públicas. La guía lo documenta.

## G58 · Marcadores de página numerados (3.3.0)

Revisado el 2026-12-07, tras la consulta (D-5, aprobada): **no** se usa `page_break_placeholder` de Docling, que pierde
el número de página (D5) y coloca mal los saltos en los documentos con grupos (D7). Los marcadores los genera un
serializador propio y, con `extract_images`, las figuras las guarda doc_organize.

- **Opción nueva**: `ScanOptions.page_markers: bool = False`. `convert_document(..., page_markers=False)` y
  `OCRScheduler.process_with_ocr(...)` la reciben por `_conversion_kwargs`, solo si es `True`. Es el patrón actual, que
  no rompe a quien sustituye esos métodos.
- **Formato** (contrato, documentado en `formato_conversion.md`): una línea `<!-- page: N -->` como párrafo propio, con
  una línea en blanco antes y después, delante del primer bloque de la página N.
- **Regla**: el serializador es una subclase de `MarkdownDocSerializer` que solo redefine `serialize_doc` (D9).
  - Cada parte de primer nivel (un elemento del cuerpo, una lista, una diapositiva…) tiene como primera página la menor
    `page_no` de los `prov` de sus elementos (`get_unique_doc_items()`).
  - Va un marcador delante de la primera parte con página y delante de cada parte cuya primera página sea mayor que la
    del último marcador.
  - Las partes sin página no cambian nada.
- **Qué garantiza**:
  - lo que sigue a `<!-- page: N -->` empieza en la página N, y los números siempre crecen;
  - una página vacía no tiene marcador, pero las siguientes llevan su número correcto;
  - un bloque que cruza de página (lista, tabla, párrafo largo) no se parte: la página siguiente se marca en el
    siguiente bloque que empieza en ella, y si no lo hay, queda sin marcar.

  Para citar, la fuente fiable siguen siendo los `page_numbers` de cada fragmento.
- **Formatos**: PDF, imágenes y PowerPoint (una página por diapositiva). Word, HTML y Markdown no llevan marcadores,
  porque Docling no conoce sus páginas (D8).
- **Sin `extract_images`**: se serializa el documento con `MarkdownParams()`. Sin los marcadores, el resultado es
  idéntico al de `export_to_markdown()` (D9).
- **Con `extract_images`** (las figuras las guarda doc_organize; D10):
  1. Copia profunda del documento.
  2. Cada `PictureItem` o `TrackItem` con imagen (`get_image(doc=…)`) se guarda como PNG en
     `img/<stem>/image_{n:06}_{sha256(img.tobytes())}.png`, y su `image.uri` pasa a ser esa ruta relativa. El contador
     avanza en cada figura, tenga imagen o no. A una figura sin `ImageRef` se le crea uno con el `dpi` calculado a partir
     de su `bbox`, como hace Docling.
  3. Se serializa la copia con `image_mode=REFERENCED`.

  Se mantiene lo que ya hace la conversión:
  - el borrado previo de `img/<stem>/`;
  - las descripciones rotuladas (`mark_descriptions_for_markdown`, que también envuelve la copia);
  - `posix_image_links`;
  - `_finalize_images_dir`.

  Resultado verificado: los nombres y los bytes de las imágenes coinciden con los de `save_as_markdown`, y el Markdown,
  sin los marcadores, sale idéntico.
- **Dónde va**: `converter/conversion_format.py`, junto a `ChunkSerializerProvider` (otro serializador propio sobre
  docling-core). Es interno: no entra en `__all__`.
- **Bloque `conversion`**: nueva clave `conversion.options.page_markers: bool` (aditiva). `format_version` sigue en 2,
  porque no sube por una clave opcional.
- **Con la opción desactivada**, todo es como hoy: las mismas llamadas a `export_to_markdown` y `save_as_markdown`, y el
  Markdown idéntico.

> **Nota de IMPLEMENT (3.3.0).** Tres precisiones sobre lo de arriba:
> - **Formatos**: además de PDF, imágenes y PowerPoint, Excel lleva un marcador por hoja (D12, que corrige D8).
> - **`conversion.options.page_markers`** registra la opción **pedida**, como `extract_images`, y no si el Markdown
>   lleva algún marcador: con la efectiva, un Word convertido con la opción diría `false` y la web lo reconvertiría
>   una y otra vez buscando unos marcadores que nunca tendrá.
> - **`images_scale`**: `_conversion_kwargs` solo la pasa con `extract_images` y si no es 1.0 (el PLAN decía solo «si no
>   es 1.0»). Sin `extract_images` no tiene efecto, así que así se rompe a menos gente de la que sustituye
>   `convert_document`. `process_with_ocr` la reenvía solo si no es 1.0, como `timeout_s`.

### Consulta del 2026-12-07: citas por página y `HybridChunker`

- **Citas con página exacta**: ya están resueltas. Cada fragmento del `.json` (formato 2) lleva `page_numbers` con
  **todas** las páginas de todos sus elementos, sacadas del mismo `prov`. Es más que
  `chunk.meta.doc_items[0].prov[0].page_no`, que solo da la primera página del primer elemento.
- **`HybridChunker`**: descartado. Por defecto necesita el tokenizador de Hugging Face `all-MiniLM-L6-v2`, y para las
  páginas no aporta nada. Además, cambiaría dónde se corta cada fragmento: cambiarían los `id`, habría que pasar a un
  formato 3 y la web tendría que reindexar.
- **Etiquetas visibles `[Pág. X]`**: descartadas. Un comentario HTML no se ve en el visor, no ensucia la búsqueda y la
  web lo puede leer.

## G60 · `images_scale` (3.3.0)

- **Opción nueva**: `ScanOptions.images_scale: float = 1.0`, con 0 < x ≤ 4. El tope lo pone doc_organize por memoria;
  Docling no lo impone. `convert_document(..., images_scale=1.0)` y `process_with_ocr` la reciben por
  `_conversion_kwargs`, solo si no es 1.0.
- **Solo con `extract_images=True`**: se aplica a `PdfPipelineOptions.images_scale` únicamente en ese caso. Por D2,
  cualquier otro valor encarece el preprocesado de cada página aunque no se guarde ninguna imagen; sin
  `extract_images`, el pipeline es el de hoy.
- **Clave interna de modo** (`_docling_by_mode`, `_pipeline_options`): pasa de 4 a 5 componentes.
- **Bloque `conversion`**: nueva clave `conversion.options.images_scale` (aditiva) con la escala efectiva. Vale `null`
  si no se extrajeron imágenes o si el formato no es PDF ni imagen.
- **Medición** con `scripts/measure_conversion_options.py`. No es un test y usa los modelos que hay en la caché local
  de Hugging Face.
  - Corpus: PDFs sintéticos hechos con matplotlib (dependencia `dev`), con texto, figuras rasterizadas y vectoriales, y
    tablas.
  - Comparación: escala 1.0 frente a 2.0, con `extract_images=True` y tres repeticiones.
  - Mide los segundos por página, el tamaño de `img/<stem>/` y la memoria máxima.

  Los resultados van a `docs/api/converter.md` y al CHANGELOG. El valor por defecto sigue en 1.0; la recomendación
  para la web sale de la medición.

## G61 · `DoclingDocument` sin pérdida: medir y decidir (3.3.0)

- **Medición**: el mismo script mide, sobre los PDF sintéticos y sobre HTML y Markdown sintéticos (pipeline simple,
  sin modelos):
  - el tamaño de `save_as_json` con `PLACEHOLDER` (y con `EMBEDDED` cuando hay imágenes), en plano y con gzip;
  - el tiempo de escritura;
  - el tiempo de `load_from_json` y volver a trocear, frente al de reconvertir.
- **Puerta** (D-6): se hace si la mediana con gzip es ≤ 2 veces lo que ya ocupa el documento (`.md` + `.json`) y si
  escribir y leer cuesta ≤ 10 % de la conversión. Si no se cumple, la decisión y los números se registran (en la
  sección «Decisiones» del CHANGELOG y en la fila de G61 para la web) y no se hace.
- **Aunque pase la puerta**, la implementación va en un PLAN propio, porque toca el contrato de salidas:
  - `resolve_output_paths`;
  - el borrado de salidas huérfanas (`_delete_orphaned_outputs`);
  - el ZIP;
  - la reorganización;
  - una colisión de nombres: `<stem>.docling.json` coincidiría con el `.json` de un original llamado
    `<stem>.docling.<ext>`, así que tendría que ir en una subcarpeta propia, como `img/`.

> **Resultado (IMPLEMENT de 3.3.0).** La puerta **no pasa**: tamaño 0,27 × (pasa), tiempo 12,2 % (no pasa; en PDF
> 0,3 %, en HTML y Markdown 24,6 %, porque convertirlos cuesta unos 50 ms). Con 2 documentos de cada tipo, la mediana
> depende de la mezcla: no es concluyente. Números y decisión en «Decisiones» del CHANGELOG y en
> `AUDIT_CODE_3_3_0.md`. Si se retoma, la puerta tendría sentido solo para PDF e imágenes.

## Tipos y firmas públicos nuevos

| Nombre | Módulo | Versión | En `__all__` |
|---|---|---|---|
| `AiResponseError` (ya existía; pasa a ser público) | `core.exceptions` | 3.1.0 | Sí, y en `WEB_NAMES` |
| `AiStructuredOutputUnsupportedError` | `core.exceptions` | 3.1.0 | Sí, y en `WEB_NAMES` |
| `LlmClient.stream_text` | `ai.llm_client` | 3.1.0 | (método) |
| `LlmTextDelta`, `LlmStreamEnd`, `LlmStreamEvent`, `LlmUsage` | `ai.llm_client` | 3.1.0 | Sí |
| `LlmResult.schema_in_prompt` | `ai.llm_client` | 3.1.0 | (campo) |
| `deployment_model` en `LlmResult`, `EmbeddingResult` y `LlmStreamEnd` | `ai.llm_client` | 3.1.0 | (campo; D-3) |
| `CacheExclusions` | `cache.exclusions` | 3.2.0 | Sí |
| `exclude=` en `count_entries`, `load_cache_page`, `list_mime_types` y `list_subfolders`; `delete_entries`; `delete_excluded` | `cache.cache_manager` | 3.2.0 | (métodos) |
| `ScanOptions.page_markers` y `ScanOptions.images_scale`, y los mismos argumentos en `convert_document` y `process_with_ocr` | `core.models`, `converter` | 3.3.0 | (campos) |

`LlmUsage` ya está en `ai.llm_client.__all__`, pero no en `doc_organize.__all__`. Hace falta ahí para tipar
`LlmStreamEnd.usage`.

## Tests

Todos sin red, sin GPU y sin modelos.

- **G71** (con `httpx.MockTransport`):
  - respuesta no JSON → una segunda petición con `json_object` y el mensaje del sistema → éxito, con
    `schema_in_prompt`;
  - la siguiente llamada con el mismo modelo hace una sola petición;
  - dos respuestas no JSON → `AiStructuredOutputUnsupportedError`, que también es `AiResponseError`, sin el contenido
    en `str(exc)`;
  - `finish_reason="length"` → `AiResponseError`, sin reintento ni marca;
  - un bloque ```` ```json ```` se acepta;
  - `count_tokens` refleja el paso 3;
  - los tests del 400 siguen igual.
- **G66** (con `MockTransport` y un cuerpo asíncrono):
  - camino feliz: deltas y un evento final con `usage`, `finish_reason`, `served_model`, `deployment_model` y `text`;
  - el cuerpo enviado lleva `stream`, `include_usage` y los mensajes redactados; la clave va en la cabecera y no en la
    URL; `on_redacted` se llama antes de enviar;
  - pings, líneas vacías y `data` en varias líneas;
  - error a mitad de stream (401 y 500) sin el texto del proveedor: se mete una cadena con forma de clave en el error
    y se comprueba que no sale;
  - antes del stream: 401; 429 con `Retry-After` seguido de 200; 500;
  - 400 con `stream_options` → repetición sin ellas, que queda recordada;
  - `data` que no es JSON;
  - corte sin `[DONE]`;
  - timeout entre fragmentos;
  - **cancelación**: si la tarea se cancela a mitad, el cuerpo simulado pasa por su `finally` (conexión cerrada) y
    `CancelledError` se propaga; un `break` dentro de `aclosing` también cierra;
  - un transporte envoltorio cuenta una petición por stream;
  - `caplog` no contiene texto de los mensajes ni la clave.
- **G47**:
  - equivalencia `CacheExclusions.covers` ↔ `EntryFilter.covers_cached` (parametrizado);
  - filtros en los cuatro métodos, también con `read_only=True`;
  - `delete_entries` y `delete_excluded` devuelven lo borrado, lanzan `CacheError` en solo lectura y, con exclusiones
    vacías, no borran nada;
  - rendimiento con 100 000 entradas y `exclude` en `count_entries` y `list_subfolders` (marca `slow`), con el umbral
    del test actual de `list_subfolders`.
- **G58** (documentos sintéticos de docling-core, sin modelos):
  - **posición y número**: con elementos en las páginas 1, 2, 3, 5 y 6 (la 4 vacía) y una lista que cruza de la 2 a la
    3, los marcadores son 1, 2, 3, 5 y 6, cada uno en su sitio;
  - **grupos**: con un grupo `chapter` por diapositiva, como en PowerPoint, hay un marcador delante de cada diapositiva
    (el caso de D7);
  - **equivalencia sin figuras**: sobre un documento rico (encabezados, listas, tabla, figura con pie, código, fórmula),
    al quitar los marcadores sale lo mismo que `export_to_markdown()`. Vigila que los valores por defecto de
    `MarkdownParams` no cambien en una versión de docling-core;
  - **equivalencia con figuras**: con figuras con y sin imagen, al quitar los marcadores sale lo mismo que
    `save_as_markdown(..., REFERENCED)`, y los ficheros de `img/<stem>/` coinciden en nombre y en bytes (D10);
  - **sin página**: un documento sin `prov` (como Word, HTML o Markdown) no lleva marcadores;
  - **suplantación**: un texto con `<!-- page: 9 -->` sale escapado (D11);
  - **combinación**: descripciones de imágenes, marcadores y `extract_images` a la vez;
  - **opción desactivada**: se llama a `export_to_markdown` o a `save_as_markdown` como hoy;
  - el bloque `conversion` registra la opción, `ScanOptions` valida y `_conversion_kwargs` solo pasa el argumento si es
    `True`.
- **G60**:
  - `images_scale` llega a `PdfPipelineOptions` solo con `extract_images` (inspeccionando las opciones, sin cargar
    modelos);
  - los modos quedan separados;
  - el bloque `conversion` registra la escala;
  - validación.
- **API pública**: `WEB_NAMES`, `test_type_checking_imports_match_the_public_api` y `publica.md`.

## Documentación

- **3.1.0**: `docs/api/llm_client.md`, con el streaming, la escalera de G71, H1, la verificación L1–L7 y un ejemplo con
  `aclosing`.
- **3.2.0**: `docs/api/cache.md` y `docs/functional/cache.md`, con las exclusiones, el borrado y la receta para borrar
  las salidas.
- **3.3.0**:
  - `docs/api/converter.md`: las opciones nuevas y la medición;
  - `docs/api/formato_conversion.md`: las claves nuevas de `options` y el contrato del marcador de página (formato,
    qué garantiza, formatos con página y cómo leerlo: solo líneas completas fuera de los bloques de código);
  - `docs/api/scan.md`: `ScanOptions`.
- **En cada versión**:
  - `docs/api/publica.md`, `CHANGELOG.md` (cada Gxx con su firma exacta) y `COMPATIBILITY.md`;
  - `zensical build --strict` en verde.

No hay páginas nuevas, así que `zensical.toml` no cambia.

---

## AUDIT_PLAN

### Riesgos funcionales

| Riesgo | Mitigación |
|---|---|
| G71 marca como incompatible un modelo que solo se quedó corto de `max_tokens` | `finish_reason == "length"` no cuenta como «no JSON» |
| G71 hace una llamada más (con su coste) con los modelos que ignoran el esquema | Una sola vez por modelo y sesión; después va directo al paso 3 |
| G71: el modelo ignora el esquema pero responde con JSON de otra forma | Lo atrapa `parse`, como hoy (`AiResponseError`); no se confunde con «no admite salida estructurada» |
| G66: un proveedor rechaza `stream_options` | Repetición sin ellas tras un 400 (con `usage` vacío), que solo se recuerda si funciona |
| G66: `served_model` es el alias (L6) y la web lo toma por el modelo real | H1: `deployment_model` desde la cabecera, y docs claras |
| G47: `CacheExclusions` y `EntryFilter` divergen | Test de equivalencia y la misma normalización |
| G47: `delete_*` deja salidas huérfanas en disco | Devuelve las rutas, y se documenta la receta con funciones públicas (D-4) |
| G58: la web supone que todo lo que sigue a un marcador es de esa página, cuando un bloque que cruza de página trae parte de la anterior | Contrato documentado («lo que sigue empieza en la página N»); para citar, los `page_numbers` de los fragmentos |
| G58: alguien espera marcadores en Word, HTML o Markdown | Documentado: Docling no conoce sus páginas (D8); sin `prov`, no hay marcador |
| G58/G60: cambiar la opción no reconvierte lo que ya está en la caché | Como `extract_images` hoy: se aplica a lo que se convierte desde entonces; para lo anterior, `force`. Documentado |

### Riesgos técnicos (incluye LSP/ISP)

| Riesgo | Mitigación |
|---|---|
| Fugas de conexión en streaming (cancelación o `break`) | Contexto `async with` dentro del generador; test de cancelación; `aclosing` documentado |
| `MockTransport` no aplica los timeouts de httpx | Timeout entre fragmentos en asyncio (testeable); el `read` de httpx nunca es menor que ese valor |
| SQLite: una función Python más por fila (`py_excluded`) con 100 000 entradas | Test de rendimiento (`slow`); el JSON se analiza una vez (`lru_cache`); sin exclusiones no se añade la condición |
| Concurrencia en la conexión de la caché | Exclusiones como parámetro, no como una función registrada en cada consulta |
| Clave de modo del conversor con un `float` | Se usa el valor validado; con 1.0 o con `extract_images=False`, la clave es la de hoy |
| **LSP**: `AiStructuredOutputUnsupportedError` es un `AiResponseError` | Quien hoy captura `AiResponseError` sigue funcionando sin cambios |
| **LSP y contratos async**: `stream_text` es un generador asíncrono | No hay variante síncrona y ningún método existente cambia de contrato |
| **ISP**: `LlmClient` pasa a 8 métodos públicos y `CacheManager` gana 2 | Métodos pequeños y separados (`delete_entries` frente a `delete_excluded`), sin parámetros de modo |
| `AiHttpClientBase`, que es privado, gana `_stream` | Reutiliza la espera compartida y el mapeo de errores, sin tocar `_request` |
| docling-core cambia los valores por defecto de `MarkdownParams` (y el serializador propio deja de dar lo mismo que `export_to_markdown`) | Test de equivalencia sobre un documento rico, con docling-core real y sin modelos: falla en cuanto diverjan |
| Guardar las figuras con nuestro código duplica unas 20 líneas de un método privado de docling-core (D10) | Solo con `page_markers` y `extract_images`. Un test lo compara con `save_as_markdown` (nombres y bytes). Si Docling cambia su nombrado, nuestros nombres siguen siendo válidos: el Markdown solo los referencia, e `img/<stem>/` se vacía antes de escribir |
| Copia profunda del documento con sus imágenes (memoria) | Es lo mismo que ya hace `save_as_markdown` por dentro, y solo con las dos opciones activadas |
| Docling cambia `images_scale` en una versión futura | Firma verificada en los mínimos fijados; los tests de G60 inspeccionan `PdfPipelineOptions` y fallarían |

### Riesgos de seguridad

| Riesgo | Mitigación |
|---|---|
| Clave en los logs o en las excepciones del stream | Cabecera `Authorization`, como hoy; errores solo con código y tipo; logs sin URL ni cuerpos; test con una cadena con forma de clave |
| Texto del documento en los logs | Nunca se registra el contenido de los mensajes, de los fragmentos ni de las respuestas que no son JSON (tampoco en `AiStructuredOutputUnsupportedError`) |
| Esquema en el mensaje del sistema | El esquema sale de la librería y de la taxonomía (slugs), sin credenciales; el contenido del usuario sigue redactado |
| SQL con datos del llamador (`exclude`) | Solo parámetros `?`; el JSON se analiza en Python; los nombres de las funciones son fijos |
| Un documento cuela un marcador de página falso en su texto | Docling escapa `<!--` en el texto (D11; con test). En los bloques de código no se escapa: el contrato dice que solo cuentan las líneas completas fuera de bloques de código |
| Rutas de las figuras guardadas por doc_organize | Nombres generados por la librería (contador y hash), dentro de `img/<stem>/` y con ruta relativa: nada del documento llega a la ruta |
| Borrado masivo de la caché con exclusiones mal formadas | `delete_excluded` no borra nada con exclusiones vacías y devuelve lo borrado, para poder auditarlo |

### Simplificaciones posibles

| Simplificación | Decisión |
|---|---|
| G66 sin `chunk_timeout_s` propio, solo con el `read` de httpx | Descartada: no sería testeable con `MockTransport` ni con transportes envueltos |
| G66 con un objeto `LlmTextStream` (gestor de contexto) en lugar de un generador | Descartada: añade API, y `aclosing` es estándar |
| G47 con un predicado `Callable[[str], bool]` en lugar de `CacheExclusions` | Descartada: la web tendría que mantener su copia del criterio, que es lo que G47 quiere quitar, y cada consulta registraría una función en la conexión |
| G47 solo en `count_entries` y `load_cache_page`, como se pidió literalmente | Posible, pero los desplegables de tipos y de carpetas contarían lo excluido. Propuesta: los cuatro métodos |
| G58 con el `page_break_placeholder` literal de Docling (el plan inicial) | Descartada: pierde el número (D5) y coloca mal los saltos en documentos con grupos (D7) |
| G58 numerando a partir de los saltos internos de Docling | Descartada: hereda el desplazamiento en grupos (D7) |
| G58 marcando también dentro de los bloques que cruzan de página | Descartada: habría que partir listas y tablas, y cambiaría el Markdown |
| G58 sin marcadores cuando hay `extract_images` | Descartada: la web ofrece `extract_images` como opción del escaneo |
| Errores del stream con el mensaje del proveedor redactado | Descartada: solo código y tipo, como `complete_json`, que nunca expone el cuerpo |

### Decisiones a confirmar

| # | Decisión | Recomendación |
|---|---|---|
| D-1 | Tres versiones: 3.1.0 (G66 y G71), 3.2.0 (G47) y 3.3.0 (G58, G60 y la medición de G61) | Sí |
| D-2 | Aceptar como JSON una respuesta dentro de un único bloque de código Markdown | Sí; se sigue validando con el esquema |
| D-3 | H1: `deployment_model`, leído de `x-litellm-model-name`, en `LlmStreamEnd`, `LlmResult` y `EmbeddingResult` | Sí, aditivo en 3.1.0 |
| D-4 | G47 no borra las salidas en disco: devuelve las rutas y documenta la receta | Sí; una función pública para borrar salidas sería otro hueco |
| D-5 | G58 con marcadores numerados (`<!-- page: N -->`) generados por un serializador propio; con `extract_images`, las figuras las guarda doc_organize | **Aprobada** (2026-12-07) |
| D-6 | Puerta de G61: con gzip, ≤ 2 × (`.md` + `.json`) y ≤ 10 % del tiempo de conversión | Sí; si pasa, PLAN aparte |

### Veredicto: **GO_CONDICIONAL**

Condiciones:

1. Aprobar D-1…D-4 y D-6 (o sus alternativas) antes de IMPLEMENT. D-5 ya está aprobada.
2. IMPLEMENT empieza por 3.1.0, y cada versión cierra con su AUDIT_CODE y su PR antes de empezar la siguiente.
3. Lo PENDIENTE DE VERIFICAR (`stream_options` por proveedor, la posición del uso y `x-litellm-model-name`) se comprueba
   contra el proxy local antes de la release 3.1.0, si está en marcha, con una petición mínima y sin documentos. Si no
   lo está, queda como pendiente en el CHANGELOG.
4. Los cambios locales de `deploy/litellm` y de `docs/guides/litellm_proxy_setup.md` no entran en ningún commit.

> **Nota (2026-12-07, tras abrir el PR #157)**: el usuario pidió incluir esos cambios locales en el PR de 3.1.0. Van en un segundo commit, con la guía corregida para el comportamiento de G71 (dos párrafos citaban «no es el JSON esperado», que ya no es el error).
