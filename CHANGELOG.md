# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es/1.0.0/).
Este proyecto sigue [SemVer](https://semver.org/lang/es/) desde v0.2.0 (sin
releases publicados antes de esa versión).

## [Unreleased]

## [4.3.0] - 2026-12-24

API ampliada y compatible: mismas dependencias y mismos formatos en disco. Sin activar las opciones nuevas, solo cambia la copia
incremental.

### Added

- **`ScanOptions.repair_outputs`** (`--repair-outputs` en el CLI): un escaneo vuelve a convertir los documentos sin cambios cuyo `.md`
  o `.json` falta o está dañado, sin reconvertir el proyecto entero con `force`. Los cuenta `ScanSummary.broken_outputs`. Apagado por
  defecto. No rehace nada si la carpeta de conversiones está vacía, ni pisa sin OCR la mitad que quede de un PDF.
- **Filtro `partial` en `CacheManager.list_mime_types` y `list_subfolders`**, como en `count_entries` y `load_cache_page`: los recuentos
  por tipo y por subcarpeta pueden contar solo las conversiones a medias.
- **`ContextBuilder.save`**: guarda un contexto de `build(persist=False)` y lo añade al histórico. Permite copiar los documentos antes de
  guardar, para que cancelar la copia deje el contexto anterior como estaba. `build` no cambia.

### Fixed

- **La copia incremental copiaba todo en una carpeta de Windows montada en Docker Desktop**, porque ese destino guarda la fecha sin
  las fracciones de segundo. Ahora vale también la fecha del original truncada al segundo o a 100 ns. Con 100 documentos sintéticos
  sin cambios, de 16,6 a 2,1 s (una medida). Sin medir en carpetas de red (SMB, NFS).

## [4.2.0] - 2026-12-24

API ampliada y compatible: mismas dependencias, mismos formatos en disco y las mismas asignaciones con los mismos vectores.

### Added

- `suggest_semantic_threshold` (y `SemanticThresholdSuggestion`): a partir de una referencia y de una clasificación de prueba, el umbral
  semántico con mejor F1 para el modelo de embeddings que se usa. Con pocos ejemplos no sugiere nada y dice cuántos hay. El umbral
  por defecto sigue siendo 0,75. Solo se ha probado con vectores sintéticos: comprueba la sugerencia con otros documentos.

### Changed

- **Clasificación semántica más rápida**: las similitudes se calculan con numpy, por bloques, con las mismas asignaciones, ejemplos y
  preselección. En una medida con 2000 documentos y 2000 valores de 768 dimensiones, de unos 353 s a 0,8 s, sin contar la lectura de
  los documentos.
- Ese cálculo va en un hilo y ya no detiene el resto de la aplicación. `cancel_token` se mira también durante toda la fase semántica.

### Fixed

- **Un error o una cancelación a mitad de los embeddings ya no pierde los que se habían recibido**: el índice se guarda cada minuto y al
  salir. También en la búsqueda de contenido parecido.
- Un guardado del índice cortado entre sus dos ficheros ya no obliga a pedirlo entero otra vez.
- La redacción de credenciales cubre los mensajes cuyo contenido es una lista de partes. Antes solo se redactaba el contenido de texto;
  la librería no envía listas, pero quien usa `LlmClient` directamente puede hacerlo.

## [4.1.0] - 2026-12-23

API ampliada y compatible. **Al actualizar** cambian dos cosas al construir el contexto: lo excluido sigue excluido aunque su
original cambie, y un fichero de decisiones dañado detiene la construcción en lugar de ignorarse.

### Added

- `Reorganizer.reorganize(incremental=True)`: copia solo los documentos que cambiaron, comparando tamaño y fecha de cada copia con su
  original, y borra al final lo que sobra. El resultado es el de la copia completa. En una medida con 2000 documentos en disco local, de
  46 s a entre 2 y 4 s sin cambios. No se ha medido en carpetas de red.
- `Reorganizer.reorganize(cancel_token=)`: se puede cancelar entre documentos; con `incremental=True`, ninguno queda a medias.
- `ContextBuilder.build(keyword_match="word")`: las reglas de carpeta y subcarpeta solo cuentan palabras completas («acta» ya no
  encaja en «redactar»). También en `check_taxonomy_rules` y `TaxonomyDesignAgent`. Por defecto sigue `"substring"`, con el mismo
  resultado: en la referencia medida, la palabra completa no mejora de forma clara.
- `ClassificationDecisionStore.add_many`: guarda varias decisiones con una sola lectura y escritura. La usa `exclude_from_context`.
- `DecisionsUnreadableError` (es un `ContextError` y un `ValueError`).

### Changed

- **Una exclusión no caduca**: si cambia el original de un documento excluido, sigue fuera del contexto y su decisión aparece en
  `Context.stale_decisions` y en la cola de revisión. Antes, el documento volvía al contexto y al sitio. Vale también para las
  exclusiones de `exclude_from_context`.
- **Un `decisions.json` dañado, o que es un enlace simbólico, detiene la construcción** antes de tocar el contexto. Antes se
  construía sin decisiones y volvía lo excluido. Para construir sin ellas, `decisions=False`. El almacén tampoco escribe encima.

### Fixed

- Un `.json` de conversión válido pero con otra forma (una lista, `chunks` que no es una lista, un texto nulo) ya no detiene la
  construcción del contexto: ese documento queda sin clasificar por artefactos incompletos, y un texto nulo cuenta como vacío.

## [4.0.0] - 2026-12-23

**Incompatible (MAJOR)** solo en la búsqueda de duplicados: las firmas no cambian, el resultado sí. Mismas dependencias y mismos
formatos en disco que 3.7.0. Guía: [De 3.x a 4.0](docs/guides/migracion_4_0.md).

### Changed

- **La orden `deduplicate` solo informa** si no se indica otra cosa: lista qué se conservaría y qué se apartaría. Para mover,
  `--mode move --yes`; para copiar, `--mode copy --yes`. Sin `--yes` pide confirmación y, si no hay terminal, termina con error.
  `ScanCommand.deduplicate_streaming` y `DeduplicationManager` siguen moviendo por defecto.
- **Un conflicto de versión exige la misma carpeta** y que el nombre solo difiera en una marca de versión. Antes,
  `2023/enero.pdf` y `2024/enero.pdf` se tomaban por versiones del mismo documento.
- **De dos versiones se conserva la nueva**, no la más antigua: el número más alto o, si alguna no lleva número, la fecha.
  En los duplicados exactos se sigue conservando el más antiguo.
- **Nombre parecido con memoria acotada**: se compara por bloques, con los mismos grupos. Con 4000 nombres, de 110 a 19 MiB.
- **Contenido parecido más rápido** al preparar los vectores y elegir vecinos, con el mismo resultado. Con 20 000 documentos, el
  reparto de vectores pasa de 1,4 a 0,01 s.

### Added

- Se reconocen más marcas de versión en los duplicados: `v1.2`, `rev 3`, `ed. 2`, `borrador`, `- copia` y `(1)`.
- `utils.version_names`: el reconocedor común de la deduplicación y el contexto. `detect_document_versions` da los mismos grupos.
- `DeduplicationSummary.mode`, para que el resumen diga si se movió, se copió o solo se informó.

### Removed

- `core.constants.VERSION_SUFFIX_PATTERN`; usa `utils.version_names.read_version_name`.

## [3.7.0] - 2026-12-23

API ampliada y compatible. **Al actualizar**, el primer escaneo marca como borrados los documentos de la caché cuyo original
ya no está: `check_context_freshness` deja de darlos por vigentes. No se borra ninguna conversión.

### Added

- **Documentos borrados**: un escaneo marca con `DocumentStatus.DELETED` los documentos de la caché cuyo original ya no está y los
  cuenta en `ScanSummary.deleted` (también en el evento `SCANNED`). La conversión se conserva, y si el original vuelve igual no
  se reconvierte. No se marca lo excluido, lo que no se pudo leer ni lo de una carpeta que aparece vacía.
- `ScanOptions.allow_empty_roots`: acepta que una carpeta escaneada aparezca vacía. Sin ella, un escaneo normal avisa y no marca
  nada, y uno con `force` se detiene, como desde 3.5.3 (antes había que borrar la caché para seguir).
- `CacheManager.replace_all(entries)`: sustituye la caché entera en una transacción.

### Changed

- **Hash más rápido**: cada fichero se lee entero en un hilo (`hashlib.file_digest`). En una medida, 256 MB pasan de 0,66 a
  0,20 s en disco local. `hash_file` conserva su firma; `chunk_size` ya no influye.
- **Recorrido más rápido**, sobre todo en Windows con carpetas de red: los metadatos llegan con el listado, sin tres llamadas más
  por fichero. Con 3000 ficheros por SMB contra el propio equipo, de 14,2 a 0,13 s; no se ha medido con un servidor remoto.
- Con `reuse_unchanged_hashes` en Windows, el tamaño y la fecha se comprueban en el propio fichero antes de reutilizar su hash.

### Fixed

- **`force` podía dejar la caché vacía** si se cortaba entre vaciarla y volver a guardar lo que se conserva.
- **`force` se detiene también si la carpeta deja de responder durante el recorrido**, en lugar de dar por borrado lo que faltaba.

### Removed

- Dependencia `aiofiles`, que ya no se usa. Si tu código la usa, decláralo en tu proyecto.

## [3.6.0] - 2026-12-23

Mismas dependencias que 3.5.4. API ampliada y compatible: todo lo nuevo es opcional. **Tres cosas cambian al actualizar**,
aunque no actives nada:

- Si dos documentos comparten salida, el segundo pasa a constar en error. Ya se estaba perdiendo; ahora se dice.
- El primer escaneo convierte los `.tif`, `.webp`, `.gif`, `.dotx` y `.xltx` que antes se ignoraban, así que puede tardar más.
- Con `document_timeout_s`, un PDF que agota el tiempo se guarda con las páginas hechas en lugar de quedar en error.

### Added

- **`ScanOptions.extension_in_output`** (`include_extension` en `resolve_output_paths`, `convert_document` y
  `process_with_ocr`): la salida conserva la extensión (`acta.pdf.md`), y `acta.pdf` y `acta.docx` tienen cada uno la suya.
  En un proyecto ya convertido hay que activarla con `force`, que borra las salidas con el nombre anterior.
- **Conversiones a medias**: `ConversionResult.partial` y `partial_reason`, `CacheEntry.partial`, filtro `partial` en
  `CacheManager.count_entries` y `load_cache_page`, `ScanSummary.partial`, y `status` y `errors` en el bloque `conversion`
  del `.json` (`format_version` sigue en 2) y en `ConversionInfo`.
- **Límites de entrada**: `ScanOptions.max_pages` y `max_file_size_mb`. Un documento que los supera queda en error, sin sumar
  intentos: al subir el límite, el siguiente escaneo lo convierte.
- **OCR configurable**: `ScanOptions.ocr_engine`, `ocr_backend` y `ocr_batch_size`. Los valores por defecto no cambian.
- Formatos `tif`, `webp`, `gif`, `dotx` y `xltx`. Siguen fuera los que llevan macros, y `ppsx`, que Docling no consigue abrir.
- `ScanSummary.output_collisions`.

### Changed

- `document_timeout_s`: en PDF e imágenes el límite lo aplica Docling, que para y conserva las páginas hechas (`partial`). Si no
  dio tiempo a ninguna, sigue siendo un error. El plazo ya no incluye la carga de los modelos. El resto de formatos, igual que
  antes.
- El aviso de salidas compartidas del evento `SCANNED` cubre también los documentos de una misma carpeta.

### Fixed

- **Dos documentos con el mismo nombre y distinta extensión se sobrescribían** y los dos constaban como correctos. Ahora se
  convierte uno, el que ya tenía la salida o el primero, y el otro queda en error con el motivo. No suma intentos y se convierte
  en cuanto la salida queda libre. Los proyectos escaneados con versiones anteriores se corrigen en el siguiente escaneo.
- **`force` borraba una salida que otro documento seguía usando** cuando desaparecía uno de los que la compartían.
- **Una conversión incompleta de Docling constaba como correcta**, sin decir qué páginas faltaban.
- El `.md` y el `.json` se escriben de forma atómica: un corte a mitad ya no deja un fichero dañado.

## [3.5.4] - 2026-12-23

Misma API pública y mismo comportamiento que 3.5.3. Cambian las dependencias declaradas y el CI.

### Changed

- **Dependencias retiradas**: `pandas`, `pillow`, `python-magic` y `python-magic-bin` se declaraban sin que la librería
  las importara. `pandas` y `pillow` siguen llegando con Docling; `python-magic(-bin)` deja de instalarse. Si tu código
  las usa, decláralas en tu proyecto.
- `check_environment` exige Python 3.14, igual que el paquete (daba por bueno 3.12 y lo recomendaba).
- El clasificador de madurez pasa de «Alpha» a «Production/Stable».

### Internal

- El CI comprueba el formato (`ruff format --check`) e instala el extra `site`: antes se saltaba las pruebas que
  construyen el sitio, incluidas las de seguridad de la 3.5.3.
- Acciones de terceros fijadas por SHA. Retirado `doc_agents.yml` con su script: se ejecutaba cada semana con permiso de
  escritura sobre un módulo que ya no existe.
- `black` sale del extra `dev` (el formato lo da ruff) y entra `pillow`, que usan las pruebas.
- Documentación corregida: carpetas con nombres repetidos en el contexto, salidas compartidas por documentos con el mismo
  nombre, versión mínima de Python y dependencias.

## [3.5.3] - 2026-12-23

Mismas dependencias que 3.5.2 y misma API pública. **Si has entregado sitios sin conexión hechos con documentos de
terceros, vuelve a generarlos**: los ya construidos no se corrigen solos.

### Security

- **El sitio sin conexión no interpreta HTML de los documentos**: `neutralize_untrusted_markdown` tomaba por código
  algunos textos que Python-Markdown no considera código, y un `<script>` de un documento podía llegar activo a la
  página. Con `generate(offline=True)`, `zensical build` usa ahora una extensión propia que no deja pasar HTML del texto.
  Lo que genera el Markdown (tablas, código, enlaces) se ve igual.
- **`check_site_offline` y `write_site_zip` rechazan más contenido activo**: scripts en línea que no sean del tema,
  `<iframe>`, `<object>`, `<embed>`, `<base>`, `srcdoc` y redirecciones `<meta refresh>` (`active_content`).
- **Una página que no se puede redactar no se publica**: si falla la lectura o la escritura al quitar credenciales,
  `SiteGenerator.generate` lanza `SiteBuildError`. Antes lo registraba y publicaba la página sin redactar.

### Fixed

- **`force` ya no borra las conversiones de una carpeta que aparece vacía** (una unidad de red desmontada): si una
  carpeta no da ningún documento y la caché tenía documentos suyos, el escaneo lanza `InvalidPathError` antes de borrar
  nada. Si la has vaciado a propósito, borra la caché y vuelve a escanear.
- **`ProjectRegistry` y `ScannedFoldersStore`** leen, cambian y guardan bajo un bloqueo entre procesos (`<fichero>.lock`)
  y con temporal único: dos procesos a la vez podían perder un alta o fallar al escribir.

## [3.5.2] - 2026-12-22

Mismas dependencias que 3.5.1.

### Security

- **`Reorganizer` ya no copia ni borra fuera de la carpeta reorganizada**: `Domain.slug`,
  `DomainDocument.document_type` y `DomainDocument.material_type` se validan como tramo de carpeta simple
  (`doc_organize.core.output_folder.validate_path_segment`, mismo criterio que `output_folder_name` sin reservados).
  Con un `context.json` manipulado o un `Context` construido por un consumidor, `slug=".."` hacía que
  `Reorganizer.reorganize()` borrara la carpeta del proyecto entera. `Reorganizer` vuelve a comprobar cada tramo antes
  de tocar nada (`InvalidPathError`). Los slugs que genera `ContextBuilder` (kebab-case, con tildes) no cambian; un
  `context.json` con un tramo inválido deja de cargarse (`ContextError`).

## [3.5.1] - 2026-12-21

Sin cambios en la API pública ni en las dependencias: los imports de siempre (`doc_organize.core.models`,
`doc_organize.scan`) siguen funcionando igual.

### Changed

- **`core/models` pasa a ser un paquete** (#183, #184, #185): `core/models.py` (2196 líneas) se reparte en
  `enums`, `documents`, `dedup`, `scan`, `events`, `project`, `environment`, `usage`, `taxonomy`, `ai` y `context`.
  `core/models/__init__.py` solo reexporta; un test fija los 81 nombres de `__all__`.
- **`ScanCommand` más pequeño** (#179–#182): ayudantes sin estado a `scan/_support.py`, OCR a `scan/_ocr_stage.py`,
  informe de errores a `scan/_error_report.py`; fases `_discover` y `_plan_changes` y un solo `_run_report`.
  `scan_command.py` baja de 1537 a 1290 líneas. Nuevo test de la secuencia de eventos del escaneo.
- **Logging perezoso** (#177): las llamadas a `logging` usan `%s` en lugar de f-strings; ruff activa la familia `G`.
- **Tipado** (#178): menos `Any` en `ai/` y `converter/` (`object` o `DoclingDocument`).
- **Dependabot sin plazo mínimo**: se retira el `cooldown` de 14 días (pip y Actions), como en doc_organize_web desde
  el 2026-12-05. Sin cambios en el paquete.

## [3.5.0] - 2026-12-09

### Changed

- **Python 3.14 o superior** (antes 3.12): `requires-python = ">=3.14"`, CI solo en 3.14 y ruff/mypy con
  `py314`. Quien use 3.12 o 3.13 debe actualizar Python. El extra `[av]` ya funciona en 3.14 (numba/llvmlite
  publican ruedas cp314): se retira el aviso de la guía de instalación y de resolución de problemas.

### Fixed

- **IA / salida estructurada con texto alrededor (G76)**: con el esquema ya en el mensaje del sistema, `complete_json`
  y `stream_json` aceptan el primer bloque de código con JSON aunque el modelo escriba una frase antes o después
  (Claude Sonnet 4.6 por GitHub Copilot). Antes era `AiStructuredOutputUnsupportedError`. Con `json_schema` (primer
  paso) no cambia nada. En `stream_json`, una respuesta así se lee entera sin entregar `LlmTextDelta`: no hay avance,
  pero sí respuesta.

## [3.4.3] - 2026-12-08

### Fixed

- **Contexto / frescura**: `check_context_freshness` tampoco da como `added` los originales que una persona sacó del
  contexto (`exclude`, `Context.excluded_documents`). La 3.4.1 solo cubría las versiones antiguas; con un documento
  excluido, el contexto seguía saliendo desactualizado.

## [3.4.2] - 2026-12-08

### Fixed

- **IA / salida estructurada (G74)**: Claude por GitHub Copilot (verificado con `claude-sonnet-4.6`) ignora
  `json_schema` y escribe su propio JSON dentro de un bloque de código. Como era JSON, la escalera de G71 no repetía y
  `complete_json` fallaba con «no cumple su esquema». Ahora, un bloque de código que no pasa `parse` en el primer paso se
  repite una vez con el esquema en el mensaje del sistema y se recuerda para el modelo. En `stream_json`, sin el esquema
  en el mensaje del sistema, una respuesta que empieza con la valla de un bloque de código se corta antes de entregar
  nada y se repite igual; con él, la valla se acepta. Un modelo que respeta el formato no la escribe, así que gpt-4.1 y
  qwen3.5:9b no hacen ninguna llamada más.
- **IA / herramientas (G75)**: GitHub Copilot devuelve con Claude el texto en una `choice` y los `tool_calls` en otra.
  `complete_with_tools` solo leía la primera, así que `AgentRunner` no veía las herramientas pedidas. Ahora une las
  `choices`: el mensaje de la primera, con el primer texto que haya y todos los `tool_calls` en orden.

## [3.4.1] - 2026-12-08

### Fixed

- **Contexto / frescura**: `check_context_freshness` ya no da como `added` las versiones antiguas que se dejaron fuera
  con `versions="current_only"` (`Context.superseded_documents`). Antes, el contexto salía desactualizado aunque se
  reconstruyera.

## [3.4.0] - 2026-12-07

### Added

- **IA / streaming de JSON** (chat de doc_organize_web, fase 15): `LlmClient.stream_json(task, messages, *, schema, parse,
  schema_name=None, chunk_timeout_s=None, on_redacted=None) -> AsyncGenerator[LlmTextDelta | LlmJsonEnd[T], None]`,
  `complete_json` en streaming: la misma petición (mensajes redactados, `json_schema` estricto, temperatura 0, el
  `max_tokens` de la tarea) con `stream: true`. Entrega `LlmTextDelta` con el JSON en bruto y, al final,
  `LlmJsonEnd(task, model, value, text, response_format, usage, finish_reason, served_model, deployment_model,
  redacted, schema_in_prompt, kind="end")` con el valor validado por `parse`; `LlmJsonStreamEvent = LlmTextDelta |
  LlmJsonEnd`. Misma escalera de formatos que `complete_json` (400 → `json_object`; otro 400 → sin `stream_options`),
  pero G71 se detecta en el primer carácter: si no es `{`, `[` ni la valla de un bloque de código, el stream se corta
  **sin haber entregado nada** y se repite una vez con el esquema en el mensaje del sistema (se recuerda); si sigue
  igual, `AiStructuredOutputUnsupportedError`. Un texto que empieza como JSON pero no lo es al terminar es
  `AiResponseError` (ya se entregó), igual que un corte por `max_tokens` o un JSON que no pasa `parse`. Sin caché de
  resultados. Verificado contra LiteLLM Proxy 1.110.1 con el esquema de `grounded_answer_schema()`: Ollama
  (`qwen3.5:9b`) y GitHub Copilot (`gpt-4.1`) respetan `json_schema` en streaming y entregan el JSON por tokens.
- **IA / JSON a medias**: `parse_partial_json(text) -> Any`, para mostrar el avance de `stream_json`: cierra la cadena,
  los objetos y las listas abiertos, descarta el último elemento si está a medias sin poder cerrarse (clave sin valor,
  número o literal cortados) y quita la valla de un bloque de código; `None` si aún no hay nada que leer. No depende del
  orden de las claves.
- `LlmJsonEnd`, `LlmJsonStreamEvent` y `parse_partial_json` en `doc_organize.__all__` (y en `doc_organize.ai`).

### Fixed

- **Proyectos / `ScannedFoldersStore.list_folders`**: con la misma `added_at` (dos altas en el mismo tic del reloj,
  frecuente en Windows), la carpeta añadida después va primero, como pide «más recientes primero»; antes salía la más
  antigua, porque la ordenación es estable. Lo destapaba el test `test_list_folders_orders_most_recent_first`, que
  fallaba de vez en cuando en Windows; un test nuevo fija el reloj para reproducir el empate.

## [3.3.0] - 2026-12-07

### Added

- **Conversión / marcadores de página** (G58): `ScanOptions.page_markers: bool = False` y `page_markers: bool = False`
  (solo por nombre) en `DocumentConverter.convert_document` y `OCRScheduler.process_with_ocr`. Con `True`, el `.md`
  lleva una línea `<!-- page: N -->`, entre líneas en blanco, delante del primer bloque de cada página N: lo que la
  sigue empieza en esa página y los números siempre crecen; una página vacía no lleva marcador, y un bloque que cruza
  de página no se parte. En PDF, imágenes, PowerPoint (una página por diapositiva) y Excel (una por hoja); Word, HTML
  y Markdown no llevan, porque Docling no conoce sus páginas. Docling escapa `<!--` en el texto del documento, así
  que un documento no puede colar un marcador fuera de un bloque de código. Lo escribe un serializador propio, no
  `page_break_placeholder` de Docling, que pierde el número de página y coloca mal los saltos en PowerPoint. Con
  `extract_images`, las figuras las guarda doc_organize con los mismos nombres y bytes que Docling (hay un test que
  lo compara). Sin la opción, el Markdown es el de siempre; con ella, quitando los marcadores, también. Clave nueva
  `conversion.options.page_markers` (la opción pedida; `format_version` sigue en 2). Contrato en «Formato del `.json`
  de conversión» → «Marcadores de página».
- **Conversión / escala de las imágenes** (G60): `ScanOptions.images_scale: float = 1.0` (mayor que 0 y como mucho 4,
  `doc_organize.core.models.MAX_IMAGES_SCALE`) e `images_scale: float = 1.0` (solo por nombre) en
  `DocumentConverter.convert_document` y `OCRScheduler.process_with_ocr`; fuera de rango, `ValidationError` en
  `ScanOptions` y `ValueError` en `convert_document`. Se aplica a `PdfPipelineOptions.images_scale` de Docling **solo
  con `extract_images=True`**: Docling renderiza cada página también a esa escala aunque no guarde ninguna imagen, así
  que fuera de `extract_images` encarecería todos los PDF sin efecto. `ScanCommand` solo la pasa con `extract_images`
  y si no es 1.0. Clave nueva `conversion.options.images_scale`: la escala aplicada, o `null` si no se extrajeron
  imágenes o el formato no es PDF ni imagen. **Medición** (`scripts/measure_conversion_options.py`, corpus sintético
  de 10 páginas, 3 repeticiones, CPU): con 2.0 frente a 1.0, × 1,03 en segundos por página (0,80 frente a 0,78),
  × 2,87 en `img/` (2,7 frente a 0,9 MiB) y × 1,02 en memoria máxima. El valor por defecto sigue en 1.0; 2.0 es
  razonable si las imágenes se van a ver ampliadas y el disco no aprieta.

### Decisiones

- **G61 · `DoclingDocument` sin pérdida: no se hace en 3.3.0.** Puerta aprobada (D-6): mediana con gzip ≤ 2 × lo que
  ya ocupan `.md` + `.json`, y escribir más leer y volver a trocear ≤ 10 % de la conversión. Medido con
  `scripts/measure_conversion_options.py` sobre 2 PDF sintéticos (10 páginas), un HTML y un Markdown (CPU, docling
  2.156.0): **tamaño, pasa** (0,27 × con `save_as_json(PLACEHOLDER)` y gzip; 0,52 × en PDF, 0,13 × en HTML y
  Markdown); **tiempo, no pasa** (12,2 %). En PDF cuesta un 0,3 % de la conversión (11–14 ms frente a 3,1–4,5 s); en
  HTML y Markdown, un 24,6 % (13–14 ms frente a 53–56 ms), porque convertirlos es casi gratis. Con 2 documentos de
  cada tipo, la mediana depende de esa mezcla, así que el resultado no es concluyente. `EMBEDDED` no sirve: duplica
  las imágenes en base64 (648 KiB con gzip frente a 3 KiB sin ellas en el PDF de figuras). Si se retoma, la puerta
  tendría sentido por formato (solo PDF e imágenes, donde reconvertir es caro), con `PLACEHOLDER` o referencias a
  `img/<stem>/`, y en un PLAN propio, porque toca el contrato de salidas (rutas, huérfanos, ZIP, reorganización y la
  colisión de `<stem>.docling.json`).

## [3.2.0] - 2026-12-07

### Added

- **Caché / exclusiones** (G47): `CacheExclusions` (nuevo en `doc_organize.__all__` y en `doc_organize.cache`), las
  exclusiones de un escaneo aplicadas a la caché. `CacheExclusions.build(*, roots=(), exclude_paths=(),
  ignore_patterns=())` resuelve y valida como `ScanOptions`; `covers(file_path) -> bool` sigue exactamente el criterio
  del escaneo (`EntryFilter.covers_cached`, comprobado con un test); `empty`. **Nota para la web**: `covers` sustituye
  a `PathFilter` (su copia del criterio). `CacheManager.count_entries`, `load_cache_page`, `list_mime_types` y
  `list_subfolders` aceptan `exclude: CacheExclusions | None = None` (solo por nombre; también en solo lectura): lo
  filtra SQLite sin leer la caché entera, con un coste por entrada que no depende de cuántas rutas haya excluidas
  (con 100 000 entradas, unos 0,3 s más que sin exclusiones). `CacheManager.delete_excluded(exclude) -> list[str]` y
  `delete_entries(paths) -> list[str]` borran las entradas cubiertas o por ruta exacta, en una transacción, y
  devuelven las rutas borradas, ordenadas; `CacheError` en solo lectura, y unas exclusiones vacías no borran nada.
  Solo tocan `cache.db`: las salidas en disco se borran con `resolve_output_paths` y `resolve_images_dir` (receta en
  la referencia de la caché).

## [3.1.0] - 2026-12-07

### Added

- **IA / streaming de texto** (G66): `LlmClient.stream_text(task, messages, *, max_tokens=None, temperature=0.0,
  chunk_timeout_s=None, on_redacted=None) -> AsyncGenerator[LlmStreamEvent, None]`. Entrega varios
  `LlmTextDelta(text, kind="delta")` y, al terminar bien, un `LlmStreamEnd(task, model, text, usage, finish_reason,
  served_model, deployment_model, redacted, kind="end")`; `LlmStreamEvent = LlmTextDelta | LlmStreamEnd`. Los cuatro
  nombres y `LlmUsage` entran en `doc_organize.__all__`. Usa `POST /chat/completions` con `stream: true` y
  `stream_options.include_usage`, el modelo y la clave de la tarea (en la cabecera), los mensajes redactados como en
  `complete_json` (`on_redacted` antes de enviar) y el mismo transporte inyectable (una petición por stream). Antes del
  stream: reintentos de transporte y ante 429/503, `AiAuthError` (401/403) y `AiError`; un 400 con `stream_options` se
  repite una vez sin él y se recuerda para el modelo (su `usage` puede quedar vacío). Durante el stream no se reintenta:
  `{"error": …}` del proxy → `AiAuthError` (401/403) o `AiError`, con solo el código y el tipo en el mensaje, nunca el
  texto del proveedor; un fragmento que no es JSON → `AiResponseError`; corte sin `[DONE]` ni `finish_reason`, red o
  más de `chunk_timeout_s` sin ninguna línea (`None` = el timeout de la tarea; los `: ping` cuentan) →
  `AiConnectionError`. Cancelar la tarea que itera cierra la respuesta y la conexión; para salir con `break`, iterar
  dentro de `contextlib.aclosing(...)`. `ValueError` con `messages` vacío, `max_tokens < 1` o `chunk_timeout_s` no
  positivo o no finito. Formato SSE verificado en el código de LiteLLM Proxy 1.110.1 y contra un proxy en marcha
  (Ollama y GitHub Copilot): los dos aceptan `stream_options`, el uso llega en un fragmento aparte al final y
  `x-litellm-model-name` trae el despliegue (`ollama_chat/…`, `github_copilot/…`). Ollama informa `finish_reason:
  "stop"` aunque corte por `max_tokens`: `finish_reason` es `"length"` también si `completion_tokens` llega a
  `max_tokens`. Límite: el razonamiento de los modelos que lo emiten (`delta.reasoning_content`, p. ej. `qwen3.5:9b`)
  no se entrega; con `max_tokens` bajo el stream puede terminar sin texto.
  `AiHttpClientBase._stream` (interno) abre la respuesta sin leer el cuerpo con las mismas esperas y errores que
  `_request`.
- **IA / salida estructurada ignorada** (G71): si el modelo responde con texto que no es JSON (acepta `json_schema` y lo
  ignora), `complete_json` repite **una vez** con `json_object` y el esquema en un mensaje del sistema (detrás de los
  `system` iniciales) y recuerda el modelo para la sesión: sus llamadas siguientes van directas, con una sola petición.
  Si sigue sin ser JSON, lanza `AiStructuredOutputUnsupportedError(message, *, task, model)`, subclase de
  `AiResponseError` y sin el contenido de la respuesta. No se repite si la respuesta se cortó por `max_tokens`
  (`finish_reason == "length"` o, como Ollama informa `stop` aunque corte, `completion_tokens` igual a
  `max_tokens`), si no tiene formato de chat o si es JSON que no pasa `parse`: siguen siendo `AiResponseError`, como
  antes. Una respuesta que es entera un bloque de código Markdown (` ```json … ``` `) se acepta
  como JSON. Campo nuevo `LlmResult.schema_in_prompt: bool = False`. `count_tokens(schema=…)` cuenta el mensaje del
  sistema para los modelos recordados. `AiResponseError` y `AiStructuredOutputUnsupportedError` entran en
  `doc_organize.__all__`.
- **IA / modelo del despliegue** (H1): LiteLLM reescribe el campo `model` de la respuesta al alias pedido, así que
  `served_model` suele dar el alias. Campos nuevos `deployment_model: str | None = None` en `LlmResult`,
  `EmbeddingResult` y `LlmStreamEnd`, leídos de la cabecera `x-litellm-model-name` del proxy (constante
  `doc_organize.ai.llm_client.DEPLOYMENT_MODEL_HEADER`); `None` si no viene o el resultado sale de la caché.
  `served_model` no cambia.

### Changed

- **IA / `complete_json`** (G71, cambio de comportamiento): una respuesta que no es JSON ya no es `AiResponseError` a la
  primera: hay una petición más, con el esquema en el mensaje del sistema. Si sigue sin serlo, el error es
  `AiStructuredOutputUnsupportedError`, que sigue siendo un `AiResponseError`.

## [3.0.0] - 2026-12-05

### Added

- **IA / recuento de tokens** (G70): `LlmClient.count_tokens(task, messages, *, tools=None, schema=None,
  schema_name=None, call_endpoint=False)` devuelve un `TokenCount` (nuevo en `__all__`) con los tokens de entrada de la
  petición según `POST /utils/token_counter` del LiteLLM Proxy. Lleva el modelo con el que contó el proxy
  (`model_used`), el tokenizador (`tokenizer_type`), de dónde sale el recuento (`count_source`, `from_provider`) y lo
  redactado. No llama al modelo ni gasta tokens. Los mensajes se redactan como en `complete_json`, y la clave va en la
  cabecera. Con `call_endpoint=True` usa la API de recuento del proveedor si la tiene. **Nota para la web**: sustituye
  la estimación por caracteres (3,5 por token) de la fase 13. Para comparar con la ventana (`model_info`) y detectar
  truncados (`LlmUsage.prompt_tokens`) usa el recuento del proxy. Con un tokenizador de respaldo (un modelo local que el
  proxy no conoce) el recuento sigue siendo aproximado.

### Changed

- **Mantenimiento** (sin cambios funcionales ni de API): fuera 7 `type: ignore` que ya no silenciaban nada (`review_agent`,
  `context_builder`, `scan_command`) y `dict` tipado en `litellm_usage_client`. mypy activa `warn_unused_ignores`.

### Removed

- **GitHub Copilot** (incompatible, obsoleto desde 2.1.0): se retiran `GitHubCopilotUsageClient` y
  `github_copilot_usage_config_from_env()` (`doc_organize.ai`), `GitHubCopilotUsageConfig` (`doc_organize.core.models`)
  y el valor `UsageSourceName.GITHUB_COPILOT`; `DOC_ORGANIZE_GITHUB_USERNAME` y `DOC_ORGANIZE_GITHUB_PAT` dejan de
  leerse. Ninguno estaba en `doc_organize.__all__`. El uso y el coste de IA se consultan en LiteLLM
  (`LiteLLMUsageClient`). **Migración**: [Hacia 3.0](docs/guides/migracion_3_0.md).

## [2.17.0] - 2026-12-05

### Added

- **Conversión / `.json` versionado** (L-23): bloque `conversion` en la raíz con `format_version` (2), las versiones
  de doc_organize, Docling y docling-core, `converted_at` (UTC ISO 8601) e `input_format`. Lleva también las opciones
  efectivas:
  - OCR: si se aplicó, el motor y si fue el segundo pase automático por `ocr_required`;
  - descripción de imágenes: si se aplicó y con qué modelo;
  - extracción de imágenes;
  - modo de tablas.

  Incluye además las notas de calidad de Docling (`confidence`, global y por página; `null` en vez de NaN), el
  inventario de páginas en PDF e imágenes (`total`, `native_text`, `ocr`, `without_text`, `unknown`), el título del
  propio documento (`document_title`; `title` sigue siendo el nombre del fichero) y `markdown_sha256`, la huella del
  Markdown hermano. Ver [Formato del `.json` de conversión](docs/api/formato_conversion.md).
- **Conversión / fragmentos con identidad** (L-24): cada fragmento lleva `id` (el `self_ref` de Docling de su primer
  elemento) y `labels` (las etiquetas de Docling: `paragraph`, `table`, `list_item`, `picture`, `document_index`…).
  `image_description_details` da cada descripción automática con su modelo y su imagen. `image_descriptions` sigue
  siendo una lista de cadenas.
- **Conversión / tablas legibles** (L-25): el texto de una tabla es Markdown con su fila de cabecera, generado desde
  la estructura de Docling (`serializer_provider` de `HierarchicalChunker`). Una tabla de más de 3072 caracteres se
  parte por filas y cada parte repite la cabecera (`table_part`/`table_parts`). Cada fragmento de tabla lleva
  `table_ordinal`, la posición de la tabla en el Markdown del documento, y `sheet`, el nombre de la hoja en las hojas
  de cálculo.
- **Pasajes citables** (L-27): `iter_passages(document)` devuelve los `Passage` de un `ConversionDocument`. Cada uno
  tiene tipo (`text`, `table`, `generated`, `index` o `repeated`), texto y un `PassageLocator` con la sección, el
  ordinal, `page_numbers`, los `id` de sus fragmentos, la tabla y la hoja. Aplica las reglas del §8.1 del chat
  documental de doc_organize_web que dependen solo del documento. Los umbrales son parámetros con los valores de la
  web por defecto: `max_chars=3072`, `repeated_min_chars=30` y `repeated_min_count=5`. No carga Docling.
- **`count_pages(path)`**: cuenta las páginas de un PDF con pypdfium2 bajo el cerrojo de PDFium del proceso, el mismo
  que usa Docling. Devuelve `None` si no puede abrirlo. No carga Docling al importarse.
- `parse_conversion_document` lee el formato 2 y los anteriores. `ConversionChunk` gana `id`, `labels`,
  `page_numbers`, `captions`, `image_descriptions` (`ImageDescription`), `table_ordinal`, `sheet` e `is_table`.
  `ConversionDocument` gana `document_title`, `conversion` (`ConversionInfo`, con `PageInventory`) y
  `format_version`. Todo tiene valor por defecto y lo que un `.json` no trae queda en `None` o vacío.
- `convert_document(ocr_trigger=)` (*keyword-only*): `OCRScheduler` pasa `"ocr_required"` para que el `.json` registre
  el pase automático.
- Nombres nuevos en `doc_organize.__all__`: `ConversionChunk`, `ConversionDocument`, `ConversionInfo`,
  `ImageDescription`, `PageInventory`, `parse_conversion_document`, `read_conversion_document`, `Passage`,
  `PassageKind`, `PassageLocator`, `iter_passages` y `count_pages`.

### Changed

- **IA / `validate_citations`**: la regla de tablas deja de ser provisional. En un pasaje `table` en Markdown, la cita
  debe llevar una palabra de la cabecera o de la primera celda de una fila citada; si no, motivo
  `table_without_header_or_row` (nuevo valor de `CitationIssue`).
- **Dependencias**: `docling[rapidocr]>=2.156.0` (antes `>=2.0.0`; también en el extra `av`) y `docling-core>=2.109.0`,
  que pasa a declararse porque se importa directamente. Con la cota anterior, pip podía instalar docling 2.146 o
  anterior junto a docling-core 2.106 o posterior. Esa mezcla incumple el contrato de espacios de los grupos en línea y
  pega palabras con formato en DOCX y HTML («negritatexto»). Además se ganan los títulos con texto rico en el troceado,
  los arreglos del backend de Excel y el cerrojo de PDFium en los backends de Office.
  - El Markdown y los fragmentos de un mismo documento pueden cambiar respecto a una conversión anterior: espacios en
    línea, notas al pie, lenguaje de los bloques de código y sangría de listas.
  - El esquema de `DoclingDocument` pasa a 1.12. La librería no guarda `DoclingDocument`, solo Markdown y su `.json`.
- **Descripciones automáticas de imagen fuera del texto** (G57): ya no van en `text` de los fragmentos, ni por tanto
  en `ConversionDocument.text`, que leen las reglas y la clasificación. En el Markdown van como cita rotulada:
  `> [Descripción automática de imagen · <modelo>] …`. Una imagen sin pie conserva su fragmento, con `text` vacío.
- **Tablas en Markdown en vez de tripletas** `fila, columna = valor` en el `text` de los fragmentos. Las tablas
  enormes salen en varios fragmentos.
- **Referencias de imagen POSIX** (L-26, G59): el Markdown usa `/` en las referencias a `img/<stem>/…`, también en
  Windows.

Todo esto afecta solo a lo que se convierta a partir de esta versión. Los `.json` anteriores no se reescriben y se
siguen leyendo.

### Nota para doc_organize_web

Resuelve **G53** (inventario de páginas), **G54** (`.json` versionado), **G55** (fragmentos con identidad y tipo),
**G56** (tablas en Markdown con cabecera y nombre de hoja), **G57** (descripciones separadas), **G59** (referencias
POSIX), **G62** (pasajes con localizador), **G67** (`count_pages` con el cerrojo dentro de la librería) y **G68**
(`table_ordinal` y `markdown_sha256`). G69, `document_title`, va en el bloque `conversion`. Las tareas son L-23…L-27.

- **`format_version` nuevo.** Un `.json` con `conversion.format_version >= 2` trae todo lo anterior. Sin bloque
  `conversion` es del formato 1, anterior a 2.17.0, y la web debe mantener sus rodeos para él:
  - tablas tomadas del Markdown;
  - ordinal más huella como identificador;
  - heurísticas de tipo;
  - `pages.py`.

  `conversion.doc_organize` y `conversion.format_version` mantienen los nombres que ya lee `conversion_json.py`.
- **La web 3.9.0 lee el formato 2 sin cambios.** Las claves y los tipos que lee no cambian:
  - `text`, `headings` y `captions` son cadenas, y `page_numbers` son enteros;
  - `image_descriptions` sigue siendo una lista de cadenas, no de objetos, porque `_strings` descartaría los objetos;
  - quitar de `text` las descripciones ya no hace nada, porque ya no están ahí.

  Lo que pierde la 3.9.0 hasta que use lo nuevo: una tabla en Markdown no casa con `triplets()`, así que se indexa como
  pasaje `text` y se puede unir a sus vecinos. Para recuperar el pasaje `table`, la web debe usar `labels` o
  `iter_passages` cuando `format_version >= 2`.
- **`count_pages`** sustituye a `integrations/doc_organize/pages.py`. Ya no hace falta importar
  `docling.utils.locks`.
- **Validación de citas en tablas** (§9.2.6). En un pasaje `table` en Markdown, `validate_citations` exige además que la
  cita lleve una palabra de la cabecera o de la primera celda de una fila que abarca; si no, la descarta con el motivo
  nuevo `table_without_header_or_row` (nuevo valor de `CitationIssue`). Los pasajes de tabla en tripletas siguen con
  la regla de 2.16.0. Si la web compara los motivos con una lista cerrada, debe añadir el nuevo.
- **Coste**, medido sobre el conjunto sintético: PDF nativo, escaneado y mixto, DOCX con tabla, XLSX con dos hojas,
  PPTX e imagen; 11 conversiones, con y sin OCR, mediana de 3 repeticiones tras calentar los modelos.
  - Tiempo: 41,7 s → 36,4 s. No sube; la diferencia es ruido.
  - Markdown: 8 018 → 8 018 bytes.
  - `.json`: 13 211 → 28 339 bytes. Sube un 114 % porque estos documentos son diminutos (entre 0,2 y 3 kB) y el
    aumento es fijo: unos 0,6 kB del bloque `conversion` por documento, más unos 0,4 kB por página de
    `confidence.pages` en PDF e imágenes.
  - En el corpus del §2.5, con unos 130 kB por `.json`, el aumento es de un 1–2 %. Las tablas en Markdown ocupan
    menos que las tripletas: el `.json` del DOCX con tabla baja de 3 228 a 3 086 bytes aunque lleva el bloque.
- **Texto alternativo de imágenes.** Docling reciente, desde 2.156 en Excel, pone en `meta.description` texto escrito
  por el autor. Solo se separa del `text` y se rotula como descripción automática lo que describe el modelo cuando se
  aplicó la descripción de imágenes (`options.picture_description.enabled`).

## [2.16.0] - 2026-12-05

### Added

- **IA / tarea `answer`** (L-20): nueva tarea para responder preguntas sobre los documentos con citas (el chat de
  doc_organize_web). Tiene su propio modelo (alias `doc-organize-answer`), clave, `max_tokens` (2048 por defecto) y
  timeout, aparte de `agent`. `settings_from_env` lee `DOC_ORGANIZE_LITELLM_MODEL_ANSWER` y `…_VIRTUAL_KEY_ANSWER`, y
  `check_environment` la comprueba si tiene modelo o clave propios. No trae prompt empaquetado, porque lo compone quien
  llama: `PromptRegistry().get("answer")` lanza `AiConfigurationError` y lo explica.
- **IA / respuestas fundamentadas** (L-21, `doc_organize.ai.grounding`): modelos `GroundedAnswer`, `Claim`, `Citation`
  y `SourcePassage`, esquema `grounded_answer_schema()` para `LlmClient.complete_json` y
  `validate_citations(answer, passages) -> CitationReport`, que es pura y determinista (sin IA ni E/S). Comprueba que
  cada cita se refiere a una fuente del turno y que su texto aparece en ella tras normalizar
  (`normalize_citation_text`, la misma normalización que la web: NFC, `fold_text` y espacios colapsados). Una afirmación
  `documented` sin cita válida se retira; apoyada solo en descripciones automáticas pasa a `inference`; apoyada solo en
  índices o texto repetido se retira. Un número suelto no vale como cita de una tabla. Da por afirmación el motivo de
  cada cita rechazada y el estado propuesto (`partial` si se retiró alguna). Ver
  [Respuestas fundamentadas](docs/api/grounding.md).
- **IA / capacidades del modelo** (L-22): `await LlmClient.model_info(task) -> ModelInfo` lee de `GET /model/info` de
  LiteLLM la ventana de entrada, la salida máxima y si el modelo de la tarea admite herramientas y salida estructurada
  (`None` en lo que el proxy no diga). La clave va en la cabecera, nunca en la URL. Como `/model/info` no filtra por
  nombre (verificado en LiteLLM 1.112.2), busca el alias configurado entre los modelos que ve la clave.
- `deploy/litellm/config.yaml.example` y la guía del proxy incluyen el alias `doc-organize-answer`.

### Nota para doc_organize_web

Resuelve **G63** (tarea `answer`), **G64** (respuesta fundamentada y validación de citas) y **G65** (capacidades del
modelo); las tareas son L-20, L-21 y L-22. Nombres públicos nuevos en `doc_organize.__all__`: `ModelInfo`,
`GroundedAnswer`, `Claim`, `Citation`, `SourcePassage`, `validate_citations`, `CitationReport`, `ClaimCheck`,
`InvalidCitation`, `grounded_answer_schema`, `normalize_citation_text`, `fold_text`, `MAX_QUOTE_CHARS`,
`GroundedAnswerStatus`, `SourceKind`, `CitationIssue`, `ClaimIssue` y `ClaimOutcome`. Valor nuevo `"answer"` en
`AiTask`/`AI_TASKS`. Ninguna firma cambia.

Decisiones que afectan a la web:

- Una cita a una fuente `aggregate` puede llevar `quote` nula o vacía. Esa fuente apoya una afirmación `documented`.
- La regla de las tablas es provisional: la cita debe tener una palabra de 3 o más letras, sin comprobar todavía que
  sea de su fila o de la cabecera (eso llegará con L-25).
- `Citation` no rechaza una `quote` de más de 300 caracteres; la rechaza `validate_citations` (`quote_too_long`), así
  que una sola cita larga no invalida la respuesta entera.

## [2.15.2] - 2026-12-04

### Fixed

- **revisor** (`ReviewAgent`): las herramientas `get_document` y `propose_decision` encuentran el documento aunque el
  modelo escriba la clave en otra forma Unicode. Un nombre de fichero creado en macOS trae las tildes descompuestas
  (NFD) y el modelo las escribe precompuestas (NFC), así que esas propuestas se rechazaban con «no está en tu parte de
  la cola». Ahora se comparan en NFC y la propuesta conserva la clave original, la de las decisiones y la cola.

## [2.15.1] - 2026-12-04

### Fixed

- **escaneo / OCR**: los PDF mixtos (páginas con texto nativo y páginas escaneadas) pasan a la segunda pasada con OCR.
  `DocumentConverter._needs_ocr` solo miraba el `parse_score` global de Docling, que descarta las páginas `NaN`, así
  que esos PDF quedaban en `success` sin el texto de sus páginas escaneadas. Ahora basta con que una página de
  `confidence.pages` no tenga texto nativo. Los formatos que no son PDF ni imagen siguen sin pedir OCR (G39).

## [2.15.0] - 2026-12-04

### Added

- **exportación**: el Excel de la caché (`write_cache_xlsx`, `export cache-xlsx`) añade al final las columnas Tamaño
  (bytes), Tipo MIME, Fecha de creación (UTC), Permisos y Propietario, que el escaneo ya guardaba desde 1.5.0. Vacías
  si la entrada no las tiene. Las columnas anteriores no se mueven.

### Changed

- **plantillas incluidas** (`ia-iso42001`): palabras clave nuevas en el dominio `impacto` («impacto algoritmico»,
  «impacto etico», «implicaciones eticas», «personas y colectivos») y en el tipo `ficha-modelo` («ficha tecnica»,
  «version y entorno»); sin cambiar slugs. En la colección real de 91 documentos de IA, por reglas `impacto` pasa de 0
  a 4 documentos, `ficha-modelo` de 3 a 26 y la cobertura de tipos del 26 al 52 %; con la IA, tipo igual (37/37) y
  dominio 26/44 → 28/44 (Revisión 25).

## [2.14.0] - 2026-12-03

### Changed

- **plantillas incluidas**: `calidad` pasa a llamarse `calidad-iso9001` y se amplía con los dominios `liderazgo`,
  `riesgos-oportunidades`, `competencia` y `produccion`, los tipos `normativa-legal`, `guia`, `manual`, `politica`,
  `acuerdo`, `plan` e `informe-auditoria` (`evidencia` queda para certificados) y los marcos `iso-14001`, `iso-45001`
  e `iso-33000`. Conserva todos los slugs de `calidad`. Medido en una colección real de 2595 documentos: con la IA, tipo
  0,31 → 0,85 y dominio 0,45 → 0,91; por reglas, tipos coherentes con el nombre del 4,2 al 61,8 % (Revisión 24).
- **plantillas incluidas** (`sgi-integrado`): marcos nuevos `iso-27002`, `iso-45001`, `iso-42001` y `ria`; dominios y
  tipos sin cambios (ampliarlos empeoraba la IA).

### Deprecated

- **plantillas incluidas**: el nombre `calidad` carga `calidad-iso9001` con un aviso en el log y ya no sale en los
  listados; se retira en 3.0 (`DEPRECATED_BUILTIN_ALIASES`).

## [2.13.0] - 2026-12-03

### Added

- **plantillas incluidas**: tres plantillas nuevas, sin perfil.
  - `ens`: Esquema Nacional de Seguridad (Real Decreto 311/2022), con 13 dominios por grupos de medidas del Anexo II
    (los códigos como «op.exp» son palabras clave), 12 tipos y los ejes de etiqueta `categoria` y `marcos`. Medida en
    una colección real de 2506 documentos: por reglas clasifica poco (dominio en el 11 %) pero casi sin errores (1,4 %
    de dominios incoherentes con el código del nombre); con la IA, dominio 0,97 (35/36) y tipo 0,88 (23/26).
  - `ia-iso42001`: sistema de gestión de la IA (ISO/IEC 42001), con 10 dominios por cláusulas y controles del Anexo A.
  - `ia-reglamento-ue`: cumplimiento del Reglamento (UE) 2024/1689 de Inteligencia Artificial, con 10 dominios por
    bloques de obligaciones y los ejes de etiqueta `nivel_riesgo`, `rol` y `marcos`.

  Las dos de IA, medidas en una colección real de 91 documentos de implantación de ISO/IEC 42001 y del RIA: con la
  IA aciertan el tipo en todos (38/38 y 25/25) y el dominio en torno a 0,6 (27/44 y 12/20); por reglas clasifican el
  dominio de pocos (29 % y 13 %), y `competencias`, `impacto` y `ficha-modelo` aún no encajan con cómo se escriben
  esos documentos (Revisión 23).

## [2.12.0] - 2026-12-03

### Added

- **deploy**: `deploy/litellm/docker-compose.override.yml` fija la imagen de LiteLLM Proxy a `v1.110.1` (publicada hace
  al menos 2 semanas) en lugar de `main-stable`; docker compose lo aplica solo.

### Changed

- **plantillas incluidas** (`sgi-iso27001`): dominios nuevos `incidentes`, `proveedores`, `operaciones-tecnologia`,
  `personas` y `proteccion-datos`; tipos nuevos `normativa-legal`, `guia`, `manual`, `acuerdo`, `plan` e
  `informe-auditoria` (`evidencia` queda para certificados); marcos nuevos `lopdgdd`, `iso-22301` y `nist-csf`.
  Ningún slug se quita ni se renombra: las decisiones guardadas siguen valiendo. Cambian palabras clave de
  `gobierno-seguridad`, `gestion-riesgos`, `control-acceso` y `cumplimiento`. Medido en una colección real de 2506
  documentos: dominios incoherentes con el nombre del documento 17,2 → 7,5 % y tipos 9,8 → 6,2 % por reglas; con la
  IA, tipo 0,43 → 0,96 y dominio 0,33 → 0,78 (IC 95 % por encima de 0 en los dos). Sin perfil (Revisión 22). Un
  contexto construido con `sgi-iso27001` tiene carpetas nuevas al reconstruirlo.

## [2.11.0] - 2026-12-03

### Changed

- **plantillas incluidas** (`sgi-integrado`): dominios nuevos `personas`, `proteccion-datos` y `cumplimiento-legal`;
  tipos nuevos `acuerdo` y `guia`; marcos nuevos `lopdgdd`, `lssi`, `iso-14001` y `nist-csf`. Ningún slug se quita ni se
  renombra: las decisiones guardadas siguen valiendo. Cambian las palabras clave de `riesgos`, `incidencia`,
  `cadena-suministro`, `tecnologia`, `registro-evidencia` y `certificado`, y el orden (`guia` antes que `manual`,
  `politica` y `procedimiento`; `cumplimiento-legal` al final). Medido en una colección real de 2506 documentos: tipos
  coherentes con el nombre del documento 34 → 56 % e incoherentes 9,6 → 6,3 % por reglas; con la IA, dominio 0,56 →
  0,92 (+0,36, IC 95 % [0,19, 0,53]) y tipo 0,70 → 0,79. Sin perfil: el probado quedó por debajo (Revisión 21). Un
  contexto construido con `sgi-integrado` tiene carpetas nuevas al reconstruirlo.

## [2.10.1] - 2026-12-03

Solo CI: el paquete es el mismo que el de la 2.10.0.

### Fixed

- **ci**: despliegue de la documentación en GitHub Pages. El job `deploy` de `docs.yml` instalaba las dependencias
  pero no construía el sitio, así que `./site` no existía y fallaba en cada push a `main` (nunca se había
  desplegado). Ahora ejecuta `zensical build --strict` antes de publicar, y los cambios en el propio workflow lo
  disparan.

## [2.10.0] - 2026-12-03

Plantillas incluidas escritas para cómo puntúan las reglas: muchos menos tipos incoherentes con el nombre del
documento, con los mismos slugs. Versión menor: sin cambios en la API; cambia el contenido de las plantillas
incluidas.

### Added

- **benchmark** (`scripts/benchmark/run.py`, no se empaqueta): ablaciones `terms` y `terms_title` (los ejes que
  organizan puntúan como `AxisRuleScorer`; en la segunda, el título cuenta doble). Medidas en F0: no pasan la puerta
  (Revisión 20 de `.ai/DECISIONS_LOG.md`), así que la librería no cambia de puntuación.

### Changed

- **plantillas incluidas** (`calidad`, `sgi-integrado`, `sgi-iso27001`): reescritas para cómo puntúan las reglas los
  ejes que organizan (`score_catalog`, aciertos ÷ términos): pocas palabras clave por valor (como mucho 6 términos con
  las del slug), frases propias del tema o del tipo («este procedimiento», «evaluacion de proveedores») en vez de
  palabras que salen en casi cualquier documento de un sistema de gestión («norma», «registro», «seguridad») y ningún
  término compartido entre valores. Mismos slugs de dominios y tipos: las decisiones guardadas siguen valiendo.
  `sgi-integrado` y `sgi-iso27001` añaden el eje de etiqueta `marcos`; en `sgi-integrado`, `manual` pasa antes que
  `politica`. Medido en una colección real de 2506 documentos: entre los documentos cuyo nombre dice su tipo, los que
  reciben uno incoherente por reglas bajan de 82 a 3 % (`calidad`), de 42 a 6 % (`sgi-integrado`) y de 31 a 1 %
  (`sgi-iso27001`); la cobertura por reglas baja (eran sobre todo empates). `calidad` trae además descripciones nuevas y
  un perfil con reglas de desempate y ejemplos: con la IA sobre todos los documentos (50 de esa colección), el tipo
  acierta 0,78 → 0,92 (+0,14, IC 95 % [0,04, 0,26]). En las SGI no cambia lo que lee la IA (nombres, descripciones y
  cuerpo): sus versiones con descripciones y perfil nuevos no pasaron la puerta de no inferioridad (−0,04 y 0,00, con
  intervalos de ±0,1). Un contexto construido con una plantilla incluida cambia al reconstruirlo.

## [2.9.0] - 2026-11-30

Subcarpetas en la caché para filtrar y navegar por carpetas sin leerla entera, y el tipo MIME de los documentos de
Office sin depender del sistema. Versión menor: parámetros nuevos con valor por defecto y un método nuevo.

### Added

- **cache**: subcarpetas. `CacheManager.count_entries`, `load_cache_page` y `list_mime_types` aceptan `folder` (una
  subcarpeta de `relative_to`, obligatorio con ella, y todo lo que cuelga de ella; `/` como separador, sin distinguir
  mayúsculas, también en cachés escritas en Windows). Nuevo `CacheManager.list_subfolders(parent, *, relative_to, ...)`:
  las subcarpetas inmediatas con su recuento, agrupadas en SQLite (< 1 s con 100 000 entradas). Nuevo
  `normalize_cache_folder` (valida: sin `..`, `.`, segmentos vacíos ni caracteres de control). Para el filtro por
  subcarpeta de la lista de documentos de doc_organize_web.

### Fixed

- **scanner**: `guess_mime_type` da el tipo de los documentos de Office (OOXML: `.docx`, `.xlsx`, `.pptx` y sus
  variantes) y OpenDocument sin depender de `/etc/mime.types`. En una imagen Docker `slim` salían sin tipo. Un
  reescaneo los rellena (`_refresh_file_metadata`).

## [2.8.0] - 2026-11-29

La IA sobre todos los documentos sin perder los ejes que solo etiquetan: `ai_scope="all_axes"`. Versión menor: un
valor nuevo de `AiScope`; ninguna firma cambia y `"all"` se comporta como en 2.7.0.

### Added

- **`ai_scope="all_axes"`** en `ContextBuilder.build` y `dry_run_classify` (con manifiesto; sin él, `ValueError`): lo
  de `"all"` y, en la misma llamada, los ejes que solo etiquetan y estén vacíos (también los de `rules: false`), que
  solo se rellenan, como con `"missing_axes"`. Sin llamadas extra. Es una opción aparte de `"all"`, que no cambia: en
  F0 (100 documentos, plantilla con un eje `rules: false`), dominio 0,57 → 0,58 (IC [−0,04, 0,06], no pasa la puerta de
  no inferioridad de −0,03) y tipo 0,78 → 0,83 (IC [0,00, 0,11]); un 36 % más de tiempo, un 32 % más de tokens de
  salida y 1 respuesta de 100 cortada por el tope de `max_tokens` de `classify` (1024).
- **Benchmark** (`scripts/benchmark/run.py`): `ai_scope = "all_axes"` en una configuración cuenta como IA sobre toda
  la referencia (comprueba que la IA llegó a todos).

- **Benchmark** (`scripts/benchmark/run.py`, no se empaqueta): `run` guarda en `contextos/` el contexto en seco de cada
  configuración y repetición, y en `run.json` los documentos medidos, las raíces y las columnas. El subcomando nuevo
  `compare` compara de forma pareada (la misma puerta) dos configuraciones medidas en ejecuciones distintas sin volver
  a clasificar, y rechaza las que no se pueden parear (otra referencia, tramo, semilla o documentos).

## [2.7.0] - 2026-11-28

La IA puede clasificar todos los documentos (P3, tras el cierre de F0) y la puerta de `compare_classifications` deja de
aceptar candidatas degeneradas (lo destapó la primera medición real de F0). Versión menor: un valor nuevo de `AiScope`,
campos nuevos con valor por defecto y un cambio de comportamiento en la puerta (ver «Changed»). Ninguna clasificación
cambia si no se pide `ai_scope="all"`.

### Added

- **`ai_scope="all"`** en `ContextBuilder.build` y `dry_run_classify` (con manifiesto; sin él, `ValueError`): la IA
  clasifica todos los documentos en el dominio y el tipo de material y **sustituye** lo que asignaron las reglas. Lo
  decidido por personas no se pregunta. En F0 (100 documentos, `qwen2.5:14b`), 0,53 en dominio y 0,79 en tipo frente
  a 0,20 y 0,20 de las reglas. La cola de revisión no avisa de cada discrepancia con las reglas. Todo el corpus va al
  modelo: una llamada por documento.
- **Propuesta de las reglas por eje**: `DomainDocument.rules_material_type` y `rules_material_type_confidence` (como
  `rules_domain` en el dominio), con cualquier alcance.
- **`AiPhaseStats.replaced`**: ejes en que la IA sustituyó un valor distinto de las reglas (`ai_scope="all"`).
- **Benchmark** (`scripts/benchmark/`, repositorio): `ai_all` usa `ai_scope="all"`; el truco de 2.6.0 (umbral 1,01) sigue
  disponible como `ai_all_legacy` para comparar con lo medido antes.

- **Línea base de mayoría**: `AxisEvaluation.majority_value` y `majority_accuracy` (exactitud de asignar siempre el
  valor más frecuente); `AxisComparison.majority_value`, `majority_accuracy` y `above_majority`.
- **F1 macro en la comparación**: `AxisComparison.macro_f1` (`MetricComparison` con intervalo por bootstrap).
  `ClassificationComparison.to_markdown()` añade las columnas de F1 macro y de mayoría, y
  `EvaluationReport.to_markdown(detail=True)` la línea base.

### Changed

- **`AxisComparison.non_inferior`** exige además que el F1 macro no baje más de `margin` (por su valor, no por su
  intervalo), y **`improved`** que la candidata supere la línea base de mayoría. En F0, la ablación `no_divide` asignaba
  el valor mayoritario a casi todo: subía la exactitud de tipo de 0,20 a 0,54 (mayoría: 0,55) y hundía el F1 macro de
  dominio de 0,25 a 0,07, y con la puerta de 2.6.0 «mejoraba». Una comparación que pasaba la puerta puede dejar de
  pasarla; ninguna que no la pasaba empieza a pasarla.

### Fixed

- **`scripts/benchmark/run.py`** (repositorio): sin `--root`, las claves salen de la carpeta común de **todo** el
  contexto guardado, no del tramo medido (si todos sus documentos colgaban de una subcarpeta, `dry_run_classify` los
  descartaba todos); y la medición se aborta si la construcción en seco no tiene todos los documentos pedidos o si «IA
  sobre toda la referencia» no clasificó todos los legibles (antes pasaba con 0 enviados = 0 clasificados).

## [2.6.0] - 2026-11-27

Medir la clasificación antes de cambiarla (F0 del análisis de precisión del contexto). Versión menor: API nueva, campos
nuevos con valor por defecto y dos cambios de comportamiento acotados (ver «Changed» y «Fixed»); ninguna clasificación
cambia y sin dependencias nuevas.

### Added

- **Métricas por valor** en `AxisEvaluation`: `per_value` (`ValueMetrics`: soporte, asignados, aciertos, precisión,
  recall y F1), `macro_f1`, `selective_accuracy` (exactitud sobre lo asignado: una abstención no es un error),
  `confusion_matrix` completa y `accuracy_by_confidence` (`ConfidenceBin`, por fase y tramo de confianza).
  `EvaluationReport.to_markdown(detail=True)` añade la tabla por valor.
- **`compare_classifications(baseline, candidate, gold)`**: diferencia pareada documento a documento con intervalo de
  confianza (bootstrap determinista con `seed`), prueba de McNemar y veredicto de no inferioridad (`margin`) y mejora
  (`ClassificationComparison`, `AxisComparison`, `MetricComparison`).
- **`UNCLASSIFIED_SLUG`** en la API pública y la propiedad **`Domain.is_placeholder`**: un consumidor ya no tiene que
  conocer el slug `sin-clasificar`.
- **`scripts/benchmark/`** (repositorio, no se empaqueta): benchmark reproducible con partición fija, ablaciones del
  puntuador v1, IA sobre toda la referencia, repeticiones, informe Markdown, hoja para etiquetar a ciegas y kappa.
- Guía [Medir la clasificación](docs/guides/medir_clasificacion.md) con el protocolo.

### Changed

- **El dominio marcador `sin-clasificar` nace en `DomainStatus.DRAFT`** (estado `borrador`), también con plantilla o
  manifiesto; antes era `CONFIRMED`, como un dominio del catálogo, y doc_organize_web lo mostraba como «Confirmado».
  Ningún otro código de la librería lee el estado: no cambia la clasificación, la reorganización ni el sitio.

### Fixed

- **Cola de revisión**: un documento con el eje de subcarpeta (tipo de material) vacío y el de carpeta con valor genera
  un elemento `unclassified` en ese eje (salvo que el dominio lo decidiera una persona). Hasta ahora ese error no salía
  en ninguna parte; la cola tendrá más elementos `unclassified` en proyectos con manifiesto.

## [2.5.0] - 2026-11-24

Versiones de un documento aunque cambie el formato y el periodo real del gasto de LiteLLM. Versión menor: un parámetro
nuevo con valor por defecto y dos cambios de comportamiento (ver «Changed»); sin dependencias nuevas.

### Added

- **Versiones entre formatos**: `ContextBuilder.build(..., version_across_extensions=True)` agrupa versiones aunque cambie
  la extensión (`Manual_v2.docx` con `Manual_v3.pdf`); por defecto no. `Context.versions_across_extensions` lo registra.
  Una decisión `set_current_version` sobre una versión en otro formato ya se aplica (antes, `not_versioned`).

### Changed

- **La misma versión en varios formatos es vigente entera**: con `versions="current_only"` solo salen las versiones
  menores que la vigente, y con `"mark"` todos los ficheros de la versión vigente llevan `is_current=True`. Hasta 2.4.x,
  dos ficheros de la misma versión en un grupo (`Manual_v3.docx` y `Manual v3.docx`) dejaban uno fuera.
- **Consumo de LiteLLM**: `LiteLLMUsageClient.get_usage` devuelve `product="litellm"` (antes siempre `"anthropic"`) y
  `period_start` desde que cuenta el gasto acumulado: el último reinicio del presupuesto (`budget_reset_at -
  budget_duration`) o la creación de la clave (`created_at`); sin esas fechas, hoy como antes.

## [2.4.2] - 2026-11-24

Seguridad y correcciones: las claves de `LiteLLMUsageConfig`, `GitHubCopilotUsageConfig` y `AiEndpoint` ya no salen en
`repr()`, la cola de revisión muestra las decisiones de documentos que ya no están y el historial del contexto espera más
por su bloqueo. Sin cambios de API ni de dependencias.

### Security

- **Claves fuera de `repr()`**: `LiteLLMUsageConfig.virtual_key`, `GitHubCopilotUsageConfig.personal_access_token` y
  `AiEndpoint.virtual_key` aparecían en `repr()`/`str()` y podían acabar en logs y trazas; ahora se declaran con
  `repr=False`, como `AiSettings` y `TaskSettings`. `model_dump()` las sigue incluyendo. Un test recorre las clases de
  `__all__` para que ningún campo de credenciales vuelva a mostrarse.

### Fixed

- **Decisiones huérfanas en la cola de revisión**: `review_queue` solo leía `Context.stale_decisions`; las decisiones de
  documentos que ya no están (`orphan_decisions`) no aparecían en ningún sitio. Entran como `stale_decision` con el
  detalle `missing_document` y sin `source_path` (sin motivo nuevo: los consumidores tienen una lista cerrada).
- **Bloqueo del historial del contexto**: `append_context_build` esperaba como mucho 5 s por el bloqueo, y quien lo tiene
  puede estar girando muchas copias una a una; en Windows o en una carpeta de red se agotaba (fallo intermitente en el
  CI). Ahora espera hasta 30 s.

### Documentation

- `dry_run_classify` aplica por defecto las decisiones del proyecto (`decisions=False` si la referencia sale de ellas);
  `doc_organize.context` exige el extra `[context]` también para `detect_document_versions`; `AgentRun.messages` guarda el
  texto sin redactar.

## [2.4.1] - 2026-11-24

Dos correcciones: el progreso final del escaneo llega con sus unidades y el documento que la deduplicación propone
conservar ya no depende del orden del escaneo. Sin cambios de API ni de dependencias.

### Fixed

- **Progreso final del escaneo**: el `ProgressEvent` de la fase `done` de `ScanCommand` llegaba como `processed=0,
  total=None`; ahora cierra con las unidades de la última fase y `processed == total` (`0/0` si no había nada que
  convertir), como al terminar una exportación (`scan/scan_command.py`, `_ProgressTracker`).
- **Canónico estable en la deduplicación**: con la misma `modified_time`, `DeduplicationManager.find_duplicates`
  conservaba el primero según el orden del escaneo, que no es fijo; ahora desempata por la ruta menor, el mismo criterio
  que ya usaba la búsqueda por contenido (`dedup/deduplication.py`, `_build_group`).

## [2.4.0] - 2026-11-24

API pública para lo que doc_organize_web importaba de submódulos: excepciones, modelos del contexto, perfil, manifiesto,
historial y constantes. Versión menor: no hay cambios incompatibles ni dependencias nuevas, y los nombres siguen también
en su módulo.

### Added

- **API pública para doc_organize_web** (opción 2 de la revisión de la API): 31 nombres que la web importaba de
  submódulos pasan a `__all__`, con sus tipos para mypy y los IDE.
    - Excepciones: `AiError`, `AiAuthError`, `AiConnectionError`, `AiConfigurationError`, `UsageSourceError`,
      `UsageSourceAuthError`, `UsageSourceConnectionError`, `ContextNotFoundError`, `TaxonomyManifestError`,
      `TaxonomyTemplateError`.
    - Modelos: `ContextBuildRecord`, `ContextChange`, `UnclassifiedDocument`, `DocumentProperties`,
      `LiteLLMUsageConfig`.
    - Funciones y clases: `read_document_properties`, `LiteLLMUsageClient`, `draft_taxonomy`, `render_prompt_preview`,
      `parse_profile`, `compose_profile`, `compose_profile_text`, `render_taxonomy_manifest_markdown`,
      `save_taxonomy_manifest`, `select_document_sample`, `load_context_history`, `write_context_history_xlsx`.
    - Constantes: `DECISIONS_FILE`, `PROJECT_PROFILE_FILE`, `DEFAULT_DESIGN_LIMITS`, `DEFAULT_REVIEW_LIMITS`.

  Siguen en su módulo. `clean_text` y `clean_keywords` (`doc_organize.utils.text_clean`) **no** pasan a la API
  pública: son limpieza de texto genérica y la web tendrá su propia copia.

## [2.3.0] - 2026-11-24

API pública completa y tipada: los tipos que ya devolvían las funciones públicas pasan a `__all__` y mypy y los IDE
ven el tipo de todos los nombres públicos. La jerarquía de capas la comprueba un test. Versión menor: no hay cambios
incompatibles ni dependencias nuevas. La documentación se ha revisado entera contra el código (ejemplos ejecutados,
`publica.md` con todo `__all__` y páginas con la estructura numerada de su arquetipo).

### Added

- **Tipos de la API pública que faltaban en `__all__`**: `VersionGroup`, `VersionMember`, `AgentStep`, `AgentToolCall`,
  `AxisRulesReport`, `NearMiss`, `AuditFinding`, `LabelConfusion`, `OfflineIssue`, `EmbeddingIndexInfo`, `LlmResult`,
  `legacy_variables` y `REDACTED`. Ya los devolvían funciones públicas (`detect_document_versions`, `AgentRun`,
  `TaxonomyRulesReport`, `TaxonomyAudit`, `EvaluationReport`, `OfflineSiteReport`, `embedding_index_info`, `LlmClient`)
  y la referencia de la API los documentaba.

### Fixed

- **Tipos para mypy y los IDE**: el bloque `TYPE_CHECKING` de `doc_organize/__init__.py` no incluía 36 nombres públicos
  de 2.0 (`LlmClient`, los agentes, la evaluación, el sitio sin conexión…), que llegaban como `Any`. Ahora cubre todo
  `_EXPORTS`, y `tests/unit/test_public_api.py` comprueba que coinciden.

### Changed

- **Jerarquía de capas (regla #6)** comprobada por un test (`test_dependencies_follow_the_level_hierarchy`), con las
  excepciones aceptadas escritas en `architecture.instructions.md`. `security/` pasa a Nivel 1 y `diagnostics.py` a
  Nivel 3. Se bajan de nivel tres piezas compartidas, sin cambiar ningún nombre público: el progreso de las
  exportaciones (`export/_progress.py` → `core/progress.py`), el texto del perfil del proyecto
  (`profile_prompt_text` y `render_profile_sections`, a `ai/profile_text.py`; siguen en `context.project_profile`) y la
  validación de la carpeta reorganizada (a `core/output_folder.py`; sigue en `projects.layout`).
- La referencia de la API ya no documenta funciones internas (`parse_version`, `classify_semantic`, `best_values`,
  `entry_text`, `cosine`, `EmbeddingIndex`, `CREDENTIAL_RULES`).

## [2.2.0] - 2026-11-23

Duplicados por contenido (`ContentDuplicateFinder`) con una tarea de IA propia, `dedup`, y qué modelo contesta en cada
prueba. Versión menor: los parámetros nuevos tienen valores por defecto y los campos nuevos son opcionales. `AiTask` y
`DuplicateReason` tienen valores nuevos (ver «Changed»). `numpy` pasa a ser dependencia directa (ya llegaba con pandas y
Docling).

### Added

- **Duplicados por contenido** (`ContentDuplicateFinder`, `doc_organize.dedup.content`): sobre el Markdown ya
  convertido.
    - **Mismo contenido** (`DuplicateReason.SAME_CONTENT`, sin IA): el mismo texto normalizado en ficheros distintos.
    - **Contenido parecido** (`DuplicateReason.SEMANTIC_CONTENT_MATCH`, opcional): embeddings por bloques. Primero se
      eligen los vecinos de cada documento y después se comparan bloque a bloque en los dos sentidos, de modo que
      también se detecta un documento contenido en otro.
    - Los grupos exigen que todos sus miembros se parezcan entre sí: no forman cadenas A~B~C.
    - Nunca se resuelven solos. Guía: [Duplicados por contenido](docs/guides/duplicados_por_contenido.md).
- **Tarea de IA `dedup`**, independiente de `embed`: su propio modelo y su propia clave
  (`DOC_ORGANIZE_LITELLM_MODEL_DEDUP`, `..._VIRTUAL_KEY_DEDUP`). Sin modelo propio, la búsqueda por contenido parecido
  no se ejecuta. El ejemplo de LiteLLM añade `doc-organize-dedup` con `ollama/bge-m3` y `num_ctx: 8192`.
- `DuplicateGroup.similarity`, `lexical_similarity` (Jaccard de trozos de 5 palabras) y `contained`. Son opcionales
  y solo se rellenan en los grupos por contenido.
- `move_group` y `resolve_duplicates` aceptan `conversions` y `conversion_dir`. En modo `move`, el `.md`, el `.json` y
  las imágenes del descartado se mueven con él a `duplicados/Conversión/`. Nunca se borra nada.
- `exclude_from_context(project_root, groups, roots=...)`: para el modo `copy`, guarda una decisión `exclude` por cada
  documento descartado.
- `LlmClient.embed(texts, task=...)` y `EmbeddingIndex.vectors(..., task=...)`: la tarea de embeddings, `embed` por
  defecto. Nuevo `EmbeddingIndex.matrix()`, que devuelve una matriz `float32` sin pasar por listas de Python.
- `LlmResult.served_model` y `LlmClient.embed_detailed()` (`EmbeddingResult`: vectores, modelo pedido, modelo que
  contestó y dimensión): para que un consumidor diga qué modelo respondió al probarlo.
- `check_environment`:
    - prueba `dedup` cuando tiene modelo propio y avisa si el modelo corta el texto antes de unas 1.500 palabras;
    - `EnvironmentCheck` incluye `model`, `served_model` (el modelo que dice la respuesta que contestó) y `dimension`.

### Changed

- **Nuevos valores en tipos ya existentes**: `AiTask` y `AI_TASKS` incluyen `"dedup"`, y `DuplicateReason` incluye
  `same_content` y `semantic_content_match`. Si tu código recorre todos los valores (`match` o tablas por valor),
  añade los nuevos.
- **Índice de embeddings**: se lee con numpy como una matriz. El formato en disco no cambia y los índices existentes
  siguen valiendo.
- **numpy pasa a ser dependencia directa**. Ya llegaba a través de pandas y Docling.

## [2.1.0] - 2026-11-22

GitHub Copilot queda obsoleto: el uso y el coste de IA se consultan en LiteLLM, que enruta todas las tareas desde la
2.0. Sin cambios de comportamiento ni de dependencias; doc_organize_web 2.1 ya no lo usa.

### Deprecated

- **GitHub Copilot**: `GitHubCopilotUsageClient`, `GitHubCopilotUsageConfig` y `github_copilot_usage_config_from_env()`
  emiten `DeprecationWarning` y se retiran en 3.0; el uso y el coste de IA se consultan en LiteLLM
  (`LiteLLMUsageClient`). `UsageSourceName.GITHUB_COPILOT` también se retira en 3.0. Guía nueva:
  [Hacia 3.0](docs/guides/migracion_3_0.md).

## [2.0.1] - 2026-11-22

Corrección del diagnóstico de GPU, encontrada al desplegar doc_organize_web 2.0.0. Sin cambios en la API ni en las
dependencias.

### Corregido

- `detect_gpu_status` (y la comprobación `gpu` de `check_environment`) daban «Soporte de GPU instalado, sin GPU CUDA
  activa» en cualquier entorno con `torch`, y pedían revisar los drivers NVIDIA. Docling instala siempre `torch`,
  aunque sea la build solo CPU, así que el aviso salía también donde no hay GPU por diseño (p. ej. el contenedor web de
  doc_organize_web). Ahora el soporte de GPU exige un `torch` compilado con CUDA (`torch.version.cuda`); con la build
  solo CPU, `gpu_support_installed` es `False` y el aviso dice «Sin soporte de GPU en este proceso (PyTorch sin CUDA)».

## [2.0.0] - 2026-11-20

Versión MAJOR con ruptura, publicada a la vez que doc_organize_web 2.0.0. La API es la de 2.0.0rc3. El detalle de los
cambios está en las secciones de 2.0.0a1 a 2.0.0rc3, más abajo, y cómo actualizar desde 1.x en
[De 1.x a 2.0](docs/guides/migracion_2_0.md).

**Lo principal de 2.0**:
- Taxonomía por **ejes**, con el manifiesto v2: los ejes que organizan carpetas y los que solo etiquetan.
- Un solo cliente de IA, `LlmClient`, con ajustes por tarea: prompts versionados, caché, `json_schema` y cita
  verificada. Las credenciales se redactan antes de enviar nada.
- Decisiones humanas, cola de revisión y evaluación contra una referencia.
- Versiones de un documento y semántica con embeddings.
- Agentes con topes que solo proponen: diseñador de taxonomía y revisor.
- Sitio sin conexión con `llms.txt`, ZIP reproducible y paquete para IA.

**Medición** (`.ai/sessions/2026-11-17-ai-2.0/MEDICION_M10.md`): frente a 1.6.0 con el mismo modelo, la exactitud de
dominio pasa de 0,23 a 0,247, y de 0,33 a 0,39 en los documentos que van a la IA. La de tipo de material pasa de 0,22
a 0,227. El coste de entrada es 1,64×.

**Preproducción** con datos reales, junto con doc_organize_web
(`.ai/sessions/2026-11-17-ai-2.0/PREPRODUCCION_W9.md`): migraciones, diagnóstico, contexto y las tres entregas
correctos. La puerta del diseñador de taxonomía (M8.2) no se cumplió con los modelos locales; el diseñador se publica
como herramienta de apoyo.

### Documentación

- Guía del LiteLLM Proxy al día con 2.0:
  - alias `doc-organize-<tarea>` para las cinco tareas;
  - sección de modelos locales (Ollama): `num_ctx`, prefijos, plazos y el corte `stopped = "connection"`.
- `deploy/litellm/config.yaml.example` y `.env.example` reescritos para 2.0. Los anteriores usaban las variables de
  1.x, que en 2.0 dan error si tienen valor.
- README, instrucciones compartidas para asistentes de IA y documentos de `.ai/` al día con 2.0.

## [2.0.0rc3] - 2026-11-20

Tercera versión candidata de 2.0.0: corrige una fuga del sitio sin conexión de la rc2 (encontrada por los E2E de
doc_organize_web en W9). Mismas dependencias que la rc2. **Quien entregue sitios sin conexión con la rc1 o la rc2
debe actualizar**: esos ZIP llevan el original y el texto completo de cada documento sin redactar.

### Corregido

- **El sitio sin conexión publicaba el original y el `.json` de la conversión de cada documento sin redactar**
  (encontrado por doc_organize_web en W9): `Reorganizer` los deja junto a cada página y Zensical copia al sitio todo
  lo que no es una página, así que el ZIP de `write_site_zip` los llevaba aunque las páginas estuvieran redactadas.
  Con `offline=True` ya no se publican (`exclude_docs`): solo las páginas, sus imágenes, `llms.txt` y los recursos
  empaquetados. `SiteGenerator.generate(include_originals=)` lo decide a mano; el sitio normal no cambia.

## [2.0.0rc2] - 2026-11-20

Segunda versión candidata de 2.0.0: lo que ha pedido doc_organize_web en W4–W8 al integrar la rc1. Todo es aditivo
salvo la clave de los grupos de versiones, que pasa a ser relativa (ver «Cambiado»). Mismas dependencias que la rc1.

### Añadido

- **Peticiones de la web en W8**: `write_context_documents_xlsx(..., roots=)` escribe las rutas como la clave relativa
  de cada documento (sin rutas absolutas), añade a `Documentos` el grupo de versiones, la versión y si es la vigente, y
  una hoja `Valores` con quién asignó cada valor de cada eje, su confianza y su cita.
  `SiteGenerator.generate(..., work_dir=)` construye el sitio en una carpeta aparte, con una copia de la carpeta
  reorganizada, sin tocar la del proyecto ni su `zensical.toml` ni su sitio. Los problemas de `check_site_offline` ya
  iban relativos al sitio; ahora lo comprueba un test.

- **Peticiones de la web en W7**: progreso por paso de los agentes (`AgentRunner.run(on_step=)`,
  `TaxonomyDesignAgent.propose(on_step=)`, `ReviewAgent.propose(on_step=)`); `ReviewProposal.id` estable y
  `ReviewItem.proposal_id` en los elementos `reviewer_proposal` de la cola; `AxisRulesReport.coverage` se incluye al
  serializar el informe de `check_taxonomy_rules`.

- **Peticiones de la web en W6**: `embedding_index_info(project_root)` (índices de embeddings por modelo: vectores,
  dimensión y tamaño) y `clear_embedding_index(project_root, model=None)`.

- **Peticiones de la web en W5**: `dry_run_classify(..., baseline=contexto_actual)` devuelve en `changes` qué
  documentos cambian de valor y en qué eje (`DocumentChange`); `ReviewItem.source_sha256` (la huella del original en
  cada elemento de la cola); `document_keys` y `common_root` exportados en `doc_organize`, con la explicación de qué
  raíz pasar para que las claves de decisiones, referencia y cola no cambien con el corpus.

- `check_environment` comprueba también modelos de embeddings: `AiEndpoint(kind="embedding")` pide un vector a
  `/embeddings` y da su dimensión; con variables de entorno, `embed` se comprueba si tiene modelo propio (como `agent`).
  Petición de doc_organize_web (W4).

### Cambiado

- La clave de un grupo de versiones (`DocumentVersionGroup.key`, `DomainDocument.version_group`) es relativa a la raíz
  de escaneo (`calidad/manual.docx`), como las claves de los documentos, en vez de llevar la ruta absoluta de la
  carpeta: estable entre equipos y contenedores. Los contextos ya construidos la cambian al reconstruir.

## [2.0.0rc1] - 2026-11-19

Primera versión candidata de 2.0.0: hitos M8 (agentes), M9 (sitio sin conexión y paquete para IA) y M10 (guía de
migración, matriz de combinaciones, peticiones de la web y medición final). La API no debería cambiar hasta 2.0.0.
Medición final contra la línea base de 1.6.0 con el mismo modelo (`qwen2.5-coder:14b`, CALIDAD_VD, 150 documentos
etiquetados): exactitud de dominio 0,23 → 0,247 (en los documentos que van a la IA, 0,33 → 0,39) y de tipo de material
0,22 → 0,227; 38 de 38 documentos clasificados por la IA sin fallos; coste de entrada 1,64× (referencia 1,5×, aceptado
como en M5). **Puerta del diseñador de la taxonomía (M8.2) no cumplida**: con los modelos locales disponibles su
propuesta no mejora a la vez cobertura y conflictos de la plantilla original en todos los ejes; se publica como
herramienta de apoyo (la propuesta la revisa una persona y conserva el mejor borrador comprobado), por decisión del
mantenedor. Nueva dependencia empaquetada: Mermaid 12.2.0 e `iframe-worker` 1.0.4 (MIT) para el sitio sin conexión;
la rueda pasa a unos 2 MB.

### Añadido

- **Peticiones de la web en W3 (M10)**: sin manifiesto (dominios descubiertos o catálogo propio), el valor que asigna la
  IA en el eje `domains` guarda también su **cita** y si se verificó, con la confianza limitada por debajo del umbral
  si no aparece (D10), como con manifiesto; así llega a la cola de revisión. `compose_profile_text(template,
  project_text)`: el perfil compuesto (D11) a partir del texto de `profile.md` que se está editando, para la vista
  previa sin guardar.

- **Guía «De 1.x a 2.0» completa (M10)**: pasos para actualizar, todo lo que se retira y su sustituto, lo que cambia
  de comportamiento sin cambiar la API (citas verificadas, extracto y perfil, caché de IA, redacción por defecto,
  decisiones, historial) y un índice de lo nuevo, que es todo opcional.
- **Matriz de combinaciones (M10, U7)**: tests con invariantes (valores del catálogo, un valor en los ejes que
  organizan, la carpeta es el valor del dominio) sin IA, con `ai_scope="unclassified"` y con `missing_axes` +
  semántica + decisiones + `versions="current_only"` a la vez (los cuatro mecanismos en una construcción), seguida del
  sitio sin conexión con `llms.txt`, el paquete para IA y una reconstrucción sin ninguna llamada.

- **Ajustes por tarea (M10, peticiones de la web)**: `TaskSettings.timeout_s`, `retries` y `max_documents`
  (`AiSettings.timeout_for`, `retries_for`, `max_documents_for`). El tope de documentos de la tarea se combina con
  `build(ai_max_documents=)` (manda el menor), así que clasificar y describir pueden tener presupuestos distintos.
  `default_model_alias(task)`: el alias por defecto de cada tarea (`doc-organize-<tarea>`).
- **Paquete para IA (M9, F7)**: `write_ai_context_bundle(destination, project, context, *, include_text=True,
  current_only=True, redact=True, max_file_chars=None, max_full_chars=None)` escribe un ZIP para subir a un chat o
  agente: `llms.txt` (llmstxt.org), `documentos/…/*.md` con front matter (título, dominio, tipo, ejes, versión, ruta
  relativa del original, huella, quién clasificó), `context.json` reducido sin rutas absolutas y, con tope,
  `llms-full.txt`. Redactado y solo vigentes por defecto; reproducible, en *streaming*, con progreso y cancelación.
  `AiBundleStats`. Puerta de M9: ningún valor redactado llega al paquete.
- `SiteGenerator.generate(llms_txt=True)`: el mismo `llms.txt` en la raíz del sitio, con enlaces a sus páginas;
  `render_llms_txt` para cualquier destino.

- **Sitio sin conexión (M9, F3)**: `SiteGenerator.generate(offline=True)` construye un sitio para abrirse desde el disco
  y sin nada de terceros: plugin `offline` de Zensical (enlaces a ficheros, búsqueda en `search.js`), Mermaid
  `12.2.0` y el shim `iframe-worker` `1.0.4` empaquetados (MIT, en `context/site_assets/`), y siempre la
  neutralización de las páginas de los documentos. `SiteResult.offline`, `neutralized` y `neutralized_counts`.
- **`neutralize_untrusted_markdown(text)` (D6 a)**: HTML escapado fuera del código (comentarios conservados), enlaces
  `javascript:`/`vbscript:`/`data:` a texto (también disfrazados con entidades o espacios), imágenes remotas y por
  referencia a enlaces y listas de atributos con `on*`, `href`, `src` o `style` escapadas; idempotente.
  `NeutralizeResult` con recuentos por tipo.
- **`check_site_offline(site_dir)`**: ningún recurso de terceros en las páginas, enlaces internos a ficheros que
  existen, índice de búsqueda en JavaScript y nada activo (`javascript:`, `on*`); `OfflineSiteReport.ok` y
  `problems()`. Las URLs de terceros del JavaScript del tema (bajo demanda) se listan aparte, como información.
- **`write_site_zip(destination, site_dir, *, project_name=)` (M9, F3)**: ZIP reproducible del sitio sin conexión
  (orden, fecha y permisos fijos: el mismo `site/` da el mismo SHA-256, también entre dos construcciones del mismo
  contexto) con `sitio/`, `start_server.py` (servidor local solo en `127.0.0.1`) y `VER_SITIO.md`; en *streaming*, con
  progreso y cancelación. Rechaza un sitio que no pase `check_site_offline` (`OfflineSiteError` con `problems`).
  `SiteZipResult` con `sha256`.
- Test de aceptación de D6 con un build real: un documento con `<script>`, `<img onerror>`, `<iframe>`, `javascript:`,
  `{onclick=…}` y una imagen remota no deja nada activo ni en el HTML ni en el índice de búsqueda.

- **Agentes (M8, G5)**: `AgentRunner(llm, tools, *, limits=, answer_schema=, parse_answer=)` ejecuta un agente con
  herramientas sobre la tarea `agent`. Solo ejecuta las `AgentTool` que se le dan (un nombre desconocido o unos
  argumentos que no son JSON vuelven al modelo como error); topes de pasos, tokens acumulados, herramientas y tamaño de
  cada resultado (`AgentLimits`); cancelación con el `CancelToken` de `build` (también desde otro hilo); respuesta estructurada con la
  herramienta `finish` y un reintento si no cumple el esquema. Al llegar a un tope o cancelar, para con
  `AgentRun.stop_reason` sin lanzar. Los resultados de las herramientas se redactan como el resto de lo que sale.

- **Diseñador de la taxonomía (M8, G5)**: `TaxonomyDesignAgent(llm).propose(documents, *, base=, instructions=)` mejora
  un manifiesto (o diseña uno) editando un borrador en memoria con cambios pequeños (`edit_draft`, `undo_edit`,
  `restore_best`, `set_draft`) que se comprueban con las reglas contra todos los documentos, tras explorarlos (`overview`,
  `search_documents`, `read_document`). Herramientas sin escritura y sin IA dentro. La propuesta
  (`TaxonomyDesignProposal`) conserva los ejes, el título y el perfil del de partida, trae el informe por reglas de las
  dos y nunca se guarda sola; `best` guarda el mejor borrador comprobado que mejoraba el de partida, aunque el agente
  terminara con otro. Prompt `taxonomy_agent` de la tarea `agent`.
- **Revisor de la clasificación (M8, G6)**: `ReviewAgent(llm).propose(context, *, corpus=, max_items=20)` recorre la
  cola de revisión y propone una decisión por documento (`ReviewProposal`: `confirm`, `set_axis`, `exclude` o
  `set_current_version`, con justificación y cita), validada contra el catálogo; nunca la aplica (D14):
  `ReviewProposal.to_decision(author=)` y `ClassificationDecisionStore.add` si una persona la acepta.
  `review_queue(context, proposals=)` añade las propuestas a la cola con el motivo `reviewer_proposal`. Prompt
  `review_agent` de la tarea `agent`.
- **Auditor de la taxonomía (M8, G6)**: `audit_taxonomy(context)`, sin IA: estadísticas por eje (valores, quién
  clasificó, confianza baja, citas sin verificar) y propuestas (`empty_entry`, `dominant_entry`, `rules_ai_confusion`,
  `low_confidence`, `unverified_evidence`, `unclassified`); `TaxonomyAudit.to_markdown()`.
- **Comprobación por reglas (M8)**: `check_taxonomy_rules(manifest, RulesCorpus)` da por eje la cobertura, los
  conflictos (las dos mejores entradas a menos de 0,1 en un eje de un valor), las entradas vacías, los términos
  compartidos, las palabras clave que no aparecen en ningún documento y, de algunos documentos, los términos que
  encajan en cada entrada empatada (`conflict_terms`) y la entrada que más se acercó al umbral (`near_misses`), igual
  que la fase de reglas de `build` y sin guardar nada; `TaxonomyRulesReport.improves_on(base)`.
- `AgentRunner` reconoce las llamadas a herramientas que algunos modelos locales escriben como JSON en el texto (solo
  si todas son de herramientas que existen; `AgentStep.calls_in_text`).
- `AgentRunner`: una llamada idéntica a la anterior a una herramienta `idempotent` (por defecto) no se ejecuta y vuelve
  como error (bucles de modelos pequeños); con `answer_schema`, aviso al modelo dos pasos antes del tope para que
  responda con `finish`.
- `AgentLimits.keep_tool_results`: reenvía enteros solo los últimos resultados de herramientas (los anteriores, un
  aviso), para que cada llamada no crezca sin límite; `AgentRun.messages` los guarda enteros. La guía de agentes avisa
  de que Ollama recorta por defecto el contexto a 4096 tokens sin error (subir `num_ctx`).
- `PromptRegistry.get(task, name=None)`: una tarea puede tener varios prompts con nombre (los agentes).
- `catalog_scores` y `score_candidates` de los clasificadores por reglas, y `AxisRuleScorer.scores`: todas las
  puntuaciones, no solo la mejor (el resultado de la clasificación no cambia).

### Cambiado

- La CSP en `<meta>` del sitio sin conexión (D6 b) **no se incluye**: el tema necesita `'unsafe-inline'` y no se ha
  podido comprobar en los tres navegadores con `file://`; la protección es la neutralización.
- La rueda pesa unos 1,5 MB más por Mermaid empaquetado (solo se copia al sitio con `offline=True`).

- `LlmClient.complete_with_tools` envía `max_tokens` como `complete_json`; la tarea `agent` tiene 4096 por defecto
  (`DEFAULT_MAX_TOKENS`).

## [2.0.0a2] - 2026-11-19

Segunda prerrelease de 2.0.0, desde `feature/2.0`: hito M7 (versiones de un documento y embeddings). La API puede
cambiar hasta la 2.0.0. Mismas dependencias que 2.0.0a1: los embeddings se guardan con el módulo `array` (sin numpy)
y la sub-fase semántica es opcional (`semantic=False` por defecto). Puertas de M7: ningún falso positivo de versiones
en los 213 nombres de CALIDAD_VD y ejemplos de la IA sin fugas (ni el propio documento, ni sus duplicados, ni la
referencia al evaluar). La sub-fase semántica está probada con embeddings simulados; falta medirla con un modelo de
embeddings real.

### Añadido

- **Versiones de un documento (M7, F5)**: `detect_document_versions(source_paths, *, across_extensions=False)` agrupa
  las versiones de un mismo documento solo por marcadores explícitos en el nombre (`v1.2`, `ver 3`, `rev2`,
  `versión 1.4`, `ed. 2`; las fechas y los números con forma de año no cuentan), en la misma carpeta, con la misma
  extensión y el resto del nombre idéntico; la vigente propuesta es la versión más alta. `ContextBuilder.build(versions=
  "all" | "mark" | "current_only")`: `mark` añade `version`, `version_group` e `is_current` a cada documento;
  `current_only` deja las antiguas en `Context.superseded_documents`. `Context.version_groups`
  (`DocumentVersionGroup`) y `versions_mode`. Decisión `set_current_version` (también sin manifiesto; `not_versioned`
  si el documento no tiene grupo) y motivo `unconfirmed_version` en la cola de revisión. En CALIDAD_VD: un grupo y
  ningún falso positivo en 213 nombres.

- **Clasificación semántica (M7, G4)**: `EmbeddingIndex` (vectores en `<raíz>/.doc_organize/embeddings/`, `array` sin
  numpy, clave por modelo, redacción y texto) y `ContextBuilder.build(semantic=False, semantic_threshold=0.75)`: con
  `semantic=True`, tras las reglas y las decisiones y antes de la IA, rellena los ejes vacíos comparando el extracto de
  cada documento con «nombre, descripción y palabras clave» de cada valor (en un eje de un valor, solo si le saca 0,03
  al segundo); `classified_by="semantic"`. `AiStats.semantic` y `semantic_classification`. Un fallo del modelo de
  embeddings no para la construcción.
- **Ejemplos y preselección para la IA (M7, G4)**: con `semantic=True`, cada documento que va a la IA recibe los
  `ai_examples` (3) documentos más parecidos ya clasificados con fiabilidad (decisión de una persona o confianza ≥ 0,9
  en un eje que organiza), en el mensaje `user` (prompt `classify` versión 4: el prefijo `system` no cambia); nunca el
  propio documento, sus duplicados (mismo `source_sha256`) ni `example_exclusions` (`dry_run_classify` excluye la
  referencia sola, B16). En ejes de más de 25 valores, al modelo solo van los 15 más parecidos.
  `classification_request(..., examples=)`.

### Cambiado

- El historial del contexto distingue los documentos que salen por ser una versión antigua (`superseded`) o porque los
  excluyó una persona (`excluded`) de los que desaparecen (`removed`); el Excel del historial los rotula aparte.

## [2.0.0a1] - 2026-11-19

Primera prerrelease de 2.0.0 (plan único de 2.0.0, `.ai/sessions/2026-11-17-ai-2.0/PLAN.md`), desde la rama
`feature/2.0`: hitos M1 a M6 (taxonomía por ejes, rendimiento, redacción de credenciales, cliente único de IA y caché,
clasificación con catálogo descrito, perfil, extracto y cita verificada, evaluación, decisiones de personas, cola de
revisión y clasificación de prueba). MAJOR con ruptura; la API puede cambiar hasta la 2.0.0. La guía de migración
completa llega con la versión. Mismas dependencias que 1.7.1.

Medida contra la línea base (M0, CALIDAD_VD): ningún eje empeora, el dominio sube 2 puntos (0,233 → 0,253; en los
documentos que clasifica la IA, 0,333 → 0,435) y el coste por documento enviado a la IA es 1,62× en tokens de entrada
y 1,70× en total (`.ai/sessions/2026-11-17-ai-2.0/MEDICION_M5.md`).

### Cambiado (ruptura)

- **Taxonomía por ejes (M1, A1)**: `TaxonomyManifest` es una lista de ejes (`axes: list[TaxonomyAxis]`, `schema: 2`).
  El dominio es el eje con `organizes: folder` y el tipo de material el de `organizes: subfolder` (exactamente uno de
  cada); los demás ejes (marcos normativos, sistema de gestión...) solo etiquetan. Se retiran
  `TaxonomyManifest.domains`/`material_types` (usar `manifest.folder_axis.entries`/`manifest.subfolder_axis.entries`)
  y `TaxonomyCatalogEntry` (ahora `TaxonomyEntry`, con `examples`). `render_taxonomy_template` y
  `render_taxonomy_manifest_markdown` escriben el formato 2.0.
- Límites del manifiesto con mensaje claro: 10 ejes, 150 entradas por eje, descripciones de 500 caracteres, claves
  `^[a-z][a-z0-9_]{0,40}$`.

### Añadido

- `migrate_manifest_v1(text)`: reescribe un manifiesto o plantilla de 1.x en formato 2.0 conservando el cuerpo, los
  campos extra de las entradas y las claves que no se usan. `domains` y `material_types` pasan a ejes organizadores,
  el bloque `facets:` y las claves de nivel superior con una lista de entradas `{slug, name}` (formato implícito, como
  la plantilla de normas y gobernanza) pasan a ejes de varios valores.
- `inspect_taxonomy_front_matter(text) -> TaxonomyFrontMatterReport` (`axes`, `implicit_axes`, `ignored_keys`,
  `legacy_format`): para avisar al autor de qué se leerá y qué se ignora.
- `TaxonomyManifestDraftResult.to_manifest()`.
- **Clasificación por ejes (M1, A2 y A3)**: cada `DomainDocument` lleva `classification: DocumentClassification`, con
  una lista de `AxisValue` (`slug`, `name`, `confidence`, `classified_by`: `rules`, `semantic`, `ai` o `human`) por cada
  eje del manifiesto; lista vacía = evaluado sin valor (en un eje organizador, «Sin Clasificar»). Los ejes que solo
  etiquetan se clasifican por reglas con `AxisRuleScorer`, en el título y los primeros 6000 caracteres del texto:
  palabra o frase completa sin acentos ni mayúsculas, sin los
  términos que comparten varias entradas, y confianza por términos distintos encontrados (1 → 0,6; 2 → 0,8; 3+ → 1,0);
  como mucho 5 valores en un eje `multiple` y el mejor en los demás; `threshold` propio del eje y `rules: false`. Los
  ejes organizadores siguen con las reglas de 1.x. La Sub-fase B marca con `ai` solo el eje que decide.
- `context.json` v2: `Context.schema_version = 2` y `Context.taxonomy_axes` (los ejes usados, sin `keywords` ni
  `examples`; sin manifiesto, el eje `domains`). `index.json` no escribe `evidence`/`evidence_verified` cuando no hay
  cita.

- **Salidas por ejes (M1, A4)**: el sitio tiene una página `eje-<clave>.md` por cada eje que solo etiqueta (tabla de
  valores con su recuento y enlaces a los documentos de cada valor), en el `nav` («Ejes de clasificación») y en
  `index.md`. `write_context_documents_xlsx(destination, context)` (D4): hoja `Documentos` con una columna por eje y
  hoja `Ejes` con los recuentos por valor, con la misma protección contra fórmulas, progreso y cancelación que las demás
  exportaciones.

- **Rendimiento de la construcción (M2, B)**: sin IA, cada `.json` de conversión se lee una sola vez (clasificación,
  ejes, idioma y propuesta de los sin clasificar), con `properties_concurrency` lecturas a la vez; con 213 documentos y
  20 ms por lectura, de 13,1 s a 3,5 s. `ContextBuilder(ai_concurrency=1)`: llamadas a la IA a la vez en la Sub-fase B
  y el enriquecimiento, con los resultados aplicados en el orden de los documentos (mismo contexto con 1 y con 4); el
  presupuesto se reserva al despachar y nunca se supera.

- **Reintento ante 429/503 (M2, D5)**: todas las `*Config` de `doc_organize.ai` tienen `rate_limit_retries` (por
  defecto 3) y `max_retry_wait_s` (60 s). Ante una respuesta 429 o 503 el cliente espera lo que pida `Retry-After`
  (segundos o fecha HTTP) o la espera creciente de `retry_backoff_s`, con tope, y la espera es compartida por todas sus
  llamadas en vuelo. **Cambio de comportamiento**: en 1.x un 429 fallaba en el acto; `rate_limit_retries=0` lo
  mantiene.

- **Frescura del contexto (M2, F4)**: `ConversionResult.source_sha256` (el consumidor pasa `CacheEntry.sha256_hash`),
  que el builder guarda en `DomainDocument.source_sha256` y `UnclassifiedDocument.source_sha256`.
  `check_context_freshness(project, context, cache_entries, *, site_dir=None, scanned_at=None) -> FreshnessReport`
  (`changed`, `added`, `removed`, `unknown`, `stale_site`, `scanned_at`, `up_to_date`), sin leer originales ni `.json`.

- **Diagnóstico del entorno (M3, F2)**: `check_environment(*, check_ai=False, ai_endpoints=None, artifacts_path=None,
  build_site=True) -> EnvironmentReport` comprueba Python, docling y sus modelos, los extras (`export`, `site` con un
  build de prueba y el rango probado de Zensical, `ocr-gpu`, `av`) y LibreOffice; con `check_ai=True`, que cada modelo de
  IA configurado responde y si admite `json_schema` estricto, con texto sintético. Sin rutas ni claves en el informe.
- **Puerta de la redacción (M3, F1)**: test de extremo a extremo de que el valor de una credencial del texto no sale
  hacia la IA ni aparece en `context.json`, los `index.json`, `unclassified.json`, el historial, los logs ni el Excel.

- **Cliente único de IA (M4, G1, primer paso)**: `doc_organize.ai.LlmClient(AiSettings)` con `complete_json`,
  `complete_with_tools` y `embed`; modelo y clave por tarea (`classify`, `enrich`, `taxonomy_design`, `agent`, `embed`;
  `TaskSettings`); redacción de credenciales en el único punto de salida; `json_schema` estricto con caída una vez a
  `json_object` y validación siempre; `metadata.tags`. `settings_from_env()` lee `DOC_ORGANIZE_LITELLM_BASE_URL`,
  `_VIRTUAL_KEY`, `_MODEL_<TAREA>` y `_VIRTUAL_KEY_<TAREA>`, y lanza `AiConfigurationError` con la equivalencia si
  encuentra variables de 1.x. `PromptRegistry`: prompts empaquetados por tarea (`ai/prompts/<tarea>.md`, con `id` y
  `version`), sustituibles en `<raíz>/.doc_organize/prompts/`, y `PromptProvenance`. Excepciones `AiError`,
  `AiAuthError`, `AiConnectionError`, `AiResponseError` y `AiConfigurationError`.
- **Servicios por tarea y builder sobre el cliente único (M4, segundo paso)**: `classify_document`, `enrich_document`
  y `draft_taxonomy` (`doc_organize.ai`). `ContextBuilder.build(project, documents, *, ..., llm=None, ai_scope="off",
  enrich=False, prompts=None, ...)`: todo tras `documents` solo por nombre. `Context.ai_stats` (alcance, recuentos y
  tokens por fase) y `Context.ai_provenance` (prompt y modelo por tarea; `context.model_for_task(...)`). La redacción la
  hace `LlmClient` (`AiSettings.redact_credentials`); lo redactado se anota por documento aunque la llamada falle.
  `check_environment(check_ai=True)` comprueba las tareas de `settings_from_env()` e informa de las variables de 1.x.
  Guía nueva: [De 1.x a 2.0](docs/guides/migracion_2_0.md).
- **Caché de resultados de IA (M4, tercer paso)**: `AiResultCache` en `<raíz>/.doc_organize/ai_cache/`, con la huella
  de lo que se enviaría (tarea, modelo, mensajes redactados, esquema y redacción). `ContextBuilder.build(ai_cache=True)`
  por defecto: **reconstruir sin cambios no llama al modelo**; lo resuelto con la caché cuenta en
  `AiPhaseStats.cached`, no en `sent`, y no consume `ai_max_documents`. `LlmResult.cached`, `LlmClient.cache_key_for`,
  `TaskRequest` (`classification_request`, `enrichment_request`) y `prune_ai_cache(project_root, max_age_days=90)`.

- **Lo que recibe el modelo (M5, G2, primer paso)**: `read_conversion_document` (`.json` completo, con los títulos de
  sección de cada fragmento y la huella del original); `build_document_excerpt` (extracto de hasta 4500 caracteres:
  título, carpeta de dos niveles, metadatos, esquema de títulos, comienzo con texto de verdad y fragmentos con términos del
  catálogo; `EXCERPT_VERSION`); `ProjectProfile` y `TaxonomyManifest.profile`, leído de las secciones `## Contexto del
  proyecto`, `## Reglas de desempate`, `## Glosario` y `## Ejemplos` del cuerpo, con el de
  `<raíz>/.doc_organize/profile.md` añadido detrás (`compose_profile`, D11).
- **Clasificación con IA de 2.0 (M5, G1.4 y G2)**: el prompt `classify` (versión 3) envía el catálogo con nombres y
  descripciones (`render_catalog`), el perfil del proyecto y el extracto del documento entre `<<<DOCUMENTO` y
  `DOCUMENTO>>>`. La respuesta es, por eje, una lista `values` de `{value, confidence, evidence}` (uno como mucho, o 5
  en un eje múltiple); la cita (de 3 a 15 palabras copiadas tal cual) se comprueba contra lo enviado, trozo a trozo si
  lleva puntos suspensivos, y, si no aparece, la confianza queda por debajo del umbral del eje (D10). `AxisRequest` pasa a llevar `AxisOption` (`from_axis`, `from_slugs`), `AxisAnswer.choices` con
  `AxisChoice` (`evidence`, `evidence_verified`), `classify_document(..., profile=)`, `render_prompt_preview(manifest)`
  (los mensajes, sin llamar a nadie) y `ContextBuilder.build(profile=)`.
- `ai_scope="missing_axes"`: la IA clasifica también los documentos con algún eje que solo etiqueta vacío (incluidos los
  de `rules: false`), con una llamada por documento y solo los ejes que le faltan. La IA solo rellena ejes vacíos; los
  valores de los ejes que etiquetan pasan por su umbral. `AxisValue.evidence`/`evidence_verified` guardan la cita.
- **Enriquecimiento y borrador sobre la entrada nueva (M5)**: `enrich` (prompt versión 2) describe a partir del extracto
  del documento (hasta `MAX_CONTENT_CHARS`, 4000, como en 1.x) entre delimitadores, con el perfil del proyecto
  (`enrich_document(..., profile=)`). `taxonomy_design` (versión 2) pide descripciones que digan qué entra en cada
  entrada y qué no, y un **perfil inicial** (`TaxonomyManifestDraftResult.profile`: contexto, reglas de desempate y
  glosario); `to_manifest()` lo lleva al manifiesto y `render_taxonomy_manifest_markdown` lo escribe en las secciones
  que se vuelven a leer al cargarlo.
- `TaskSettings.max_tokens` y `AiSettings.max_tokens_for(task)`: tope de tokens de la respuesta por tarea
  (`DEFAULT_MAX_TOKENS`: 1024 en `classify`, 512 en `enrich`, 4096 en `taxonomy_design`), que se envía como
  `max_tokens`. Medido en CALIDAD_VD (M5): la respuesta media de `classify` pasa de 519 a 284 tokens y la máxima de 4964
  a 693.
- **Evaluación contra una referencia (M6, G3)**: `evaluate_classification(context, gold) -> EvaluationReport`, con
  exactitud, cobertura, precisión y *recall* por eje, exactitud según quién clasificó y confusiones más frecuentes
  (`to_markdown()`); `load_gold_xlsx` lee la hoja de la línea base (`dominio_ok`, `tipo_ok`, o las columnas que se
  indiquen; `ninguno` = eje vacío correcto), `GoldStandard`/`GoldLabel` para construirla a mano. Los documentos se
  identifican por su ruta relativa a la raíz de escaneo (`document_key`, `document_keys`).
- **Clasificación de prueba (M6, G3)**: `dry_run_classify(project, documents, *, gold=None, only_gold=True, ...)`
  construye el contexto sin guardarlo (`ContextBuilder.build(persist=False)`), sin caché de IA por defecto y, con una
  referencia, solo con sus documentos; devuelve `DryRunResult` (`context`, `evaluation`, `documents`) para comparar
  reglas, prompts, perfiles o modelos.
- **Decisiones de personas (M6, F6)**: `ClassificationDecision` (`confirm`, `set_axis`, `exclude`, con autor, fecha,
  motivo y huella del original) y `ClassificationDecisionStore` (`<raíz>/.doc_organize/decisions.json`, escritura atómica
  y bloqueo; una decisión nueva sustituye a la que decidía lo mismo, que pasa al historial; `revoke`).
  `ContextBuilder.build(decisions=True, scan_roots=None)` las aplica tras las reglas y antes de la IA, con manifiesto:
  lo decidido queda con `classified_by="human"` y la IA no lo pregunta. `Context.decisions_applied`,
  `stale_decisions` (original cambiado, eje o valor fuera del catálogo, sin manifiesto), `orphan_decisions` (documento
  ausente) y `excluded_documents`. `gold_from_decisions` convierte las decisiones en una referencia para la evaluación.
- **Cola de revisión (M6, F6)**: `review_queue(context, *, roots=None) -> list[ReviewItem]`, lo que una persona debería
  mirar y por qué, por prioridad: decisiones desfasadas, sin clasificar, discrepancia reglas/IA en el dominio, cita de
  la IA no verificada y confianza por debajo del umbral del eje. Lo decidido por una persona no vuelve a la cola.

### Retirado (ruptura)

- `DomainClassificationClient`, `TaxonomyClassificationClient`, `DocumentEnrichmentClient`,
  `TaxonomyManifestDraftClient`, sus `LiteLLM*Config`, sus `*_config_from_env()` y sus excepciones; `DomainClassificationResult`
  y `TaxonomyClassificationResult`. Las variables `DOC_ORGANIZE_LITELLM_<CLIENTE>_*` ya no se leen (su presencia da error
  con la equivalente, D15).
- `ContextBuilder.build(ai_classification_enabled=, ai_classification_client=, taxonomy_classification_client=,
  ai_enrichment_enabled=, ai_enrichment_client=, on_ai_progress=)` y `ContextBuilder(ai_redact_credentials=)`.
- `Context.ai_classification_enabled`, `ai_classification_model`, `ai_enrichment_model`, `ai_classification_stopped`,
  `ai_documents_*` y `ai_enrichment_*` (pasan a `ai_stats` y `ai_provenance`; un `context.json` de 1.x se migra al leerlo).

### Compatibilidad

- Los manifiestos y plantillas de 1.x se siguen leyendo (se migran en memoria); `save_taxonomy_manifest` guarda el
  texto tal cual. Un `context.json` de 1.x se migra al leerlo: `taxonomy_axes` y la clasificación de los ejes
  organizadores salen del dominio y del tipo de material de cada documento (quién decidió cada eje es una aproximación
  en los contextos de 1.x, que solo guardaban `classified_by` por documento). `material_type`, `classified_by` y el
  dominio de cada documento se siguen guardando como en 1.x. Las plantillas empaquetadas están en formato 2.0. Sin IA, la clasificación de dominio y tipo de
  material es la de 1.7 (comprobado con el corpus de los tests y con CALIDAD_VD).

## [1.7.1] - 2026-11-18

El sitio del contexto deja de crecer con el cuadrado del número de documentos. Sin cambios en la API ni dependencias
nuevas.

### Corregido

- **El sitio del contexto ya no crece con el cuadrado del número de documentos**: cada página llevaba el `nav` entero
  (todos los documentos de todos los dominios). La configuración generada activa `navigation.prune` del tema, que pinta
  en cada página solo la sección abierta. Medido con Zensical 0.1.1 (spike de M0): 2600 documentos en 20 dominios pasan
  de **1960 MB a 173 MB** (de 744 KB a 57 KB por página) y el build es algo más rápido. No añade JavaScript ni cambia
  rutas ni enlaces; se aplica al reconstruir el contexto o el sitio.

## [1.7.0] - 2026-11-18

Redacción de credenciales (F1 del plan de 2.0.0, M3b): el texto que sale hacia la IA y lo que se publica en el sitio
llevan `«REDACTADO»` en lugar de contraseñas, tokens y claves. Activada por defecto. Sin dependencias nuevas.

### Añadido

- `doc_organize.security` con `redact_credentials(text) -> RedactionResult` y `scan_credentials(text) -> list[CredentialFinding]`
  (también en `doc_organize`): funciones puras, adaptadas de `doc_ia/scripts/redact_credentials.py`. Sustituyen solo el
  **valor** (la clave se conserva), son idempotentes y los hallazgos dan línea y regla, nunca el valor. Reglas: clave
  privada PEM, `client_secret`, contraseña, `token`/`api_key`/`secret`, credenciales en URL, JWT, claves de AWS, tokens
  de GitHub y claves `sk-…`.
- `ContextBuilder(ai_redact_credentials=True)`: título y texto redactados antes de la Sub-fase B y del enriquecimiento;
  `Context.ai_redact_credentials` y `Context.credential_findings` (`DocumentCredentialFindings`: documento y recuento por regla).
- `LiteLLMTaxonomyManifestDraftConfig.redact_credentials` (`True`): la muestra del borrador de manifiesto sale redactada.
- `SiteGenerator.generate(redact_credentials=True)` y `SiteResult.credentials_redacted`: las páginas de la carpeta
  reorganizada y los títulos del `nav` se redactan antes de publicar el sitio.

### Cambiado

- **Lo que se envía a la IA cambia**: con los valores por defecto, las credenciales llegan como `«REDACTADO»`. Para
  el comportamiento de 1.6.0, `ai_redact_credentials=False` / `redact_credentials=False`.
- La carpeta reorganizada (la que publica el sitio) queda con las credenciales redactadas; `Conversión/` y los
  originales no cambian.

## [1.6.0] - 2026-11-16

Más información sobre los documentos y un historial del contexto que aguanta proyectos grandes y varios procesos. Los
documentos sin clasificar traen ahora su motivo, título, autor, descripción, palabras clave e idioma; la lista de la
caché se puede ordenar y filtrar por tipo, fecha de creación y propietario; las propiedades de los originales se leen
en paralelo (unas 3 veces más rápido en una carpeta de red); el historial del contexto gira a los 5 MB y ya no pierde
líneas cuando escriben varios procesos a la vez; y `created_at` deja de cambiar en cada reconstrucción. Sin cambios
incompatibles en la API ni dependencias nuevas; `cache.db` no se migra. Detalle en [Contexto](docs/api/context.md) y
[Caché](docs/api/cache.md).

### Añadido

- **Giro del historial del contexto**: `CONTEXT_HISTORY.jsonl` ya no crece sin límite. Antes de añadir una construcción,
  si pasaría de 5 MB, el fichero pasa a `CONTEXT_HISTORY.1.jsonl` (y la `.1` a `.2`…); se conservan 4 copias.
  Configurable con `ContextHistoryPolicy(max_bytes=, backups=)` en `doc_organize.context` y
  `ContextBuilder(history_policy=)`; `backups=0` mantiene el comportamiento de 1.5.0.
- `list_context_builds(path, *, include_rotated=True)` y `load_context_history` leen también las copias giradas (sin
  repetirlas si se pasan explícitamente). `ProjectLayout.context_history_files()` y las funciones
  `context_history_files`/`rotated_context_history_path` de `doc_organize.projects.layout` listan y nombran los ficheros.
- **Ordenar y filtrar la caché por los metadatos de 1.5.0** (G43, petición de doc_organize_web): `CacheOrderBy` admite
  `"mime_type"`, `"created_time"` y `"owner_name"` (este, sin distinguir mayúsculas), con el mismo contrato que G40
  (empate por ruta, `NULL` al final). `count_entries` y `load_cache_page` ganan `mime_type: str | Sequence[str] | None`
  (igualdad exacta, uno o varios tipos). Nuevo `CacheManager.list_mime_types(...)`: tipos presentes con su recuento,
  para el desplegable del filtro. Con 100 000 entradas, una página tarda ≤ 151 ms; sin índices nuevos ni migración.
- **Propiedades de los originales leídas en paralelo** (G44, medición de doc_organize_web en un NAS por SMB):
  `ContextBuilder` lee el autor, la descripción y las palabras clave de 4 originales a la vez
  (`ContextBuilder(properties_concurrency=)`; `1` = una detrás de otra, como en 1.5.0). En red pasa de 88 a 28 ms por
  documento: unos 2,5 minutos menos por construcción con 2600 documentos. `read_document_properties` se puede llamar
  desde varios hilos: PDFium no lo admite, así que los bytes del PDF se leen en paralelo y solo el análisis va bajo un
  cerrojo (un PDF de más de 16 MB se abre por ruta). El cerrojo es el de Docling (`docling.utils.locks.pypdfium2_lock`):
  construir el contexto mientras se convierte en el mismo proceso tampoco llama a PDFium dos veces a la vez.
- **Metadatos de los documentos sin clasificar** (G42, petición de doc_organize_web): `Context.unclassified_details`
  trae un `UnclassifiedDocument` por cada ruta de `unclassified_documents` (que no cambia), en el mismo orden: motivo
  (`"incomplete_artifacts"` o `"below_threshold"`), título, tipo, artefactos, lo que propusieron las reglas por debajo
  del umbral, y autor, descripción, palabras clave e idioma del original. La IA no los enriquece. Se guarda aparte, en
  `unclassified.json` junto a `context.json` (`ProjectLayout.unclassified_file`); un contexto de 1.5.0 se carga con la
  lista vacía. `unclassified.json` pasa a ser un nombre reservado para `output_folder_name`.

### Corregido

- `ContextBuilder.build()` conserva `Context.created_at` al reconstruir: hasta 1.5.0 se ponía a la hora de cada
  construcción, igual que `updated_at`. Ahora se copia del contexto anterior; vuelve a empezar si el contexto se borra
  o si el anterior no se puede leer. **Cambio de comportamiento**: quien mostrase `created_at` como «última
  construcción» debe usar `updated_at`.
- **Escrituras concurrentes al historial del contexto**: dos construcciones del mismo proyecto en procesos o equipos
  distintos (CLI y web, dos workers) podían perder o mezclar líneas de `CONTEXT_HISTORY.jsonl`; con cuatro procesos a la
  vez se perdían hasta un 20 % de las líneas, también en disco local. `append_context_build` escribe ahora bajo un
  bloqueo entre procesos (`CONTEXT_HISTORY.jsonl.lock`, creado en exclusiva, válido en SMB y NFS), con una sola
  escritura y `fsync`. Si otro proceso mantiene el bloqueo más de 5 s, o un bloqueo huérfano tiene más de 60 s, se
  avisa o se rompe; la construcción nunca falla por el historial. Tampoco escribe ni gira a través de un enlace
  simbólico, ni sigue uno puesto como fichero de bloqueo (en Windows, sin `O_NOFOLLOW`, se comprueba justo antes).

## [1.5.0] - 2026-11-16

Metadatos para organizar mejor la información. El escaneo guarda tipo MIME, fecha de creación, permisos y, si se pide,
el propietario de cada fichero. El contexto recoge autor, descripción, palabras clave e idioma de cada documento (lo
que declara el propio documento; con un opt-in, la IA rellena la descripción y las palabras clave que falten), deja
constancia de cómo se clasificó cada documento y guarda un historial de qué cambia entre construcciones, exportable a
Excel. La clasificación por reglas ya no distingue tildes. Sin cambios incompatibles en la API; `cache.db` se migra
sola. Nueva dependencia: `py3langid`. Detalle en [Metadatos de fichero](docs/guides/metadata-schema.md) y
[Contexto](docs/api/context.md).

### Añadido

- **Metadatos de fichero** en `DocumentMetadata` y `CacheEntry`: `created_time` (`st_birthtime`; `None` en Linux),
  `mime_type` (por la extensión), `file_permissions` (octal POSIX; `None` en Windows) y `owner_name`. Salen del `stat`
  que el escáner ya hacía, sin leer el contenido. `DocumentMetadata.from_cache_entry` los conserva. Detalle en
  [Metadatos de fichero](docs/guides/metadata-schema.md).
- `ScanOptions.capture_owner: bool = False` y `DocumentScanner(capture_owner=False)`: el propietario es un dato
  personal y solo se guarda si se pide. En Windows se lee con la API del sistema (sin dependencias nuevas).
- **Autor, descripción y palabras clave** en `DomainDocument` (`author`, `description`, `keywords`): `ContextBuilder`
  los lee de lo que declara cada documento original (PDF `/Author`, `/Subject`, `/Keywords`; Office OOXML
  `docProps/core.xml`), siempre y sin red. `/Creator` y `/Producer` no cuentan como autor. Detalle en
  [Contexto](docs/api/context.md#autor-descripcion-y-palabras-clave-150).
- **Enriquecimiento por IA opcional**: `ContextBuilder.build(ai_enrichment_enabled=, ai_enrichment_client=)` y
  `DocumentEnrichmentClient` (`doc_organize.ai`, config `LiteLLMEnrichmentConfig`, `litellm_enrichment_config_from_env`)
  rellenan solo la descripción y las palabras clave que un documento no declara (`DomainDocument.ai_filled`). Mismos
  límites y paradas que la Sub-fase B, con su propio recuento (`Context.ai_enrichment_*`).
- **Idioma** en `DomainDocument.language` (ISO 639-1), detectado con py3langid en el texto convertido, sin red. `None`
  si el texto es corto o la confianza baja (< 0,7), en lugar de adivinarlo.
- **Trazabilidad de la clasificación** en `DomainDocument`: `rules_domain` y `rules_confidence` (lo que propusieron
  las reglas, también cuando decidió la IA), `ai_domain`, `ai_confidence` y `ai_reasoning` (antes la propuesta y la
  justificación de la IA se descartaban) y `material_type_confidence`. En `Context`: `ai_enrichment_model` y
  `built_with_version` (versión de doc_organize que lo construyó). Detalle en
  [Contexto](docs/api/context.md#trazabilidad-de-la-clasificacion-150).
- **Historial del contexto**: cada `ContextBuilder.build()` añade a `historial_contexto/CONTEXT_HISTORY.jsonl`
  (`ProjectLayout.context_history`) un `ContextBuildRecord` con los documentos que entraron, salieron o cambiaron de
  dominio o tipo de material respecto a la construcción anterior, y con qué versión y modelos se construyó. Se lee con
  `context.list_context_builds`/`export.load_context_history` y se compara con `context.diff_contexts`. Detalle en
  [Contexto](docs/api/context.md#historial-del-contexto-150).
- **Excel del historial del contexto**: `export.write_context_history_xlsx` (hojas `Construcciones` y `Cambios`) y
  `python -m doc_organize export context-xlsx [--history-log ...]`.
- `historial_contexto` pasa a `RESERVED_OUTPUT_FOLDER_NAMES`: la carpeta reorganizada no puede llamarse así.
- `ProgressEvent.phase` admite `"enrichment"`.

### Corregido

- **`ContextRegistry.load_context` ante un contexto dañado**: un `context.json` o `index.json` que no era UTF-8, o JSON
  válido que no era un objeto (`[]`, un dominio que no es un objeto), salía como `UnicodeDecodeError`/`TypeError`;
  ahora es `ContextError`, como el resto de daños. Con ello, `ContextBuilder.build()` (que lee el contexto anterior
  para el historial) reconstruye sobre un contexto dañado en vez de fallar.
- **Tildes en la clasificación por reglas**: `score_catalog` (dominios y tipos de material, también las palabras clave
  del manifiesto) comparaba sin quitar tildes, así que «gestión» en el texto no contaba para el dominio
  `gestion-calidad`, ni una carpeta «Gestión Calidad» daba la bonificación de ruta. Ahora ignora tildes y diéresis
  (`fold_accents`, una tabla de traducción de las letras latinas con diacrítico; la «ñ» cuenta como «n»: 0,2 s con
  10 MB de texto). Al reconstruir un contexto, algunos documentos pueden pasar de sin clasificar (o de la IA) a
  clasificados por reglas. Los slugs y las carpetas reorganizadas no cambian.

### Cambiado

- `Context.ai_classification_model` lo rellena ahora `ContextBuilder` con el modelo con el que se ejecutó la Sub-fase B
  (antes nadie lo rellenaba y quedaba siempre en `None`).
- `cache.db` gana las columnas `created_time`, `mime_type`, `file_permissions` y `owner_name` al abrirse en escritura
  (migración aditiva); en solo lectura, una caché anterior las lee como `None`.
- Cada escaneo actualiza en la caché los metadatos de fichero (y `size_bytes`) de los documentos sin cambios de
  contenido, sin reconvertirlos. Antes, una entrada anterior a 1.1.0 no recibía `size_bytes` hasta que el documento
  cambiaba, aunque la documentación decía que lo hacía el siguiente escaneo.

### Dependencias

- `pypdfium2>=4.0` declarada (ya la instalaba Docling).
- `py3langid>=0.4` (nueva; 4,6 MB, solo depende de numpy).

## [1.4.0] - 2026-11-14

Corrección: el sitio de contexto no se construía con Zensical 0.0.71 o posterior cuando un documento convertido sin
títulos (p. ej. una hoja de cálculo grande) superaba el límite del índice de búsqueda; `zensical build` fallaba
entero. Sin cambios incompatibles en la API; requiere `zensical>=0.1.1`. Detalle en
[SiteGenerator](docs/api/context.md#sitegenerator-0130-l-8).

### Corregido

- **Límite del buscador de Zensical**: `SiteGenerator.generate` (también con `build=False`) estima, como Zensical, el
  tamaño de cada sección del índice de búsqueda y el máximo que admite según el número de secciones del sitio (65 536
  posiciones de token a partir de 8 193 secciones, la mitad cada vez que se duplican), y añade `search: exclude: true`
  a la cabecera de las páginas que lo superarían, en la copia de la carpeta reorganizada. Esas páginas se navegan pero
  no salen en el buscador. Una cabecera que ya define `search` no se toca. Con un proyecto real de 214 páginas y
  ~14 300 secciones: 2 páginas excluidas, ~1 s de estimación frente a ~5 min de build.

### Añadido

- `SiteResult.search_excluded: tuple[str, ...] = ()`: páginas sacadas del buscador, como rutas relativas a la carpeta
  reorganizada.
- `SiteBuildError.cause` (motivo en una línea: la última de la salida de Zensical) y `SiteBuildError.output_tail`
  (final de esa salida, hasta 2000 caracteres). El mensaje termina ahora en `cause` en lugar de en toda la salida.

### Dependencias

- Extras `[site]` y `[docs]`: `zensical>=0.1.1` (antes `>=0.0.71`, cuyo límite del índice iba en bytes).

## [1.3.0] - 2026-11-07

Petición de doc_organize_web (G41 / L-19). Sin cambios incompatibles: con los valores por defecto el escaneo recorre
lo mismo que en 1.2.0. Firmas en [Escaneo](docs/api/scan.md#exclusiones-exclude_paths-ignore_patterns-g41) y
[Scanner](docs/api/scanner.md).

### Añadido

- **Exclusiones en el escaneo (G41)**: `ScanOptions.exclude_paths: list[str] = []` (carpetas o ficheros, rutas
  absolutas, que no se recorren ni ellos ni su contenido) e `ignore_patterns: list[str] = []` (patrones `fnmatch` sobre
  el nombre de cada fichero o carpeta, sin distinguir mayúsculas, que se suman a `IGNORED_NAMES`). También en
  `DocumentScanner.scan_folders(..., exclude_paths=, ignore_patterns=)`, *keyword-only*; `exclude_dir` sigue igual.
  - Las rutas excluidas se comparan resueltas con `os.path.normcase` (sin mayúsculas en Windows, exactas en POSIX). Se
    resuelve su carpeta padre, así que excluir un enlace o una *junction* lo quita sin seguirlo. Una exclusión que no
    existe no es un error; una que es la carpeta escaneada, o la contiene, deja esa raíz vacía.
  - Los patrones no se aplican a las carpetas escaneadas. Cada uno: no vacío, sin `/` ni `\`, hasta 64 caracteres
    (`ValidationError` si no).
  - Lo excluido no es un error: no va a `unreadable_dirs`/`unreadable_files`, ni a `io_errors`, ni a los avisos.
- **Lo ya convertido**: sin `force` se conservan su salida y su entrada de caché, y al quitar la exclusión vuelve como
  `unchanged` (no se reconvierte). Con `force` cuenta como eliminado, igual que un fichero borrado: se borran su salida
  y su entrada de caché, y si después se quita la exclusión vuelve como `new`. Siguen protegidos los documentos de
  carpetas o ficheros que no se pudieron leer.
- `ScanSummary.excluded_cached` (clave nueva de `COMPLETED`): entradas de la caché anterior al escaneo bajo una
  exclusión o que encajan con un patrón en algún tramo de su ruta bajo la carpeta escaneada. Se cuenta desde la caché,
  sin recorrer el disco.

### Rendimiento

- Los patrones se compilan en una sola expresión (`fnmatch.translate`): con 30 patrones, recorrer 100 000 entradas
  tarda lo mismo que sin ellos (~3,7 s en disco local, Windows, Python 3.14, sin contar el hash). Excluir solo quita
  trabajo.

## [1.2.0] - 2026-11-06

Petición de doc_organize_web (G40 / L-18). Sin cambios incompatibles: con los valores por defecto las páginas de la
caché salen en el mismo orden que en 1.1.1. Firmas en [Cache](docs/api/cache.md).

### Añadido

- **Orden de las páginas de la caché (G40)**: `CacheManager.load_cache_page(..., order_by: CacheOrderBy = "file_path",
  descending: bool = False)`. `CacheOrderBy` (en `doc_organize.cache`) admite `"file_path"`, `"timestamp"`,
  `"conversion_status"`, `"status"`, `"size_bytes"` y `"error_retry_count"`. Los empates se resuelven siempre por
  `file_path` ascendente, también en descendente, así que el orden es total y el mismo en cualquier caché. Los `NULL`
  (`size_bytes` de entradas anteriores a 1.1.0, `conversion_status` sin valor) van al final en los dos sentidos. Se
  combina con `search`, `relative_to` y `conversion_status` igual que antes; `count_entries` no cambia. Un `order_by`
  que no está en la lista lanza `ValueError`: nunca se pasa un nombre libre al SQL.
- Una caché anterior a 1.1.0 abierta con `read_only=True` (sin la columna `size_bytes`) se puede ordenar por
  `size_bytes`: todas las entradas empatan y quedan por `file_path`.

### Rendimiento

- Sin índices nuevos ni migración. Cada conexión de `CacheManager` fija `PRAGMA temp_store=MEMORY` (afecta solo a la
  conexión, no al fichero, así que vale en solo lectura) y, para un orden que no es `file_path`, ordena solo las
  claves y después lee las filas de la página. Con 100 000 entradas, una página con offset alto tarda ~80–150 ms en
  cualquier orden y dirección, con o sin filtros (disco local, Windows, Python 3.14); antes, ordenando filas completas
  con el valor por defecto de SQLite, ~1 s. Se descartaron los índices: daban ~7 ms, pero multiplicaban por cuatro el
  tamaño de `cache.db` (cada uno repite `file_path`) y el coste de cada escritura del escaneo.

## [1.1.1] - 2026-11-06

Corrección. Sin cambios de API.

### Corregido

- En Windows, `ProjectRegistry.delete_project` fallaba con `ProjectError` («Acceso denegado», `WinError 5`) si el
  proyecto contenía un fichero de solo lectura, y dejaba el proyecto registrado y borrado a medias. Esos ficheros llegan
  al proyecto porque las copias (duplicados en modo copia, salida del `Reorganizer`) usan `shutil.copy2`, que conserva
  el atributo de solo lectura del original (carpetas de red, CDs, descargas). Ahora se quita el atributo y se reintenta
  el borrado; nunca a través de un enlace o una *junction*, y cualquier otro error se propaga como antes. Mismo
  arreglo en `move_project_root` entre volúmenes (copiar y borrar el origen), `Reorganizer.delete_output` y
  reconstrucción, `ProjectHistoryCleaner.clear` y `ContextRegistry.delete_context`. En Linux y macOS no cambia nada.
- Un proyecto que quedó borrado a medias con 1.1.0 o anterior se termina de borrar llamando otra vez a
  `delete_project`.

## [1.1.0] - 2026-11-06

Peticiones de doc_organize_web (L-16 / G38, L-9 / G11 y G25). Sin cambios incompatibles: todo lo nuevo es opcional y,
con los valores por defecto, un escaneo se comporta como en 1.0.1, salvo en lo que lista «Cambios de comportamiento».
Firmas en [Escaneo](docs/api/scan.md) y en las páginas de API de cada módulo.

### Añadido

- **Escaneos por tramos (G38)**: `ScanOptions.max_documents: int | None = None`. El escaneo para de forma ordenada
  tras N conversiones de Docling, contando por separado la primera pasada y la de OCR. Guarda la caché y el informe de
  errores, y termina con `COMPLETED`. `ScanSummary` gana `remaining` (conversiones pendientes) y
  `stopped_reason` (`"max_documents"` o `None`). La llamada siguiente hace solo lo que falta.
- **Timeout por documento (G11)**: `ScanOptions.document_timeout_s: float | None = None` y
  `DocumentConverter.convert_document(timeout_s=)`. El documento que lo supera queda en `ERROR` con la causa y el
  escaneo sigue. El hilo de Docling no se puede interrumpir: termina en segundo plano y su resultado se descarta. Su
  convertidor se descarta también, así que hay un pico temporal de memoria.
- **Reintentos de E/S (G11)**: `ScanOptions.io_retries: int = 0` e `io_retry_backoff_s: float = 1.0`, con espera
  exponencial. Cubren listar carpetas, leer metadatos y calcular hashes (`DocumentScanner(io_retries=,
  io_retry_backoff_s=)`) y copiar a duplicados (`DeduplicationManager(...)` y
  `ScanCommand.deduplicate_streaming(io_retries=, io_retry_backoff_s=)`). No se reintentan `FileNotFoundError`,
  `NotADirectoryError`, `IsADirectoryError` ni `FileExistsError`. Mover duplicados no se reintenta.
- **Sin rehashear lo que no cambia (G11)**: `ScanOptions.reuse_unchanged_hashes: bool = False` y
  `DocumentScanner.scan_folders(known_entries=)`. Si tamaño y fecha de modificación coinciden con la caché, se
  reutiliza el hash.
- **Ficheros que no se pueden leer (G11)**: `ScanResult.unreadable_files` (ruta → error) y `ScanSummary.io_errors`.
- **Duplicados desde la caché (G25)**: `CacheEntry.size_bytes: int | None = None`, guardado por cada escaneo (columna
  nueva en `cache.db` con migración aditiva). `DocumentMetadata.from_cache_entry(entry)` construye los metadatos sin
  leer el fichero y lanza `ValueError` si la entrada es anterior a 1.1.0. Los `CacheEntry` serializados antes se siguen
  leyendo, y `CacheManager(read_only=True)` abre una caché antigua sin la columna (la lee como `None`).
- **OCR por partes (G38)**: `OCRScheduler.process_with_ocr(timeout_s=, cancel_token=, max_documents=)`. Para entre
  documentos y devuelve los resultados ya procesados.
- `tests/integration/test_scan_memory_growth.py`: medida del RSS cada 50 conversiones en un escaneo sintético largo con
  OCR. Solo corre con `DOC_ORGANIZE_MEMORY_TEST=1`, no en el CI. Resultados en
  [Memoria en escaneos largos](docs/guides/troubleshooting.md#memoria-en-escaneos-largos).

### Cambios de comportamiento

- **Cancelar durante el OCR conserva lo procesado (G38)**: el `CancelToken` se atiende entre documentos del lote de
  OCR. Lo ya procesado se guarda en la caché como `SUCCESS` y el resto sigue `OCR_PENDING`. Hasta 1.0.1 la cancelación
  también paraba entre documentos, pero descartaba los resultados del lote, así que tras partir el escaneo se rehacía
  todo el OCR.
- **Liberación de memoria (G38)**: durante la conversión y el OCR se hace `gc.collect()` cada 10 documentos y, en Linux
  con glibc, `malloc_trim(0)`. También al acabar la primera pasada, antes de cargar los modelos del OCR. Con documentos
  sintéticos: en Linux el RSS de la primera pasada queda plano (1 037 MiB a los 200 documentos, frente a 1 512 MiB); en
  Windows el final baja de 5 332 a 3 042 MiB. Cuesta unos 40 ms por documento repartidos.
- **Un fichero que se lista pero no se puede leer** (no uno borrado durante el escaneo) aparece en los avisos de
  `SCANNED`, en el `ScanErrorReport` y en `ScanSummary.io_errors`. Con `force` ya no se da por eliminado: se conservan
  su salida y su entrada de caché, como con las carpetas ilegibles desde 0.12.0. Antes se omitía en silencio.
- **Las *junctions* de Windows no se siguen**, igual que los enlaces simbólicos. Una *junction* dentro de la carpeta
  escaneada podía llevar el escaneo fuera de ella.
- El evento `COMPLETED` (y `ScanSummary`) lleva siempre tres claves nuevas: `io_errors`, `remaining` y
  `stopped_reason`.

### Documentación

- Página nueva [Escaneo](docs/api/scan.md): `ScanCommand`, todos los campos de `ScanOptions` y `ScanSummary`.
- [Scanner](docs/api/scanner.md): corregida la firma, que documentaba un `scan(paths, ignore_patterns)` inexistente en
  lugar de `scan_folders`. [Cache](docs/api/cache.md): corregido el esquema, al que le faltaban dos columnas y que
  listaba un `PRAGMA synchronous=NORMAL` que el código nunca fija.

### Investigado sin reproducir

- El agotamiento de 6 GiB con 521 documentos reales (G38) no se reproduce con documentos sintéticos en Linux. Ni
  siquiera un PDF escaneado de 40 páginas con OCR pasa de 2,9 GiB de pico. En Windows queda un crecimiento nativo de
  unos 9 MiB por PDF en el pipeline de *layout* de Docling que no se libera desde Python. Para acotar la memoria en
  cualquier caso: `max_documents` con un proceso nuevo por tramo.

## [1.0.1] - 2026-11-06

Corrección (G39 / L-17, petición de doc_organize_web). Sin cambios de API.

### Corregido

- Con OCR activado, los documentos que no son PDF ni imagen (`.docx`, `.xlsx`, `.pptx`, `.html`…) ya no pasan por la
  fase `ocr` ni se convierten dos veces, y `ScanSummary.ocr_required` ya no los cuenta. `DocumentConverter._needs_ocr`
  usaba solo `confidence.parse_score` siendo `NaN`. Docling solo calcula ese valor en `StandardPdfPipeline`; en
  `SimplePipeline` se queda `NaN` por defecto. Ahora un documento requiere OCR solo si es `InputFormat.PDF` o
  `InputFormat.IMAGE` y su `parse_score` es `NaN`.

### Caché existente

- Las entradas `OCR_PENDING` de otros formatos que ya hay en la caché **se reprocesan una sola vez** en el siguiente
  escaneo con OCR (`ScanOptions(use_ocr=True)` / `--use-ocr`) y quedan en `SUCCESS`. No hace falta migrar nada ni
  borrar la caché. Ese reproceso usa el mismo camino que ya recoge los `OCR_PENDING` sin cambios, y ahora devuelve
  `ocr_required=False`. Mientras no se escanee con OCR, esas entradas siguen apareciendo como `OCR_PENDING`.

## [1.0.0] - 2026-11-06

Versión final de la librería pura (L-15). El código y la API son exactamente los de
[1.0.0rc2](#100rc2---2026-11-05): solo cambian la versión y este CHANGELOG. Se publica tras cerrar doc_organize_web su
Fase 10 (v1.0.0rc1 de doc_organize_web, validada con doc_organize 1.0.0rc2: 495 tests de backend, E2E 18/18, carga con
100 000 documentos y las variantes GPU, LibreOffice y AV).

### Breaking changes

Frente a 0.14.0, los de [1.0.0rc1](#100rc1---2026-11-05) (tabla con cada elemento retirado y su sustituto). En
resumen:

- Sin web integrada ni autenticación: fuera `doc_organize.web`, `doc_organize.auth`, el extra `[web]`, los
  subcomandos `web`, `tenant` y `user` y los flags `--auth-db-path` y `--templates-path`. La web es
  [doc_organize_web](https://github.com/fmanza/doc_organize_web).
- Sin multi-tenant: `Project.tenant_id`, `Context.tenant_id` y el parámetro `tenant_id` de `ProjectRegistry`
  desaparecen; el nombre de un proyecto es único en todo el registro (los JSON antiguos se siguen leyendo).
- Sin secretos de instancia: `InstanceSecretsStore`, `secrets_cipher` y las `*_config_from_store_or_env`; se usan las
  `*_config_from_env()` o se construye el `*Config` en el consumidor.
- Sin lo obsoleto desde 0.13.0: `MkDocsGenerator` (usa `SiteGenerator`) y `Context.mkdocs_generated` /
  `Context.mkdocs_site_built` (usa `site_generated` / `site_built`).
- Sin los modelos, excepciones y constantes que solo usaban la web y `auth/` (`Tenant`, `User`, `AuthError`,
  `DEFAULT_TENANT_ID`…).

Guía para quien usaba la web integrada: [De la web integrada a doc_organize_web](docs/guides/migracion_web.md).

### Firmas finales

Las de [1.0.0rc2](#100rc2---2026-11-05), sin cambios.

## [1.0.0rc2] - 2026-11-05

Segunda versión candidata de la 1.0.0: la librería pura de 1.0.0rc1 (L-11, L-12) más su documentación e
instrucciones IA (L-13, L-14). El código y la API son los de 1.0.0rc1; cambian los docstrings (y por eso el wheel), las
guías y las instrucciones, y las rc salen ya marcadas como pre-release. La 1.0.0 final (L-15) se publica cuando
doc_organize_web cierre su Fase 10. 1.0.0rc1 se mantiene publicada tal cual (sus SHA-256 no cambian).

### Breaking changes

Ninguno nuevo respecto a 1.0.0rc1. Frente a 0.14.0, todos los de [1.0.0rc1](#100rc1---2026-11-05) (tabla con cada
elemento retirado y su sustituto); guía para quien usaba la web integrada:
[De la web integrada a doc_organize_web](docs/guides/migracion_web.md).

### Added

- Guía [De la web integrada a doc_organize_web](docs/guides/migracion_web.md): qué sustituye a cada pantalla y a cada
  endpoint (tabla de `PARIDAD.md` de doc_organize_web), que los datos no se migran (doc_organize_web guarda los
  proyectos en su `config.db` y empieza limpio) y cómo desplegar la web.
- Sección «Breaking changes» en [1.0.0rc1](#100rc1---2026-11-05), con cada elemento retirado y su sustituto.
- Inicio rápido con un ejemplo de uso como librería (`ProjectRegistry`, `ProjectLayout`, `ScanCommand`).

### Changed

- Navegación del sitio sin la web: la sección «Histórico» sale del `nav` (las páginas siguen publicadas y se enlazan
  desde la guía de migración). Instalación e inicio rápido solo hablan del CLI y la librería.
- Guías funcionales (contexto, deduplicación, proyectos, LiteLLM, resolución de problemas) en términos de librería, sin
  pantallas, botones ni endpoints de la web integrada. Las reglas que imponía la web (una operación a la vez, campos
  excluyentes al construir el contexto, confirmar los grupos por similitud) se documentan como responsabilidad del
  consumidor.
- Docstrings y comentarios de `src/` sin referencias a `web/`, `auth/`, `AuthStore` ni plantillas Jinja (se
  renderizan en la referencia de la API).
- Instrucciones IA (`.github/SHARED_INSTRUCTIONS.md`, `instructions/architecture` y `docs`, skills,
  `.claude/TESTING_GUIDE.md`, `CLAUDE.md`) sin reglas de la web: fuera las de plantillas Jinja2, Tailwind y JS inline,
  WebSocket, `auth.db` y tenants; la arquitectura descrita es la real de 1.0.0.

- `release.yml` publica como pre-release las versiones `aN`, `bN` y `rcN` (1.0.0rc1 se marcó a mano).

### Removed

- Skills `access-doc-review` y `tenant-role-user-redesign`: validaban o rediseñaban código retirado en 1.0.0. Siguen en
  el historial de git.

### Firmas finales

La API pública de la 1.0.0 tal como queda en el tag `v1.0.0rc2` (verificado con `inspect.signature` y
`model_fields`): los 84 nombres de `doc_organize.__all__`. Solo cambia, frente a 0.14.0, lo que sigue; el resto de
firmas son las de las «Firmas finales» de 0.14.0, 0.13.0 y 0.12.0.

```python
# doc_organize.ProjectRegistry (L-12): sin tenant_id; el nombre es único en todo el registro
async def create_project(self, name: str, base_location: str | Path) -> Project
async def list_projects(self) -> list[Project]
async def get_project(self, name: str) -> Project
async def delete_project(self, name: str) -> None
async def move_project_root(self, name: str, destination_parent: str | Path) -> Project

# doc_organize.Project (L-12): sin tenant_id (un projects.json antiguo con el campo se lee y lo ignora)
class Project(BaseModel):
    name: str
    root_path: str
    created_at: str

# doc_organize.Context (L-12): sin tenant_id ni las propiedades mkdocs_generated / mkdocs_site_built
class Context(BaseModel):
    ...
    site_generated: bool = False  # validation_alias: "site_generated" | "mkdocs_generated" (context.json antiguos)
    site_built: bool = False      # validation_alias: "site_built" | "mkdocs_site_built"

# doc_organize.ai (L-12): solo las *_config_from_env; las *_config_from_store_or_env no existen
def litellm_classification_config_from_env() -> LiteLLMClassificationConfig
def litellm_taxonomy_classification_config_from_env() -> LiteLLMTaxonomyClassificationConfig
def litellm_taxonomy_manifest_draft_config_from_env() -> LiteLLMTaxonomyManifestDraftConfig
def litellm_usage_config_from_env() -> LiteLLMUsageConfig
def github_copilot_usage_config_from_env() -> GitHubCopilotUsageConfig
```

- `doc_organize.__all__` pierde `MkDocsGenerator` (usa `SiteGenerator`); no gana ningún nombre.
- CLI (`python -m doc_organize`): `project`, `scan`, `deduplicate` y `export`, con los mismos flags que en 0.14.0.
  `web`, `tenant` y `user` terminan con `invalid choice` (código 2).
- Extras: `export`, `site`, `ocr-gpu`, `av`, `ai`, `context`, `docs` y `dev`; sin `web`.

## [1.0.0rc1] - 2026-11-05

Librería pura (L-11, L-12): se retiran la web integrada, `auth/` y lo que quedó obsoleto en 0.14.0. doc_organize_web
0.10.0 cubre la paridad completa (su `PARIDAD.md`, todas las filas ✅). **Incompatible (MAJOR)**. La 1.0.0 final sale
al cerrar la Fase 10 de doc_organize_web. Lo que se queda (escaneo, caché, deduplicación, contexto, exportación,
clientes de IA y `*_config_from_env`, `projects.layout`, diagnóstico y los comandos `scan`, `project`, `deduplicate`
y `export` del CLI) se comporta igual que en 0.14.0. También se retira lo obsoleto desde 0.13.0 (`MkDocsGenerator` y
los alias `mkdocs_*` de `Context`).

### Breaking changes

| Retirado | Sustituto |
|---|---|
| `doc_organize.web` (FastAPI, plantillas Jinja, WebSocket) y `python -m doc_organize web` | [doc_organize_web](https://github.com/fmanza/doc_organize_web); ver [De la web integrada a doc_organize_web](docs/guides/migracion_web.md) |
| `doc_organize.auth` (`AuthStore`, usuarios, tenants, roles, sesiones, `auth.db`) | Usuarios, tenants y roles de doc_organize_web, en su `config.db` (sin migración) |
| Subcomandos `tenant` y `user`, y los flags `--auth-db-path` y `--templates-path` | `python -m app.cli create-admin` y las pantallas de administración de doc_organize_web |
| Extra `[web]` | `pip install doc_organize` (el CLI y la librería no lo necesitaban); la web se despliega aparte |
| `InstanceSecretsStore`, `secrets_cipher` y las cinco `*_config_from_store_or_env` (con `SecretValueReader`) | Construir el `*Config` en el consumidor, o las `*_config_from_env()` |
| `Project.tenant_id`, `Context.tenant_id` y el parámetro `tenant_id` de `ProjectRegistry` | Ninguno: el nombre de un proyecto es único en todo el registro. Los JSON antiguos se siguen leyendo |
| `MkDocsGenerator` | `SiteGenerator` |
| `Context.mkdocs_generated` / `Context.mkdocs_site_built` | `Context.site_generated` / `Context.site_built` (un `context.json` antiguo con las claves `mkdocs_*` se sigue leyendo) |
| `Tenant`, `Role`, `User`, `Session`, `SecurityConfig`, `DirectoryListing` (`core.models`) | Ninguno (solo los usaba la web) |
| `AuthError` y subclases, `SecretsCipherError`, `SecretsEncryptionNotConfiguredError` (`core.exceptions`) | Ninguno (solo los usaba `auth/`) |
| Constantes de autenticación de `core.constants` (`DEFAULT_TENANT_ID`, `SCRYPT_*`, `LOGIN_*`…) | Ninguno |

### Removed

- **L-11**: `doc_organize.web` entero (aplicación FastAPI, rutas, plantillas Jinja, `ai_settings_config`,
  `scan_errors_data`, `pagination`) y `doc_organize.auth` entero (`AuthStore`, `InstanceSecretsStore`,
  `secrets_cipher`, tiendas de tenants, usuarios, roles y sesiones, migraciones). También el módulo interno de
  avisos de L-10 (`_deprecations`).
- **L-11**: los subcomandos `web`, `tenant` y `user` del CLI y sus flags `--auth-db-path` y `--templates-path`.
  argparse los rechaza como cualquier comando desconocido (código de salida 2).
- **L-11**: el extra `[web]`, y de `dev` FastAPI, uvicorn, Starlette, Jinja2, `python-multipart` y `cryptography`
  (este último solo lo usaba `auth/secrets_cipher.py`).
- **L-12**: `tenant_id` de `Project` y de `Context`, y el parámetro `tenant_id` de `ProjectRegistry.create_project`,
  `list_projects`, `get_project`, `delete_project` y `move_project_root`. El nombre de un proyecto pasa a ser único
  en todo el registro.
- **L-12**: las cinco `*_config_from_store_or_env` de `doc_organize.ai` y `ai/_secrets.py` (`SecretValueReader`). Se
  quedan las `*_config_from_env` y los clientes, que reciben el `*Config` del consumidor.
- De `core`, lo que solo usaban la web y `auth/`: los modelos `Tenant`, `Role`, `User`, `Session`, `SecurityConfig` y
  `DirectoryListing`; `AuthError` y sus subclases (`Tenant*`, `User*`, `Role*`, `InstanceAdminRequiredError`,
  `SecretsCipherError`, `SecretsEncryptionNotConfiguredError`); y las constantes de autenticación
  (`DEFAULT_AUTH_DB_NAME`, `DEFAULT_TENANT_ID`, `SCRYPT_*`, `SESSION_LIFETIME_HOURS`, `LOGIN_*`, `USERNAME_*`,
  `ROLE_NAME_*`, `TENANT_ID_MAX_LENGTH`, `DEFAULT_ADMIN_*`). Ninguno estaba en `doc_organize.__all__`.
- Lo obsoleto desde 0.13.0: `MkDocsGenerator` (alias de `SiteGenerator`; sale de `doc_organize.__all__` y de
  `doc_organize.context`) y las propiedades `Context.mkdocs_generated` / `mkdocs_site_built`. Un `context.json`
  antiguo con esas claves se sigue leyendo (`site_generated` / `site_built`).
- Tests de lo retirado: los 16 `tests/unit/test_web_*`, `tests/unit/auth/` y los de `AuthStore`,
  `InstanceSecretsStore`, `secrets_cipher`, cambio de contraseña, `app.state` y configuración de IA por familias.

### Changed

- Un `projects.json` o `context.json` de 0.14.0 con `tenant_id` se sigue leyendo: el campo se ignora, y desaparece de
  `projects.json` en la siguiente escritura del registro. Si un registro antiguo tenía el mismo nombre en dos tenants
  (solo ocurre si se usó `tenant create` en la web integrada), `get_project` devuelve el primero y `project list`
  muestra los dos; renombra o elimina uno de ellos.
- `ProjectAlreadyExistsError` ya no menciona el tenant en su mensaje.
- La documentación de la web integrada (acceso, panel de administración, configuración de IA, rutas HTTP,
  `web/STATE.md` y `docs/adr/ADR-004-GIL-Thread-Safety.md`) pasa a `docs/historico/` con una nota, sin borrarse.

### Added

- `tests/unit/test_library_architecture.py`: falla si `src/` vuelve a importar FastAPI, Starlette, uvicorn, Jinja2 o
  `python-multipart`, si reaparecen `doc_organize.web` o `doc_organize.auth`, si `_EXPORTS` expone algo de web, auth o
  tenants, o si `pyproject.toml` vuelve a declarar el extra `[web]` o esas dependencias.

### Migración desde 0.14.0

- Interfaz web, usuarios, tenants y roles: [doc_organize_web](https://github.com/fmanza/doc_organize_web).
- `registry.create_project(name, base, tenant_id=...)` → `registry.create_project(name, base)` (ídem en el resto de
  métodos de `ProjectRegistry`); `project.tenant_id` ya no existe.
- `*_config_from_store_or_env(store)` → construir el `*Config` en el consumidor, o `*_config_from_env()`.
- `MkDocsGenerator()` → `SiteGenerator()`; `context.mkdocs_generated` / `mkdocs_site_built` → `site_generated` / `site_built`.

## [0.14.0] - 2026-11-03

Sub-fase B de `ContextBuilder` y clientes de `doc_organize.ai` seguros para consumidores multiusuario (peticiones de
la Fase 8 de doc_organize_web, tareas L-3a…L-3e; cierra los huecos G33–G36) e integridad del contexto (L-8d…L-8f;
cierra G30–G32), y deprecación de la web integrada (L-10). Aditivo y compatible: sin los
parámetros nuevos, todo se comporta igual que en 0.13.0 salvo lo indicado en «Changed», «Deprecated» y «Security».

### Added

- **L-3a (G33)**: `ContextBuilder.build(ai_max_failures=)`: detiene la Sub-fase B tras N errores de conexión
  seguidos (una respuesta del servidor, aunque sea un 5xx, corta la racha). `Context.ai_classification_stopped`
  (`"auth"`, `"connection"`, `"budget"` o `None`) y el alias de tipo `AiClassificationStopReason` en `core.models`.
- **L-3b (G34)**: `retries` (por defecto `0`) y `retry_backoff_s` (por defecto `0.5`) en las cinco `*Config` de
  `doc_organize.ai` y en `AiHttpClientBase`. Solo se reintenta un timeout o un error de transporte, con espera
  creciente (`backoff · 2^n`); nunca una respuesta HTTP (ni 4xx ni 5xx).
- **L-3b (G34)**: `ContextBuilder.build(ai_max_documents=)`, tope de documentos enviados a la IA por construcción; al
  alcanzarlo con documentos pendientes, para con `"budget"`.
- **L-3c (G35)**: recuentos de la Sub-fase B en `Context`: `ai_documents_sent`, `ai_documents_classified` y
  `ai_documents_failed` (por defecto `0`), con `sent = classified + failed + enviados sin asignación`. Un
  `context.json` antiguo se sigue leyendo.
- **L-8d (G30)**: `resolve_organized_paths(domain, project_root)` (exportada en `doc_organize`), con la ruta del `.md`
  copiado de cada documento relativa a la carpeta reorganizada, y `DomainDocument.organized_path`, que rellenan
  `ContextBuilder.build()` y `Reorganizer.reorganize()` (solo informativo: nunca se usa el valor leído de disco).
- **L-3d (G36)**: `select_document_sample(roots=)`: la carpeta de cada documento de la muestra es relativa a la raíz
  escaneada que lo contiene y nunca muestra nombres por encima de ella (mismo criterio que
  `json_source_path="relative"`, G23).

### Changed

- **L-3a (G33)**: un error de autenticación (401/403) detiene la Sub-fase B en el acto, en los dos modos (con la clave
  rechazada se hace exactamente 1 petición en toda la construcción). Antes se intentaba cada documento pendiente y
  cada uno fallaba igual. Los documentos pendientes de una Sub-fase B detenida no se leen ni se envían, pero siguen
  emitiendo su evento de progreso, y el contexto se construye y persiste igualmente.
- **L-8d (G30)**: dos documentos del mismo dominio y tipo con el mismo `stem` sin distinguir mayúsculas (en SMB «Acta» y
  «acta» son la misma carpeta) ya no comparten carpeta: todos van a `<stem>-<8 hex>/` (SHA-256 del `.md` relativo a la
  raíz del proyecto; determinista). Antes el último sobrescribía a los demás. Sin colisiones, las rutas no cambian.
- **L-8f (G32)**: `Context` valida `output_folder_name` con `validate_output_folder_name`. `Context(...)` con un nombre
  no válido da `ValidationError`, y `ContextRegistry.load_context` rechaza con `ContextError` un `context.json` con
  `..`, una ruta absoluta o un nombre reservado (p. ej. `Conversión`) en vez de usarlo para copiar y borrar.
  `Reorganizer.reorganize`/`delete_output` y `SiteGenerator.generate` lo vuelven a validar (`InvalidPathError`).
- CI: `ruff` admite hasta la 0.17 (`<0.18`, antes `<0.16`). Corregidos los 14 avisos de las reglas que activa por
  defecto (deuda de la 0.9.3): `__all__` ordenados, `noqa` sin uso, variables desempaquetadas sin usar en tests,
  `with`/`if` anidados unidos en `web/routes/context.py` y `web/routes/duplicates.py`, `ClassVar` en
  `_ProgressTracker._PHASES`, variable de bucle que ocultaba el parámetro `conversion_status` en
  `CacheManager.load_cache_page` y `noqa: PLE0604` justificado en `doc_organize.__all__`. Sin cambios funcionales.

### Deprecated

- **L-10**: la web integrada, porque doc_organize_web 0.9.0 cubre la paridad funcional (salvo roles y tenants, su
  Fase 9, que la web integrada sigue cubriendo hasta entonces). Se retira en 1.0.0 (L-11); hasta entonces sigue
  congelada (solo hotfix) y funciona igual:
  - `import doc_organize.web` y `import doc_organize.auth` (también sus submódulos) emiten `DeprecationWarning`,
    atribuido a la línea que importa (no a doc_organize ni a la maquinaria de import).
  - Los subcomandos `web`, `tenant` y `user` del CLI escriben el aviso una vez por stderr (nunca por stdout) con el
    enlace a https://github.com/fmanza/doc_organize_web; su ayuda lleva «[obsoleto]». Mismo código de salida.
  - `doc_organize.main` ya no importa `doc_organize.auth` al cargarse: `scan`, `project`, `deduplicate` y `export` no
    avisan ni cargan la web.
  - Se quedan en la librería `core/`, `utils/`, `validators/`, `scanner/`, `converter/`, `dedup/`, `cache/`, `scan/`,
    `context/`, `ai/`, `projects/`, `export/` y el CLI de librería.

### Security

- **L-3e**: `LiteLLMUsageClient.get_usage()` ya no pone la virtual key propia en la query (`/key/info?key=...`):
  `httpx` escribe cada URL en INFO y la clave acababa en los logs. Sin `key`, o con la misma clave del Bearer, no se
  envía `key=` (LiteLLM consulta entonces la clave del header; verificado en `info_key_fn`:
  `key = key or user_api_key_dict.api_key`). Con otra clave se sigue enviando, con el riesgo documentado (mejor pasar
  su hash SHA-256, que LiteLLM acepta). Los avisos de reintento no llevan la URL.
- **L-8e (G31)**: `context.json`, `index.json`, `DOMAIN.md`, `index.md`, `zensical.toml` y `taxonomy_manifest.md` se
  escriben en un temporal con nombre aleatorio creado en exclusiva (`tempfile.mkstemp`: `O_CREAT | O_EXCL` y
  `O_NOFOLLOW` donde existe) y luego `os.replace`, nunca con `write_text` sobre un `<fichero>.tmp` de nombre fijo: un
  enlace puesto con ese nombre desde el recurso de red ya no desvía la escritura. El fichero conserva sus permisos.

### Firmas finales

Todo lo nuevo o cambiado en la API pública de 0.14.0, tal como queda en el tag `v0.14.0` (verificado con
`inspect.signature` y `model_fields`). Los parámetros nuevos son *keyword-only* y con valor por defecto.

```python
# doc_organize.ContextBuilder (L-3a, L-3b)
async def build(
    self,
    project: Project,
    documents: list[ConversionResult],
    candidate_domains: list[str] | None = None,
    threshold: float = 0.5,
    ai_classification_enabled: bool = False,
    ai_classification_client: DomainClassificationClient | None = None,
    output_folder_name: str = "organizado",
    on_ai_progress: Callable[[int, int, str], Awaitable[None]] | None = None,
    taxonomy_manifest: TaxonomyManifest | None = None,
    taxonomy_classification_client: TaxonomyClassificationClient | None = None,
    taxonomy_template_name: str | None = None,
    *,
    on_progress: ProgressCallback | None = None,
    cancel_token: CancelToken | None = None,
    ai_max_failures: int | None = None,   # nuevo; < 1 -> ValueError
    ai_max_documents: int | None = None,  # nuevo; < 0 -> ValueError
) -> Context

# doc_organize.core.models (L-3a, L-3c)
AiClassificationStopReason = Literal["auth", "connection", "budget"]

class Context(BaseModel):
    ...
    output_folder_name: str = "organizado"  # ahora validado con validate_output_folder_name (L-8f)
    ai_classification_stopped: AiClassificationStopReason | None = None
    ai_documents_sent: int = 0        # ge=0
    ai_documents_classified: int = 0  # ge=0
    ai_documents_failed: int = 0      # ge=0

class DomainDocument(BaseModel):
    ...
    organized_path: str | None = None  # L-8d: .md copiado, POSIX, relativo a la carpeta reorganizada

# L-3b: en LiteLLMClassificationConfig, LiteLLMTaxonomyClassificationConfig, LiteLLMTaxonomyManifestDraftConfig,
# LiteLLMUsageConfig y GitHubCopilotUsageConfig
    retries: int = 0              # ge=0; solo timeout / error de transporte, nunca HTTP
    retry_backoff_s: float = 0.5  # ge=0.0; espera retry_backoff_s * 2**n

# doc_organize.context.select_document_sample (L-3d)
async def select_document_sample(
    documents: list[ConversionResult], sample_size: int, *, roots: Sequence[str] | None = None
) -> list[SampledDocument]

# doc_organize.ai.LiteLLMUsageClient (L-3e; firma sin cambios, comportamiento nuevo)
async def get_usage(self, *, key: str | None = None) -> UsageSnapshot  # sin ?key= si key es None o la propia

# doc_organize.resolve_organized_paths / doc_organize.context.resolve_organized_paths (L-8d)
def resolve_organized_paths(domain: Domain, project_root: str | Path) -> list[str]
```

Sin cambios de firma, pero con comportamiento nuevo: `Reorganizer.reorganize`, `Reorganizer.delete_output` y
`SiteGenerator.generate` (validan `output_folder_name`, `InvalidPathError`; rutas desde `resolve_organized_paths`),
`ContextRegistry.load_context` (`ContextError` si `output_folder_name` no es válido) y `save_taxonomy_manifest`
(escritura atómica sin seguir enlaces, L-8e).

Obsoletos (L-10, se retiran en 1.0.0): `doc_organize.web`, `doc_organize.auth` y los subcomandos `web`, `tenant` y
`user` del CLI.

## [0.13.0] - 2026-11-02

Contexto y taxonomías para la Fase 7 de doc_organize_web (tareas L-8 y L-8a…L-8c de su plan; cierra los huecos G10 y
G27–G29). Aditivo y compatible salvo lo indicado en «Changed», «Deprecated» y «Security».

> **Nota de versión**: el plan de doc_organize_web reservaba la 0.13.0 para L-10 (deprecación de la web integrada);
> esa tarea pasa a la siguiente MINOR.

### Added

- **L-8 (G10)**: `SiteGenerator` (sitio de contexto con Zensical) y `SiteResult`. `generate` escribe `zensical.toml`
  en la raíz del proyecto y `index.md` en la carpeta reorganizada y, con `build=True` (por defecto), ejecuta
  `zensical build` (el del mismo entorno o el del `PATH`) hacia `site_dir`, con `timeout` opcional. `build_site`
  construye sobre una configuración ya escrita y `delete_site` borra la configuración (también un `mkdocs.yml`
  anterior), el sitio y la caché de Zensical (`.cache/`).
- **L-8 (G10)**: `SiteBuildError` (subclase de `DocOrganizeError`) si falta `zensical`, el build termina con error (con
  su salida) o se pasa de tiempo: nunca un sitio sin construir en silencio.
- **L-8 (G10)**: `Context.site_generated` y `Context.site_built`; un `context.json` antiguo (`mkdocs_generated`,
  `mkdocs_site_built`) se sigue leyendo.
- **L-8a (G27)**: `Context.reorganize_failed_documents` y `Reorganizer.reorganize(on_document_failed=)`
  (`index, total, source_path, error`); `ContextBuildEventType.DOCUMENT_FAILED` (`"document_failed"`) para quien
  retransmita el progreso. `Reorganizer.check_output_root`.
- **L-8a (G27)**: `copy_file_nofollow`, `copy_tree_nofollow` y `ensure_tree_has_no_symlinks` en
  `doc_organize.utils.path_utils`, con el mismo criterio que la deduplicación de 0.12.1 (cuyos helpers comparten).
- **L-8b (G28)**: rutas del contexto en `ProjectLayout`: `context_file`, `domains_dir`, `taxonomy_manifest_file`,
  `site_config_file`, `site_cache_dir`, `legacy_mkdocs_config_file` y `reorganized_dir(output_folder_name)` (validado).
  `RESERVED_OUTPUT_FOLDER_NAMES` (nombres que no puede usar `output_folder_name`: `Conversión`, `duplicados`,
  `errores_escaneo`, `historial_escaneo`, `domains`, `site`, `.cache` y los ficheros de la raíz) y
  `validate_output_folder_name`, que compara sin mayúsculas, sin puntos ni espacios finales y en NFC. Constantes
  nuevas en `core.constants` (`CONTEXT_FILE_NAME`, `DOMAINS_FOLDER_NAME`, `TAXONOMY_MANIFEST_FILE_NAME`,
  `SITE_FOLDER_NAME`, `SITE_CONFIG_FILE_NAME`, `SITE_CACHE_FOLDER_NAME`, `LEGACY_MKDOCS_CONFIG_NAME`).
- **L-8c (G29)**: plantillas de taxonomía como texto en `doc_organize.context.taxonomy_templates`:
  `parse_taxonomy_template` (mismos errores que al cargar un fichero), `render_taxonomy_template` (ida y vuelta
  estable: `parse(render(m)) == m`, también con saltos de línea o `---` en los textos), `list_builtin_templates` y
  `load_builtin_template`, sin carpeta de usuario ni `Path.home()`. `TaxonomyTemplateRegistry` las usa por dentro.
- API pública: `SiteGenerator`, `SiteResult`, `SiteBuildError`, `parse_taxonomy_template`, `render_taxonomy_template`,
  `list_builtin_templates`, `load_builtin_template`, `RESERVED_OUTPUT_FOLDER_NAMES` y `validate_output_folder_name`.

### Changed

- **L-8**: el extra `site` instala `zensical>=0.0.71` en lugar de `mkdocs`. La configuración generada no añade
  JavaScript propio, `extra_javascript`, plugins ni extensiones Markdown; fija `theme.language = "es"` y
  `theme.font = false` (sin Google Fonts). Un contexto con `mkdocs.yml` pasa a Zensical al reconstruirlo (se borra
  `mkdocs.yml`).
- **L-8**: `MkDocsGenerator` es ahora la misma clase que `SiteGenerator` (ver «Deprecated»): su `generate` devuelve
  `SiteResult` en lugar de `(ruta, site_built)` y lanza `SiteBuildError` en lugar de devolver `site_built=False`.
- **L-8a**: `Reorganizer` captura los `OSError` de cada documento (antes uno abortaba toda la reorganización): ese
  documento falla, se borra lo copiado de él y el resto sigue.
- **L-8b**: la web integrada usa `ProjectLayout`, `RESERVED_OUTPUT_FOLDER_NAMES` y `validate_output_folder_name` en
  lugar de sus copias; además de lo que ya rechazaba, rechaza `.cache` y los nombres de ficheros de la raíz. Construye
  el sitio con `SiteGenerator` (si no puede, `site_built=False` y aviso en el log, como antes), avisa de los documentos
  que no se pudieron copiar y su respuesta JSON añade `site_generated`, `site_built` y `reorganize_failed_count`
  (conserva `mkdocs_generated`/`mkdocs_site_built`).
- **L-8c**: `TaxonomyTemplateRegistry(templates_dir=None)` calcula `~/.doc_organize/taxonomy_templates` al crearse,
  no al importar el módulo. Al guardar, un `title`/`description` vacío (`""`) se escribe en lugar de omitirse, para
  que se relea igual.

### Deprecated

- `MkDocsGenerator` (alias de `SiteGenerator`, `DeprecationWarning` al crearlo) y `Context.mkdocs_generated` /
  `Context.mkdocs_site_built` (propiedades que leen y escriben `site_generated` / `site_built`). Se retiran en 1.0.0.

### Security

- **L-8a (G27)**: `Reorganizer` ya no sigue enlaces simbólicos (ni uniones de Windows). Antes copiaba con
  `shutil.copy2`/`copytree`, que siguen los enlaces: un original, `.md`, `.json` o carpeta de imágenes cambiado por un
  enlace copiaba a la carpeta reorganizada (y al sitio) un fichero de fuera. Ahora todo se comprueba con `lstat` antes
  de copiar y, en POSIX, se copia con descriptores abiertos tramo a tramo con `O_NOFOLLOW`, así que un enlace puesto
  entre la comprobación y la copia tampoco se sigue. La carpeta reorganizada no puede ser ni pasar por un enlace
  (`InvalidPathError` antes de tocar nada); un enlace en el lugar de la carpeta de un dominio se quita sin tocar su
  destino. Consecuencia, como en 0.12.1: una ruta que pase por un enlace del sistema (p. ej. `/tmp` en macOS) falla.
- **L-8**: Zensical inserta sin escapar las etiquetas del `nav` y `site_name`, y el tema pone el título de cada página
  en `<title>` deshaciendo las entidades: un título de documento como `</title><script>…</script>` se ejecutaba (con
  MkDocs, igual en el `nav`). `SiteGenerator` escribe esos textos sin `<`/`>` (pasan a `＜`/`＞`) y con `&` y comillas
  escapados. El HTML incrustado en el propio Markdown sigue llegando tal cual al sitio (comportamiento por defecto de
  Zensical, como con MkDocs): quien sirva el sitio debe aislarlo (otro origen o `Content-Security-Policy`); ver
  «Seguridad del sitio» en `docs/functional/context.md`.
- **L-8c**: `TaxonomyTemplateRegistry.delete_template` valida el nombre como el resto de métodos: antes
  `delete_template("../x")` borraba `<templates_dir>/../x.md`.

### Firmas finales (para doc_organize_web)

```python
# doc_organize (y doc_organize.context)
@dataclass(frozen=True)
class SiteResult:
    config_path: Path
    index_path: Path
    site_dir: Path
    site_built: bool

class SiteGenerator:
    async def generate(self, project: Project, context: Context, *, build: bool = True,
                       site_dir: Path | None = None, timeout: float | None = None) -> SiteResult
    async def build_site(self, project: Project, *, timeout: float | None = None) -> None
    async def delete_site(self, project: Project, *, site_dir: Path | None = None) -> None

class SiteBuildError(DocOrganizeError): ...
class MkDocsGenerator(SiteGenerator): ...   # obsoleto, DeprecationWarning; se retira en 1.0.0

class Reorganizer:
    async def reorganize(self, project: Project, context: Context,
                         on_document_copied: Callable[[int, int, str], Awaitable[None]] | None = None, *,
                         on_document_failed: Callable[[int, int, str, str], Awaitable[None]] | None = None) -> Path
    @staticmethod
    def check_output_root(output_root: Path) -> None          # InvalidPathError si es o pasa por un enlace

class Context(BaseModel):
    reorganize_failed_documents: list[str]
    site_generated: bool                                       # acepta también "mkdocs_generated"
    site_built: bool                                           # acepta también "mkdocs_site_built"
    mkdocs_generated: bool    # propiedad obsoleta
    mkdocs_site_built: bool   # propiedad obsoleta

# doc_organize.projects.layout (y doc_organize.*)
RESERVED_OUTPUT_FOLDER_NAMES: frozenset[str]
def validate_output_folder_name(name: str) -> str               # InvalidPathError
class ProjectLayout:
    context_file: Path; domains_dir: Path; taxonomy_manifest_file: Path        # propiedades
    site_dir: Path; site_config_file: Path; site_cache_dir: Path; legacy_mkdocs_config_file: Path
    def reorganized_dir(self, output_folder_name: str) -> Path  # InvalidPathError

# doc_organize.context.taxonomy_templates (y doc_organize.context, doc_organize)
def parse_taxonomy_template(text: str, *, source: str = "<texto>") -> TaxonomyManifest   # TaxonomyTemplateError
def render_taxonomy_template(manifest: TaxonomyManifest, body: str = "") -> str
def list_builtin_templates() -> list[TaxonomyTemplateSummary]
def load_builtin_template(name: str) -> TaxonomyManifest                                  # TaxonomyTemplateError

# doc_organize.utils.path_utils
def copy_file_nofollow(source: str | Path, target: str | Path, *, overwrite: bool = False) -> None
def copy_tree_nofollow(source_dir: str | Path, target_dir: str | Path) -> None
def ensure_tree_has_no_symlinks(path: str | Path) -> Path

# doc_organize.core.models
class ContextBuildEventType(str, Enum):
    DOCUMENT_FAILED = "document_failed"                        # data: index, total, path, error
```

## [0.12.1] - 2026-11-02

Ruta relativa en `duplicados/` y movimiento sin seguir enlaces simbólicos para doc_organize_web (tarea L-11a de su
plan; cierra los huecos G24 y G26). Aditivo y compatible, salvo que ya no se mueven ni copian rutas que pasen por un
enlace (ver «Security»).

### Added

- **L-11a (G24)**: parámetro opcional `relative_to` en `DeduplicationManager.resolve_duplicates`, `move_group` y
  `_move_to_duplicates`, y en `ScanCommand.deduplicate_streaming`. Si se indica, cada descartado se lleva a
  `duplicates_dir / <ruta relativa a relative_to>` (`duplicados/2024/a.pdf`) en lugar de replicar su ruta absoluta
  (`duplicados/mnt/origen/2024/a.pdf`), que revelaba rutas del servidor. Un documento que no cuelgue de
  `relative_to` (comparando rutas resueltas) es un fallo por fichero (`OSError` → `failed_paths`), nunca se escribe
  fuera de `duplicates_dir`. Se mantiene todo lo demás: nunca se sobrescribe (sufijo de hash; colisión doble =
  fallo por fichero), `copy` y `report_only`.
- `resolve_duplicates`/`deduplicate_streaming` solo pasan `mode`/`relative_to` a `move_group` (y este a
  `_move_to_duplicates`) cuando no tienen el valor por defecto: quien sustituya esos métodos con la firma anterior
  sigue funcionando.
- `doc_organize.utils.path_utils.ensure_no_symlinks(path) -> Path`: ruta absoluta normalizada sin resolver; `OSError`
  (`ELOOP`) si algún tramo existente es un enlace simbólico o una unión de Windows.
- `DeduplicationManager.check_duplicates_dir(duplicates_dir)`: `InvalidPathError` si es (o pasa por) un enlace.

### Security

- **L-11a (G26)**: `_move_to_duplicates` ya no sigue enlaces simbólicos. Antes resolvía el origen con `resolve()` y
  `safe_path_join` resolvía la base de `duplicates_dir`: un enlace cambiado justo antes de mover hacía que se moviera o
  copiara un fichero de fuera (p. ej. secretos). Ahora ninguna de las dos rutas se resuelve; si algún tramo del origen,
  de `duplicates_dir` o de la carpeta destino es un enlace, ese fichero falla (`OSError` → `failed_paths`) sin tocar el
  destino del enlace. En POSIX el origen y el destino se abren tramo a tramo con `O_NOFOLLOW` y se mueven con `rename`
  relativo a esos descriptores (o se copian con `O_NOFOLLOW`/`O_EXCL` si están en sistemas de ficheros distintos), así
  que un enlace puesto entre la comprobación y el movimiento tampoco se sigue; en Windows (sin `dir_fd`) queda la
  comprobación con `lstat` de cada tramo. `resolve_duplicates` y `deduplicate_streaming` rechazan de entrada un
  `duplicates_dir` enlazado (`InvalidPathError`) antes de escribir nada.
- Consecuencia: una ruta de origen o de duplicados que pase por un enlace del sistema (p. ej. `/tmp` → `/private/tmp`
  en macOS) falla. El llamador debe pasar rutas reales (resueltas una vez, en la configuración).

```python
# doc_organize.DeduplicationManager
async def resolve_duplicates(self, groups: list[DuplicateGroup], duplicates_dir: Path,
                             started_at: datetime | None = None, *, report_dir: Path | None = None,
                             mode: DedupMode = "move", relative_to: Path | None = None) -> DeduplicationReport
async def move_group(self, group: DuplicateGroup, duplicates_dir: Path, *, mode: DedupMode = "move",
                     relative_to: Path | None = None) -> tuple[int, int, list[str]]
async def _move_to_duplicates(self, source: Path, duplicates_dir: Path, sha256_hash: str, *, copy: bool = False,
                              relative_to: Path | None = None) -> None
@staticmethod
def check_duplicates_dir(duplicates_dir: Path) -> None        # InvalidPathError si hay un enlace

# doc_organize.utils.path_utils
def ensure_no_symlinks(path: str | Path) -> Path               # OSError (ELOOP) si hay un enlace

# doc_organize.ScanCommand
def deduplicate_streaming(self, paths: list[str], duplicates_dir: Path, folders_json: Path, *,
                          report_dir: Path | None = None, mode: DedupMode = "move",
                          relative_to: Path | None = None, on_progress: ProgressCallback | None = None,
                          cancel_token: CancelToken | None = None) -> AsyncIterator[DedupEvent]
```

## [0.12.0] - 2026-11-02

Robustez del escaneo y API de lectura para doc_organize_web (tareas L-10a…L-10e de su plan; cierra los huecos
G16–G23). Todo es aditivo salvo el valor por defecto de `source_path` en el JSON de cada documento (ver «Changed»).

> **Nota de versión**: el plan de doc_organize_web reservaba la 0.12.0 para L-10 (deprecación de la web integrada);
> esa tarea pasa a la siguiente MINOR.

### Added

- **L-10a (G16)**: `ScanCommand.run_streaming` guarda la caché durante la conversión cada
  `ScanOptions.cache_save_every` documentos (20) o `cache_save_seconds` segundos (30; 0 desactiva cada disparo), y
  también si el escaneo termina por una excepción, se cierra el generador o se cancela la tarea, antes de propagar el
  error. Un fallo o un `kill` a mitad solo pierde lo convertido desde el último guardado. En la fase de OCR los
  resultados llegan al final del lote: un corte en esa fase deja esos documentos en `ocr_pending`.
- **L-10b (G17)**: carpeta de modelos de Docling (`ScanOptions.artifacts_path`, `DocumentConverter(artifacts_path=)`,
  `OCRScheduler(artifacts_path=)`) y `allow_model_downloads=False` para prohibir descargas: hace falta una carpeta (la
  indicada o `DOCLING_ARTIFACTS_PATH`) y, si falta un modelo, `ModelsNotAvailableError` (subclase de
  `ConversionError`) en lugar de descargarlo o de marcar cada documento como error. Solo se comprueba con
  PDF/imagen, los únicos formatos que usan modelos.
- **L-10c (G18)**: `ScanOptions.root_name_in_output` (y `include_root_name=` en `resolve_output_paths`,
  `convert_document` y `process_with_ocr`) antepone el nombre de la carpeta escaneada a la ruta de salida:
  `2024/x/a.pdf` y `2025/x/a.pdf` van a `2024/x/a.md` y `2025/x/a.md`. Por defecto no cambia nada; con varias raíces y
  la opción desactivada, el evento `SCANNED` avisa (`warnings`) de los documentos que irían a la misma salida.
- **L-10d (G19)**: `ScanResult.unreadable_dirs` con las carpetas que no se pudieron listar (también en los `warnings`
  de `SCANNED`). Con `force`, los documentos de esas carpetas no se tratan como huérfanos: no se borran sus salidas y
  se conservan sus entradas de caché. Al cancelar un escaneo se escribe el `ScanErrorReport` de lo procesado en
  `error_log_path`.
- **L-10e (G20–G22)**: `resolve_output_paths`, `resolve_images_dir` y `relative_source_path` en
  `doc_organize.projects.layout` (no importa Docling); `DocumentConverter.resolve_output_paths`/`resolve_images_dir`
  quedan como alias. `CacheManager(db_path, read_only=True)` (URI `mode=ro`, sin `PRAGMA WAL`, `CREATE` ni `ALTER`;
  `CacheNotFoundError` si no existe; `CacheError` si el esquema no es el actual o si se intenta escribir).
  `count_entries`/`load_cache_page` con `relative_to=` (solo entradas bajo esa raíz y `search` sobre la ruta relativa)
  y `conversion_status=`.
- API pública: `resolve_output_paths`, `resolve_images_dir`, `relative_source_path`, `CacheNotFoundError`,
  `ModelsNotAvailableError`, `ConversionStatus` y `DocumentStatus`.

### Changed

- **L-10e (G23)**: el `source_path` del `.json` de cada documento convertido pasa a ser la ruta **relativa a la
  carpeta escaneada**, en formato POSIX (`Informes/a.pdf`; solo el nombre si no cuelga de ninguna raíz), en lugar de
  la ruta absoluta del servidor, que llegaba a quien abría el JSON o el ZIP del proyecto. `json_source_path="absolute"`
  (`ScanOptions`, `convert_document`, `process_with_ocr`) recupera lo anterior. Los JSON ya generados no cambian hasta
  reconvertirse.
- `ScanCommand` pasa los argumentos nuevos a `convert_document`/`process_with_ocr` solo cuando no tienen el valor por
  defecto (quien sustituya esos métodos con la firma anterior sigue funcionando).

### Firmas finales (para doc_organize_web)

```python
# doc_organize.projects.layout (y doc_organize.*)
def resolve_output_paths(full_path: str, output_dir: Path, scan_roots: Sequence[str] = (), *,
                         include_root_name: bool = False) -> tuple[Path, Path]
def resolve_images_dir(markdown_path: Path) -> Path
def relative_source_path(full_path: str, scan_roots: Sequence[str] = ()) -> str

# doc_organize.ScanOptions (campos nuevos)
cache_save_every: int = 20            # ge=0
cache_save_seconds: float = 30.0      # ge=0
artifacts_path: Path | None = None
allow_model_downloads: bool = True
root_name_in_output: bool = False
json_source_path: Literal["relative", "absolute"] = "relative"

# doc_organize.ScanResult (campo nuevo)
unreadable_dirs: list[str] = []

# doc_organize.DocumentConverter / OCRScheduler
DocumentConverter(*, artifacts_path: Path | str | None = None, allow_model_downloads: bool = True)
DocumentConverter.convert_document(source_doc, output_dir, use_ocr=False, use_gpu=False, extract_images=False,
                                   use_picture_description=False, scan_roots=(), *, include_root_name: bool = False,
                                   json_source_path: Literal["relative", "absolute"] = "relative") -> ConversionResult
OCRScheduler(*, artifacts_path: Path | str | None = None, allow_model_downloads: bool = True)
OCRScheduler.process_with_ocr(docs, output_dir, use_gpu=False, extract_images=False, use_picture_description=False,
                              scan_roots=(), progress_callback=None, *, include_root_name: bool = False,
                              json_source_path: Literal["relative", "absolute"] = "relative") -> list[ConversionResult]

# doc_organize.CacheManager
CacheManager(db_path: str | Path = "cache.db", *, read_only: bool = False)
async def count_entries(search: str | None = None, *, relative_to: str | Path | None = None,
                        conversion_status: ConversionStatus | str | None = None) -> int
async def load_cache_page(limit: int, offset: int, search: str | None = None, *,
                          relative_to: str | Path | None = None,
                          conversion_status: ConversionStatus | str | None = None) -> list[CacheEntry]

# doc_organize (errores)
class CacheNotFoundError(CacheError)
class ModelsNotAvailableError(ConversionError)
```

## [0.11.0] - 2026-11-01

Exportación de proyectos como API pública (tarea L-7 del plan de doc_organize_web; cierra el hueco G8). Cambios
aditivos: la web integrada y el CLI existente se comportan igual.

### Added

- `doc_organize.export`: `write_project_zip` (ZIP en *streaming* a una ruta o fichero binario, copia por bloques de
  1 MiB, sin temporales), `preview_project_zip` (ficheros y bytes, igual que el ZIP) y `ExportStats`;
  `write_cache_xlsx` y `write_scan_errors_xlsx` (`openpyxl` en modo `write_only`, fórmulas neutralizadas);
  `load_cache_entries` (varias `cache.db`) y `load_scan_error_history` (varios históricos). Rutas explícitas
  (`ProjectLayout` o `conversion_dir`/`dedup_report`), `on_progress` y `cancel_token`; al cancelar se borra el
  fichero parcial y se lanza `OperationCancelledError`. Nombres incluidos en `doc_organize.__all__`.
- CLI: `doc_organize export zip | cache-xlsx | errors-xlsx` con `--project` o `--output-root`/`--state-root`,
  `--cache-file` y `--errors-log` repetibles y `zip --preview`.
- Extra `export` (`openpyxl>=3.1`), importado al escribir un Excel; si falta, `MissingDependencyError` (nuevo en
  `core/exceptions.py` y en la API pública, con `package` y `extra`).
- `ProgressEvent.operation="export"` y fase `"export"`.
- Documentación: `docs/functional/export.md`, `docs/api/export.md`; `docs/api/publica.md` con el grupo «Exportación».

### Changed

- `web/routes/downloads.py` usa `doc_organize.export` (mismas rutas, nombres de fichero y contenido). Diferencias
  menores: `cache_export.json` lleva las entradas ordenadas por `file_path` y `export_timestamp` siempre con
  microsegundos; exportar un proyecto nunca escaneado ya no crea un `cache.db` vacío; la cabecera del Excel sigue en
  negrita pero sin borde; los ficheros enlace de `Conversión/` ya no entran en el ZIP; los caracteres de control de
  los mensajes de error se quitan en vez de hacer fallar el Excel.
- CI: `tests.yml` corre en los PR y en `develop`, no en cada push ni en `main`. PR fusionados con squash y release por
  fast-forward de `main` al commit de `develop` con el CI en verde (`SHARED_INSTRUCTIONS.md` § «Ramas y publicación»).
- `dev` incluye `openpyxl` y `types-openpyxl`; se retira el *override* de mypy para `pandas`, que ya no se importa en
  `src/`.

## [0.10.0] - 2026-10-31

API pública estable para consumidores externos (separación librería/web, tareas L-1…L-6 y L-13b del plan de
doc_organize_web; cierra los huecos G1–G7, G13 y G15 de ese repositorio). Todo cambio es aditivo o con
`DeprecationWarning`: el CLI y la web integrada se comportan igual que en la 0.9.3.

### Added

- `__init__.py`: API pública con importación diferida (PEP 562, `_EXPORTS` + `__getattr__`); `import doc_organize`
  ya no carga Docling (de ~49 s y ~4 300 módulos a ~0,5 s y ~300). Marcador `py.typed` y `docs/api/publica.md`
  (L-1, G1, G15).
- Extra `site` (`mkdocs`) para el sitio navegable del contexto de un proyecto, que antes dependía del extra
  `docs`.
- `ScanOptions` (`core/models.py`) y parámetro `options=` en `ScanCommand.run`/`run_streaming` como alternativa a
  los indicadores posicionales (G13).
- `ai/_secrets.py`: Protocol `SecretValueReader`; los clientes de IA ya no dependen de `auth` (L-3, G3).
- `projects/layout.py`: `ProjectLayout` con `output_root` (Markdown, duplicados, sitio) y `state_root` (caché,
  carpetas, logs, informes de deduplicación) separables; `report_dir=` en `finalize_report`, `resolve_duplicates` y
  `deduplicate_streaming`; `ScannedFoldersStore(registry_path=)` y `ProjectHistoryCleaner.clear(state_root=)`
  (L-4, L-5, G4, G5).
- `core/progress.py`: `CancelToken`, `ProgressEvent`, `ProgressCallback`; `OperationCancelledError`; tipo de evento
  `CANCELLED` en escaneo, deduplicación y contexto. La cancelación es cooperativa y conserva en caché lo ya
  convertido; `ContextBuilder.build` acepta `on_progress` y `cancel_token` (L-2, G2).
- Eventos con esquema versionado: base `VersionedEvent` (`schema_version`, `to_dict()`), `EVENT_SCHEMA_VERSION = 1`
  y test de contrato (L-6b, G7).
- Deduplicación en dos pasos: `group_id` estable entre ejecuciones (`DeduplicationManager.stable_group_id`) y
  `DedupMode` (`move` por defecto, `copy`, `report_only`) en `move_group`, `resolve_duplicates`,
  `finalize_report` y `deduplicate_streaming`; `DeduplicationReport.mode` (L-6, G6).
- `.github/workflows/release.yml`: al publicar un tag `v*` comprueba versión, construye wheel y sdist con `.sha256`,
  verifica que la importación no carga Docling y crea el GitHub Release (L-6d, G9).

### Changed

- Documentación con Zensical (`zensical.toml`, `zensical build --strict`) en lugar de mkdocs; extra `docs`:
  `zensical` + `mkdocstrings-python` (L-13b). El sitio de contexto de los proyectos (`MkDocsGenerator`) no cambia.
- `DuplicateGroup.group_id` deja de ser un UUID aleatorio: se deriva de la razón y de las rutas y hashes del grupo
  (sigue teniendo forma de UUID).

### Deprecated

- `tenant_id` en `ProjectRegistry` y `Project` (los tenants los gestiona el consumidor); se retira en 1.0.0 (L-6c).
- Las cinco funciones `*_from_store_or_env` de `ai/`: construir el `*Config` en el consumidor o usar
  `*_config_from_env()`; se retiran en 1.0.0 (L-3).

### Removed

- `mkdocs.yml` y la opción `--builder mkdocs` de `scripts/build_docs_zip.py`.

## [0.9.3] - 2026-10-31

Primera versión publicada en GitHub Releases con wheel y sdist, para que doc_organize_web pueda fijarla por URL y
hash. Recoge todo lo integrado en `develop` desde la 0.9.0.

> **Nota de versión**: por SemVer estricto, las novedades de `Added` pedirían una MINOR. Se publica como PATCH porque
> la 0.10.0 está reservada para la API pública de la separación librería/web (tareas L-1…L-6 del plan de
> doc_organize_web). El tag `v0.9.2` (2026-09-17) marcó un estado intermedio sin subir la versión del paquete, que
> seguía en 0.9.0; esta versión alinea `pyproject.toml`, `__version__` y el tag.

### Added

- `dedup/deduplication.py`: tercera pasada opcional de deduplicación por similitud aproximada de
  nombre (`find_duplicates(fuzzy_threshold=0-100)`), usando `rapidfuzz.process.cdist` con
  `fuzz.WRatio` sobre nombres normalizados (sin extensión, separadores unificados vía
  `rapidfuzz.utils.default_process`) y agrupación por componentes conexas sin exigir
  transitividad estricta. Los grupos resultantes (`DuplicateReason.FUZZY_NAME_MATCH`) nunca se
  auto-resuelven: quedan excluidos de "Buscar duplicados" y solo se resuelven desde el
  formulario interactivo de "Revisar Duplicados" (activación explícita por grupo).
- `web/routes/duplicates.py`, `web/templates/duplicates_resolver.html.j2`: control de umbral de
  similitud (`fuzzy_threshold`) y activación por grupo (`fuzzy_group_toggles`) en la pantalla de
  Duplicados.
- `context/taxonomy_templates_builtin/sgi-integrado.md`: plantilla de taxonomía «sgi-integrado» (7 dominios + 9
  tipos de material).
- `utils/office_detector.py`: detección de LibreOffice (mismo patrón que `av_detector.py`/`gpu_detector.py`);
  `web/templates/_status_banner_macros.html.j2` unifica los banners de GPU, audio/vídeo y LibreOffice en Escaneo.
- `web/`: edición de rol y restablecimiento de contraseña en los paneles de usuarios y tenants; edición de nombre,
  admin y proyectos de un rol; enlace «Proyectos» en el bloque Admin.
- `auth/migrations.py`: migraciones de esquema SQLite centralizadas (protocolo `SchemaMigration`);
  documentación del modelo de hilos (`web/STATE.md`, ADR-004) y pruebas de estrés concurrente de `ProjectRegistry` (estado `v0.9.2`).

### Changed

- `auth/`: `AuthStore` se descompone en `TenantStore`, `RoleStore`, `UserStore` y `SessionStore` (misma API pública
  como fachada); se elimina código de migración muerto.
- `ai/_http_client_base.py`: base HTTP compartida por los 5 clientes de IA, sin cambios de comportamiento.
- `web/routes/taxonomy_templates.py`: la administración de plantillas de taxonomía se separa de las rutas de contexto.
- `scan/scan_command.py`: la excepción capturada al reenviar fallos de OCR por la cola se acota a
  `(OSError, ValueError, RuntimeError, TypeError)`.
- `__version__` pasa de `"0.1.0"` a la versión real del paquete.
- CI: `ruff` fijado a `<0.16` (la 0.16 activa por defecto reglas DTZ/RUF/SIM y el CI estaba en rojo desde
  septiembre con 11 avisos nuevos, pendientes de revisar), `pandas` sin stubs ignorado por mypy y `cryptography`
  añadido al extra `dev` (lo importa `auth/secrets_cipher.py`; solo estaba en `web`).
- **Python mínimo 3.12** (`requires-python = ">=3.12"`, objetivo de ruff `py312`): la matriz del CI deja de incluir
  3.11 (prueba 3.12, 3.13 y 3.14).

### Fixed

- `src/doc_organize/main.py` (`_run_web`): `uvicorn.run(..., ws_ping_timeout=None)` evita que
  uvicorn cierre el WebSocket de escaneo/deduplicación por un pong tardío durante OCR largo
  (el hilo de `asyncio.to_thread` compite por el GIL con el event loop), que antes se veía
  como "Cliente desconectado durante el escaneo" en pleno progreso.
- `dedup/deduplication.py`: la similitud de nombres usa `fuzz.WRatio` sobre nombres normalizados (mejor precisión
  con sufijos de copia/versión).
- `converter/converter.py`: la conversión de `.xls` sin LibreOffice se corta con un mensaje claro en lugar de agotar
  reintentos; el error de conversión muestra la causa raíz encadenada por Docling (hasta 2 niveles).
- `web/`: el alta de usuario exige elegir rol de forma explícita (antes se preseleccionaba `admin`); el bloque Admin se
  muestra en modo local sin autenticación; desplegable de plantilla de taxonomía a todo el ancho.
- `auth/migrations.py`: `datetime.utcnow()` (obsoleto) sustituido por `datetime.now(UTC)` en las migraciones 004/005.
- `scanner/document_scanner.py`: un fichero que desaparece durante el escaneo ya no aborta el recorrido cuando
  `Path.is_symlink()` propaga el error de `lstat()` (Linux); se omite como el resto de casos TOCTOU.
- `projects/project_registry.py`: el doctest de `move_project_root` compara rutas resueltas (fallaba en Windows con
  nombres cortos de `tempfile`).
- `tests/unit/test_scan_command.py`: la duración de un escaneo fallido se comprueba sin exigir `> 0` (en Windows
  `time.monotonic()` tiene ~15,6 ms de resolución y el test fallaba de forma intermitente).

## [0.9.0] - 2026-09-11

### Added

- `src/doc_organize/context/taxonomy_manifest.py` (nuevo): `load_taxonomy_manifest()` lee
  `<project.root_path>/taxonomy_manifest.md` (front matter YAML, cuerpo Markdown libre para
  lectura humana) y lo valida como `TaxonomyManifest` (`core/models.py`, nuevo, junto con
  `TaxonomyCatalogEntry`) — catálogo cerrado de dominios + tipos de material de origen. Cada
  entrada puede llevar `keywords` opcionales que suman a la puntuación de ese candidato,
  además de las palabras derivadas de su propio `slug`.
- `src/doc_organize/context/domain_classifier.py`: nueva clase `MaterialTypeClassifier`
  (segundo eje de clasificación, solo por reglas) y función `score_catalog()` (extraída de
  `DomainClassifier._best_from_catalog` para reutilizar la misma puntuación en ambos ejes,
  sin cambiar su comportamiento), con soporte para `extra_keywords` por slug
  (`TaxonomyCatalogEntry.keywords`). `DomainClassifier` gana el método público `score_domain()`.
- `src/doc_organize/context/context_builder.py`: `ContextBuilder.build()` acepta
  `taxonomy_manifest: TaxonomyManifest | None` — con manifiesto, clasifica cada documento en
  2 ejes (dominio + tipo de material); un documento con los tres artefactos completos siempre
  se reorganiza, con el slug placeholder `sin-clasificar` en el eje que no alcance el umbral,
  en vez de excluirse (`unclassified_documents` sigue reservado a artefactos incompletos). Sin
  manifiesto, comportamiento idéntico al de antes de esta sesión. La Sub-fase B (IA) en modo
  manifiesto se añade en esta misma sesión (ver bullet siguiente) — ya no queda diferida.
- `src/doc_organize/ai/taxonomy_classification_client.py` (nuevo): `TaxonomyClassificationClient`
  — Sub-fase B para manifiesto de taxonomía, resuelve dominio + tipo de material en **una sola
  llamada combinada** al LiteLLM Proxy (en vez de dos llamadas independientes). Mismo patrón que
  `DomainClassificationClient`: `httpx.AsyncClient` con `transport` inyectable, config propia
  (`LiteLLMTaxonomyClassificationConfig`, nuevo en `core/models.py`, env vars propias
  `DOC_ORGANIZE_LITELLM_TAXONOMY_CLASSIFICATION_BASE_URL`/`_VIRTUAL_KEY`/`_MODEL` — no comparte
  credenciales con la config de 1 eje, ISP) y excepciones propias
  (`TaxonomyClassificationError`/`AuthError`/`ConnectionError`, nuevas en `core/exceptions.py`).
  El valor devuelto en cada eje se valida siempre contra su propio catálogo candidato, nunca
  inventa un dominio o tipo de material fuera de lista.
  `ContextBuilder.build()` gana el parámetro `taxonomy_classification_client`; en modo
  manifiesto, con `ai_classification_enabled=True` y un cliente dado,
  `_classify_with_manifest_ai()` reintenta por IA cada documento que las reglas dejaron con el
  placeholder `sin-clasificar` en el eje de dominio y/o en el de tipo de material — la sugerencia
  de la IA solo se aplica al eje que seguía en placeholder; un eje ya resuelto por reglas con
  confianza nunca se sobreescribe, aunque la IA sugiera algo distinto para ese eje en la misma
  respuesta. `DomainDocument.classified_by` pasa a `"ai"` si la IA cambió efectivamente algún eje,
  se queda en `"rules"` si no cambió nada (un único campo string sigue bastando).
- `src/doc_organize/context/reorganizer.py`/`mkdocs_generator.py`: la carpeta de tipo
  (`<dominio>/<tipo>/<stem>/` y el nav de `mkdocs.yml`) usa `DomainDocument.material_type`
  cuando está definido, o la extensión como hasta ahora.
- `src/doc_organize/web/routes/context.py`: `POST /api/projects/{name}/context` (REST y
  WebSocket) carga `taxonomy_manifest.md` automáticamente si existe; lo combina con
  `candidate_domains` en la misma petición devuelve `400` explícito. `ai_classification_enabled`
  ahora también tiene efecto en modo manifiesto: `_optional_ai_client()` construye
  `TaxonomyClassificationClient` (2 ejes) en vez de `DomainClassificationClient` (1 eje) cuando
  hay `taxonomy_manifest` — env vars de clasificación de 2 ejes sin definir se traduce en `400`
  explícito, igual criterio que ya existía para las de 1 eje. La página "Contexto"
  (`GET /projects/{name}/context`) consulta la config del proxy correspondiente al modo
  (manifiesto o no) para decidir si el checkbox de IA aparece habilitado.
- `src/doc_organize/web/templates/context.html.j2`: la página "Contexto" expone el modo
  manifiesto de taxonomía — aviso "Modo manifiesto de taxonomía activo" cuando
  `Context.taxonomy_manifest_used`, y cada fila de dominio se despliega para ver el tipo de
  material de cada documento (`DomainDocument.material_type_name`, o el slug derivado si el
  documento cayó en el placeholder `sin-clasificar`). Sin cambios en `web/routes/context.py`
  ni en el contrato REST/WebSocket — la plantilla ya recibía el `Context` completo.

- `src/doc_organize/context/taxonomy_template_registry.py` (nuevo): `TaxonomyTemplateRegistry` —
  biblioteca de plantillas de manifiesto de taxonomía reutilizables **entre proyectos**
  (`~/.doc_organize/taxonomy_templates/` por defecto, o ruta alternativa vía
  `doc_organize web --templates-path`), con fallback a plantillas empaquetadas de solo lectura
  (`sgi-iso27001`, `calidad`). Seleccionable por nombre al construir el contexto de un proyecto
  (`taxonomy_template_name`, selector en la página "Contexto"); el `taxonomy_manifest.md` local de
  un proyecto, si existe, sigue ganando siempre sobre cualquier plantilla.
- `src/doc_organize/ai/taxonomy_manifest_draft_client.py` (nuevo): `TaxonomyManifestDraftClient` +
  `POST /api/projects/{name}/context/taxonomy-manifest-draft` — a partir de una muestra de
  documentos ya convertidos (muestreo round-robin determinista por carpeta,
  `taxonomy_manifest_sampler.select_document_sample()`), pide a un LiteLLM Proxy que proponga un
  catálogo de dominios + tipos de material. Distinto de la Sub-fase B de clasificación (que elige
  DENTRO de un catálogo ya cerrado): aquí la IA propone el catálogo mismo. Endpoint de solo
  lectura — nunca persiste nada; el usuario revisa/edita el borrador antes de guardarlo.
- `src/doc_organize/auth/instance_secrets_store.py` (nuevo) + `web/routes/ai_settings.py`: panel
  `/admin/configuracion-ia` — ver/editar desde la web las 5 familias de credenciales de IA que
  antes solo eran configurables editando `.env` a mano. Cifradas en reposo con
  [Fernet](https://cryptography.io/en/latest/fernet/) (`DOC_ORGANIZE_SECRETS_KEY`, extra `[web]`);
  un secreto ya guardado nunca se reexpone (`GET` solo devuelve `masked_hint`, últimos 4
  caracteres). Precedencia store → `.env` → sin configurar. `PUT
  /api/projects/{name}/context/taxonomy-manifest` (nuevo) persiste por fin el borrador que
  "Proponer con IA" generaba pero nadie podía guardar hasta ahora. `/admin/plantillas-taxonomia`
  gana CRUD completo (crear/editar/borrar) sobre `TaxonomyTemplateRegistry`.

### Changed

- `src/doc_organize/core/exceptions.py`: `ProjectNotFoundError`/`ProjectAlreadyExistsError`
  construyen ahora su propio mensaje en `__init__(name: str)` a partir del nombre, en vez de que
  cada llamador repitiera el mismo f-string (cluster de literales duplicados, regla S1192) —
  cualquier código que las instanciara pasando un mensaje ya formateado debe pasar solo `name`.
- **Rediseño Tenant/Role/User** (breaking change en la API pública de `AuthStore`, ver
  `.ai/DECISIONS_LOG.md` Revisión 16 y `.ai/sessions/2026-09-11-tenant-role-user-redesign/`):
  `AuthStore` aprovisiona de fábrica, sin CLI previa, un tenant `"default"` + usuario `admin` al
  primer arranque (`must_change_password=True`, `is_instance_admin=True`); esa cuenta no puede
  completar `POST /login` en modo no-loopback mientras conserve la contraseña de fábrica.
  `create_tenant()` ya no aprovisiona ningún rol/usuario para tenants adicionales. `Role` deja de
  estar ligado a un tenant (`name` único **globalmente**): `create_role/get_role/update_role/
  delete_role/list_roles/can_access_project` pierden el parámetro `tenant_id`.
  `RoleNotFoundError`/`RoleAlreadyExistsError` pierden el parámetro `tenant_id` en su constructor.
  El acceso de escaneo de un rol no-admin pasa a ser implícito (`project.root_path` de cada
  proyecto en `project_names`); `GET /api/fs/browse` gana el parámetro opcional `project`. Nuevo
  `User.is_blocked` (bloquear invalida todas sus sesiones activas en la misma transacción) e
  `User.is_instance_admin` (nivel de instancia, independiente del `is_admin` de un rol; gestiona
  cualquier tenant desde la nueva pantalla `/admin/tenants` y es el único que puede tocar
  configuración de IA/plantillas de taxonomía, que pasan de `require_admin` a
  `require_instance_admin`). Nuevo subcomando CLI `user set-instance-admin`.

### Removed

- `src/doc_organize/core/models.py`: `Role.tenant_id` y `Role.allowed_scan_roots` (ver "Changed"
  arriba) — el acceso de escaneo de un rol restringido ya no se declara explícitamente, es
  implícito a la carpeta de sus proyectos permitidos.

### Fixed

- `src/doc_organize/context/context_builder.py`/`mkdocs_generator.py`: el `name`/`description`
  declarados por dominio y tipo de material en `taxonomy_manifest.md` ahora se reflejan en la
  tabla "Contexto", `context.json` y el nav de `mkdocs.yml` — antes se ignoraban y siempre se
  mostraba el slug derivado (p. ej. "Rrhh" en vez de "Recursos Humanos"), pese a que `name` es
  un campo obligatorio del manifiesto.
- `src/doc_organize/auth/auth_store.py`: las guardas de "último admin del tenant"
  (`delete_user`/`update_user`/`set_user_blocked`) bloqueaban también vaciar un tenant por
  completo eliminando/bloqueando/degradando a su único usuario restante, dejando `delete_tenant()`
  (que exige cero usuarios) inalcanzable para ese tenant. Ahora solo bloquean si dejarían a OTROS
  usuarios del tenant sin ningún admin.

## [0.8.0] - 2026-09-10

### Fixed

- `src/doc_organize/converter/converter.py`: dos fallos reales de conversión sin diagnóstico útil.
  Un `.docx`/`.html` cuyo `output_dir` vivía fuera del árbol escaneado terminaba con
  `[Errno 2] No such file or directory` al extraer imágenes (la ruta de salida arrastraba la
  jerarquía absoluta completa del disco de origen en vez de una relativa a la carpeta escaneada) y
  una excepción sin mensaje dejaba el documento en `ERROR` sin ninguna pista visible.
  `resolve_output_paths()` calcula ahora la ruta relativa a `scan_roots` (las carpetas indicadas al
  escanear), y `convert_document()` usa un mensaje de respaldo cuando `str(exc)` está vacío.
- `src/doc_organize/converter/converter.py`: dos causas adicionales del mismo tipo de fallo,
  encontradas al reprocesar los ficheros reales que motivaron el fix anterior. Un `MemoryError` (sin
  mensaje propio, por diseño de Python) al convertir un HTML muy grande (~60 MB, informe OWASP ZAP)
  seguía sin dar ninguna pista útil — ahora se reporta el tamaño del documento en el mensaje. Un
  fichero cuyo nombre termina en espacio antes de la extensión (p. ej. `"Anti SPAM correo Virtual
  Desk .docx"`) generaba una carpeta `img/<stem>/` sin ese espacio final (Windows lo normaliza al
  crearla, como último componente de la ruta) pero luego se referenciaba con el espacio al escribir
  una imagen dentro (ya como componente intermedio, sin normalizar), produciendo
  `[Errno 2] No such file or directory` — `resolve_output_paths()` ahora sanea con `rstrip(" .")`
  cada segmento de la ruta mirroreada (carpetas intermedias y nombre final).
- `src/doc_organize/web/templates/base.html.j2`: la tabla de la pestaña "Historial de ejecuciones"
  (Escanear) mostraba scroll horizontal — el contenedor `<main>` compartido por toda la app
  (`max-w-[720px]`) era más estrecho que las 7 columnas de la tabla. Ampliado a `max-w-[920px]`.
- `pyproject.toml`: el extra `ocr-gpu` instalaba `torch`/`torchvision`/`opencv-python` pero no
  `easyocr` en sí, el paquete que Docling realmente carga para el motor OCR acelerado por GPU —
  `pip install .[ocr-gpu]` seguido de `--use-ocr --use-gpu` fallaba con
  `EasyOCR is not installed`. Añadido `easyocr>=1.7` al extra (`docs/guides/installation.md` y
  `.ai/product.md` actualizados para reflejarlo).
- `src/doc_organize/web/templates/_shared_scripts.html.j2`: el explorador de carpetas del servidor
  ("Buscar…") no protegía contra respuestas de red desordenadas (navegar rápido por subcarpetas
  podía dejar la vista con datos de una carpeta distinta a la mostrada) ni contra doble clic en
  "Usar esta carpeta" durante una petición en curso. Añadido token de generación de petición y
  deshabilitado temporal del botón mientras se resuelve `onSelect`.
- `src/doc_organize/context/{domain_classifier,context_builder,reorganizer}.py`: `images_dir` de
  `ConversionResult` se perdía al construir `DomainDocument` y `Reorganizer._copy_document` nunca
  copiaba la carpeta `img/<stem>/` al destino reorganizado, así que MkDocs servía las imágenes de
  los documentos como rotas. Corregido en dos pasadas: propagar `images_dir` por `DomainDocument`/
  `Reorganizer`, y `web/routes/context.py::_gather_converted_documents` (que reconstruye
  `ConversionResult` desde `cache.db` recalculando `markdown_path`/`json_path`) recalculando también
  `images_dir` — no se persiste en `cache.db` ni en `document.json`, así que el primer fix por sí
  solo operaba sobre un `ConversionResult` que ya nacía sin él.

### Added

- `src/doc_organize/web/routes/downloads.py`: nuevo `GET /downloads/projects/{name}/export-preview`
  (`_compute_export_preview()`) — nº de ficheros y tamaño total en bytes que incluiría `export.zip`,
  sin generarlo; espeja las mismas tres fuentes que `_build_export_zip()` (`Conversión/`,
  `cache_export.json`, `DEDUP_REPORT.json`).
- `src/doc_organize/web/templates/_nav_macros.html.j2`: "Descargar export" muestra ahora esa
  estimación de tamaño/nº de archivos junto al botón (cargada vía `fetch` al `export-preview`) y,
  si el navegador soporta la File System Access API (`showDirectoryPicker`, Chrome/Edge en contexto
  seguro), permite elegir la carpeta de destino y escribe el ZIP ahí; en el resto de navegadores
  cae al comportamiento estándar (carpeta de descargas configurada del navegador).
- `src/doc_organize/core/models.py`: nuevos `ScanEventType.OCR_STARTED`/`OCR_FILE_STARTED`.
- `src/doc_organize/converter/ocr_scheduler.py`: `OCRScheduler.process_with_ocr()` gana un
  parámetro opcional `progress_callback` (no rompe compatibilidad — `None` por defecto), invocado
  justo antes de reconvertir cada documento con su índice/total.
- `src/doc_organize/scan/scan_command.py`: la segunda pasada de OCR informa ahora progreso en vivo
  en vez de todo de golpe al terminar el batch completo. Nuevo `_stream_ocr_batch()` lanza
  `OCRScheduler.process_with_ocr()` en una tarea paralela y retransmite `OCR_FILE_STARTED` por una
  cola según avanza cada documento; `_process_ocr()` emite `OCR_STARTED` (con el total de
  candidatos) antes de arrancar el batch.
- `src/doc_organize/web/templates/folder_selector.html.j2`: la pestaña "Escanear" muestra ahora una
  segunda barra de progreso (`#scan-ocr-progress`) dedicada a los ficheros en curso de OCR, análoga
  a la barra de conversión general ya existente — visible solo cuando hay candidatos a OCR en esta
  ejecución.
- `src/doc_organize/web/routes/admin.py`: la gestión de roles y usuarios pasa de una única página
  combinada (`GET /admin/users`) a dos páginas independientes — `GET /admin/roles` (nueva) y
  `GET /admin/users` — cada una con su propia entrada de menú, agrupadas bajo un apartado "Admin" en
  el sidebar (`base.html.j2`).
- `src/doc_organize/web/routes/admin.py`: `POST /api/users` acepta ahora
  `must_change_password: bool = False`; expuesto como checkbox "Debe cambiar contraseña" en
  `admin_users.html.j2` (antes solo alcanzable programáticamente, sin UI).
- `src/doc_organize/web/templates/admin_roles.html.j2`: "Raíces de escaneo permitidas" pasa de un
  `<textarea>` de texto libre a una lista gestionada con "Guardar carpeta" (ruta manual) y
  "Buscar…" (explorador de carpetas del servidor, reutilizando `GET /api/fs/browse`), con botón
  "Eliminar" por entrada.
- `src/doc_organize/ai/` (extra `ai`, nuevo — fase 2): monitorización de uso/coste de IA
  multi-fuente, sin funcionalidad de inferencia/proxying. `LiteLLMUsageClient.get_usage()` consulta
  el spend de una virtual key de un LiteLLM Proxy externo (`GET /key/info`);
  `GitHubCopilotUsageClient.get_usage()` consulta el consumo de "premium requests" de un plan
  Copilot Pro individual vía la API oficial de Billing Usage de GitHub
  (`GET /users/{username}/settings/billing/premium_request/usage`, sin tocar el endpoint interno de
  completions de Copilot). Ambos devuelven `UsageSnapshot`/`UsageLineItem`
  (`src/doc_organize/core/models.py`) y cumplen el protocolo estructural `UsageSource`
  (`src/doc_organize/ai/usage_source.py`) sin herencia compartida. Nuevas excepciones
  `UsageSourceError`/`UsageSourceAuthError`/`UsageSourceConnectionError`
  (`src/doc_organize/core/exceptions.py`).
- `src/doc_organize/context/` (paquete nuevo, extra `context`): organización documental por
  dominios. `ContextBuilder.build()` clasifica los documentos ya convertidos de un proyecto en dos
  sub-fases — `DomainClassifier` (Sub-fase A, reglas sobre `chunks`/`title` del `.json` de
  conversión, catálogo predefinido o descubrimiento por carpeta) y, opt-in vía
  `ai_classification_enabled`, un fallback por IA (Sub-fase B, `DomainClassificationClient` en
  `src/doc_organize/ai/`) que solo elige entre el catálogo ya confirmado por la Sub-fase A —
  ninguna de las dos inventa un dominio nuevo. `Reorganizer.reorganize()` copia original + `.md` +
  `.json` de cada documento clasificado a `<output_folder_name>/<dominio>/<tipo>/<stem>/` (nunca
  mueve, limpia copias huérfanas de dominios/documentos ya no vigentes en cada reconstrucción, y
  valida todos los artefactos antes de tocar disco para no destruir una reconstrucción anterior si
  falla a mitad). `MkDocsGenerator.generate()` escribe `mkdocs.yml` + `index.md` usando
  `organizado/` como `docs_dir` directamente. `ContextRegistry` persiste `context.json` +
  `domains/<slug>/{DOMAIN.md,index.json}` (mismo patrón que `ProjectRegistry`), preservando el
  texto editado a mano en `DOMAIN.md` entre reconstrucciones.
- `src/doc_organize/ai/domain_classification_client.py`: `DomainClassificationClient` (Sub-fase B)
  + `litellm_classification_config_from_env()` — habla `chat/completions` de un LiteLLM Proxy
  (config propia `LiteLLMClassificationConfig`, no comparte credenciales con `LiteLLMUsageConfig`);
  el dominio devuelto siempre se valida contra el catálogo antes de propagarlo. Nuevas excepciones
  `DomainClassificationError`/`AuthError`/`ConnectionError`.
- `src/doc_organize/web/routes/context.py`: `GET /projects/{name}/context` (página),
  `POST`/`GET /api/projects/{name}/context` (construir/ver) — rechaza con `409` si hay otra
  operación en curso para el proyecto, con `400` si se activa la IA sin
  `DOC_ORGANIZE_LITELLM_CLASSIFICATION_BASE_URL`/`_VIRTUAL_KEY` configuradas.
- `deploy/litellm/{docker-compose.yml,config.yaml.example,.env.example}` + guía
  [`docs/guides/litellm_proxy_setup.md`](docs/guides/litellm_proxy_setup.md): despliegue local del
  LiteLLM Proxy que requiere la Sub-fase B (proxy + Postgres, virtual key dedicada).
- `src/doc_organize/context/mkdocs_generator.py`: construir el contexto ejecuta ahora `mkdocs build`
  a disco (si `mkdocs` está instalado) en vez de dejar solo `mkdocs.yml` sin construir.
  `output_folder_name` es elegible en la primera construcción de un proyecto (validado contra path
  traversal y contra nombres ya reservados por otros subsistemas) y queda fijo hasta que se elimina
  el contexto por completo — nuevo `DELETE /api/projects/{name}/context`, con confirmación explícita
  en la UI — así se puede elegir otra carpeta sin dejar copias huérfanas. La página de Contexto avisa
  si LiteLLM Proxy está configurado antes de que el usuario intente activar la Sub-fase B.
- `src/doc_organize/web/routes/context.py`: nuevo `GET /projects/{name}/context/site[...]` para
  visualizar el sitio MkDocs ya construido de cualquier proyecto, independiente del flujo de
  build/reconstruir contexto, con el mismo control de acceso por tenant/rol que el resto de la app
  (`require_project_access`). Nunca se dispara automáticamente tras un build — el usuario lo abre
  desde el enlace "ver documentación generada", visible solo cuando `mkdocs_site_built` es `True`.
- `src/doc_organize/web/templates/context.html.j2`: "Reconstruir/Construir contexto" y "Eliminar
  contexto" muestran ahora el mismo semáforo de 3 luces que Escanear/Duplicados
  (Inicio/Ejecución/Finalización, rojo en error), con progreso real vía dos WebSocket nuevos
  (`/context/build`, `/context/delete`) que retransmiten cada paso de
  `ContextBuilder`/`Reorganizer`/`MkDocsGenerator` — incluida una barra numérica X/Y para la
  clasificación por IA y la copia de documentos. El checkbox de "Clasificación asistida por IA" se
  deshabilita (y se fuerza desmarcado) cuando LiteLLM Proxy no está configurado, incluso si un build
  anterior lo había dejado activo.

### Changed

- `src/doc_organize/web/templates/dashboard.html.j2`, `admin_roles.html.j2`, `admin_users.html.j2`,
  `project_selector.html.j2`: el helper `postJson`/`apiError` y el panel "explorador de carpetas
  del servidor" (antes duplicados inline en cada plantilla, incluyendo una implementación
  independiente en `project_selector.html.j2` con `createFolderBrowser()`) se extraen a
  `_shared_scripts.html.j2` (JS, `initFolderBrowser(idPrefix, onSelect)`) y
  `_folder_browser_macros.html.j2` (macros Jinja, `class_override` opcional para preservar las
  clases Tailwind propias de "Mover"/"ubicación al crear proyecto"); sin cambio de comportamiento
  observable — incluida la diferencia real de cerrar o no el panel tras seleccionar (resuelta con
  un segundo argumento `close()` que cada página invoca o ignora según su flujo).
- `src/doc_organize/web/dependencies.py`: la autenticación y el lock de los WebSocket de proyecto
  (antes duplicados entre `scan.py` y `context.py`, con textos ya divergentes entre sí) se
  centralizan aquí, reutilizados por los WS de escaneo, deduplicación y, ahora, construir/eliminar
  contexto.
- `src/doc_organize/web/templates/_semaforo_macros.html.j2` (nuevo): el HTML/JS del semáforo de 3
  luces (antes triplicado entre `folder_selector.html.j2`, `duplicates_resolver.html.j2` y
  `context.html.j2`) se extrae a esta macro común; sin cambio de comportamiento observable
  (verificado en navegador real con Playwright en las 3 páginas).

## [0.7.0] - 2026-09-03

### Added

- `src/doc_organize/core/models.py`: `ScanRunReport` gana `discovery_duration_seconds`/
  `total_conversion_seconds` (ambos opcionales — `None` en históricos previos a estos campos,
  para no romper la carga de líneas ya escritas en `SCAN_HISTORY.jsonl`). Nuevo `DedupEventType`
  (`started`/`duplicates_found`/`group_started`/`group_resolved`/`completed`) y `DedupEvent`,
  mismo patrón que `ScanEventType`/`ScanEvent`, emitidos por `ScanCommand.deduplicate_streaming()`.
- `src/doc_organize/scan/scan_command.py`: el payload de `FILE_CONVERTED`/`OCR_PROCESSED` gana
  `duration_seconds` (ya calculado por `ConversionResult`, antes descartado); el de `SCANNED` gana
  `discovery_duration_seconds` (ya calculado por `DocumentScanner.scan_folders()`, antes descartado).
  `ScanSummary` acumula ambos (`total_conversion_seconds`, `discovery_duration_seconds`) y los
  refleja en `render()` (CLI) y en el evento `COMPLETED`.
- `src/doc_organize/dedup/deduplication.py`: `DeduplicationManager` gana `move_group()` (mueve los
  descartados de un único grupo) y `finalize_report()` (persiste `DEDUP_REPORT.json`/
  `DEDUP_HISTORY.jsonl`), ambos públicos — `resolve_duplicates()` pasa a componerlos.
- `src/doc_organize/web/routes/scan.py`: nuevo WebSocket `WS /api/projects/{name}/scan/deduplicate`,
  retransmitiendo cada `DedupEvent` en vivo (progreso por grupo de duplicados detectado/movido) —
  mismo patrón que el WebSocket de escaneo.
- `src/doc_organize/web/templates/duplicates_resolver.html.j2`: la pestaña "Buscar duplicados"
  muestra ahora una barra de progreso en vivo por grupo ("Moviendo grupo X/Y…") y la duración de la
  ejecución, en vez de un semáforo que solo simulaba "en ejecución" sobre una única llamada bloqueante.
- `src/doc_organize/web/templates/folder_selector.html.j2`: la pantalla "Escanear" muestra ahora la
  duración de descubrimiento de ficheros y de conversión acumulada, tanto en la última ejecución
  (en vivo y tras recargar) como en cada fila del histórico de ejecuciones.
- `src/doc_organize/core/constants.py`: `DEDUP_REPORT_JSON_NAME` (`DEDUP_REPORT.json`),
  `DEDUP_HISTORY_JSONL_NAME` (`DEDUP_HISTORY.jsonl`) — nombres de fichero de deduplicación
  centralizados, mismo patrón que `SCAN_HISTORY_JSONL_NAME`/`SCAN_ERRORS_HISTORY_JSONL_NAME`.

### Changed

- `src/doc_organize/web/routes/scan.py`: `_authorize_scan_websocket` renombrado a
  `_authorize_project_websocket` — ahora compartido por los WebSocket de escaneo y de deduplicación.
- `src/doc_organize/dedup/deduplication.py`, `src/doc_organize/web/routes/downloads.py`,
  `src/doc_organize/web/routes/duplicates.py`, `src/doc_organize/main.py`: los literales
  `"DEDUP_REPORT.json"`/`"DEDUP_HISTORY.jsonl"`/`"duplicados"` pasan a usar las constantes
  centralizadas de `core/constants.py` (sin cambio de valor ni de comportamiento).

### Removed

- `src/doc_organize/scan/scan_command.py`: `ScanCommand.deduplicate()` eliminado — sustituido por
  `deduplicate_streaming()` (async generator con progreso, ver "Added"). Sin variante síncrona de
  resumen final: los llamadores que solo necesitan el resumen (CLI) consumen el generador y se
  quedan con su evento `COMPLETED`.
- `src/doc_organize/web/routes/scan.py`: `POST /api/projects/{name}/scan/deduplicate` eliminado —
  sustituido por el WebSocket `WS /api/projects/{name}/scan/deduplicate` (ver "Added").

## [0.6.0] - 2026-09-03

### Added

- `src/doc_organize/core/models.py`: `DeduplicationReport` gana `started_at`/`duration_seconds`
  (ambos opcionales — `None` en históricos previos a este campo, para no romper la carga de líneas ya
  escritas en `DEDUP_HISTORY.jsonl`).
- `src/doc_organize/dedup/deduplication.py`: `DeduplicationManager.resolve_duplicates()` acepta un
  nuevo parámetro opcional `started_at: datetime | None = None` — cuando se pasa, calcula
  `duration_seconds` cubriendo desde ahí hasta que termina la resolución.
- `src/doc_organize/scan/scan_command.py`: `DeduplicationSummary` gana `duration_seconds`;
  `ScanCommand.deduplicate()` captura `started_at` antes de re-escanear/detectar duplicados, para que
  la duración cubra la operación completa de "Buscar duplicados" (mismo criterio que
  `duration_seconds` en `ScanSummary`/`ScanRunReport` para "Escanear").
- `src/doc_organize/web/routes/scan.py`: `DeduplicateFoldersResponse` gana `duration_seconds`.
- `src/doc_organize/web/routes/duplicates.py`: el formulario interactivo de resolución
  (`POST /api/projects/{name}/duplicates/resolve`) también captura y persiste `started_at`/
  `duration_seconds`, mismo criterio que la acción masiva "Buscar duplicados".
- `src/doc_organize/web/templates/duplicates_resolver.html.j2`: la pantalla "Duplicados" muestra ahora
  la duración de la última ejecución de "Buscar duplicados" (banner) y de cada ejecución del histórico,
  reutilizando el filtro Jinja `format_duration` ya existente.
- `src/doc_organize/core/models.py`: nuevo `ScanEventType.FILE_STARTED`, emitido por
  `ScanCommand._convert_documents()` justo antes de convertir cada documento, con
  `{"path", "index", "total"}` (`total` = ficheros a convertir en esta ejecución).
- `src/doc_organize/scan/scan_command.py`: el payload del evento `SCANNED` gana `to_process` (total
  real de ficheros que se van a convertir, distinto de `scanned`/`new + modified`: también incluye
  reintentos de ficheros en `ERROR` sin cambios).
- `src/doc_organize/web/templates/folder_selector.html.j2`: la pantalla "Escanear" muestra ahora una
  barra de progreso en vivo con "Procesando X/Y: nombre_de_fichero" mientras el escaneo corre, y un
  mensaje final ("Completado: N fichero(s) procesado(s)." o "Sin ficheros nuevos que convertir."); el
  registro JSON detallado de eventos pasa a un `<details>` colapsado ("Resultado del escaneo") en vez
  de ser el elemento principal de la pantalla.

## [0.5.0] - 2026-09-03

### Added

- `src/doc_organize/utils/date_format.py`: nuevo módulo `format_datetime(value, pattern=None, tz_name=None)` /
  `format_duration(seconds)`, registrados como filtros Jinja (`web/templating.py`) — centraliza cómo se
  muestran al usuario los timestamps ISO 8601 UTC que genera el resto del proyecto. Parametrizable vía las
  variables de entorno `DOC_ORGANIZE_DATE_FORMAT` / `DOC_ORGANIZE_TIMEZONE` (mismo patrón que
  `utils/logging.py`); por defecto, formato español (`dd/mm/aaaa HH:MM:SS`) y zona horaria de España
  (`Europe/Madrid`, con cambio automático de horario de verano/invierno).
- `src/doc_organize/core/models.py`: nuevo modelo `ScanRunReport` (`scan_run_id`, `started_at`,
  `finished_at`, `duration_seconds`, `total_scanned`, `completed`) — histórico de duración de ejecuciones
  de escaneo.
- `src/doc_organize/scan/scan_history_store.py`: nuevo store JSONL append-only
  (`append_scan_run(history_path, report)` / `list_scan_runs(history_path)`), exportado desde
  `doc_organize.scan`. Mismo patrón que `SCAN_ERRORS_HISTORY.jsonl`/`DEDUP_HISTORY.jsonl`, pero registra
  **toda** ejecución (completada o no), no solo las que producen error.
- `src/doc_organize/core/constants.py`: `SCAN_HISTORY_FOLDER_NAME` (`historial_escaneo`),
  `SCAN_HISTORY_JSONL_NAME` (`SCAN_HISTORY.jsonl`).
- `src/doc_organize/scan/scan_command.py`: `ScanCommand.run()`/`run_streaming()` aceptan un nuevo
  parámetro opcional `history_log_path: Path | None = None`; `ScanSummary` incluye `duration_seconds`
  (también en el resumen impreso por el CLI, línea "Tiempo de ejecución: …"). Cada ejecución —completada
  o interrumpida por una excepción— se registra en el histórico con `completed=True`/`False`.
- `src/doc_organize/web/routes/scan.py` / `web/templates/folder_selector.html.j2`: la pantalla "Escanear"
  muestra ahora la duración de la última ejecución, y una nueva pestaña "Historial de ejecuciones" lista
  cada ejecución registrada (inicio, fin, duración, documentos escaneados, si terminó o se interrumpió).
- `pyproject.toml`: nueva dependencia `tzdata` (requerida por `zoneinfo` para resolver zonas horarias
  IANA como `Europe/Madrid` en Windows).
- `scripts/build_docs_zip.py`: nuevo script para empaquetar la documentación compilada como ZIP
  con checksums SHA256 para distribución offline. Genera:
  - `dist/doc_organize-docs-{version}.zip` (sitio MkDocs completo comprimido)
  - `dist/doc_organize-docs-{version}.zip.sha256` (checksum individual)
  - `dist/CHECKSUMS.txt` (histórico de todas las builds)
- `.github/workflows/docs-zip-release.yml`: nueva automatización que en cada push a `main`/`develop`
  que afecte `docs/`, `mkdocs.yml` o `pyproject.toml`:
  1. Construye documentación con `mkdocs build --strict`
  2. Genera ZIP con `scripts/build_docs_zip.py`
  3. Crea GitHub Release con tag `docs-v{version}` y adjunta ZIP + checksums
  4. Publica en [Releases](https://github.com/fmanza/doc_organize/releases)

**Features (documentación offline):**
- ✅ Descarga offline de documentación completa con búsqueda
- ✅ Verificación de integridad por SHA256 (portable, compatible con `sha256sum -c`)
- ✅ Histórico de builds en `CHECKSUMS.txt` para auditoría
- ✅ GitHub Artifacts (retención 30 días) para CI/CD
- ✅ Error handling + validaciones (cross-platform, Python 3.11+)

**Uso:**
```bash
# Manual (local)
python scripts/build_docs_zip.py
python scripts/build_docs_zip.py --no-build  # rezip site/ existente

# Automático (CI/CD)
# En cada push que toque docs/ → GitHub Release automático
```

### Changed

- `web/templates/dashboard.html.j2`, `project_selector.html.j2`, `duplicates_resolver.html.j2`,
  `scan_errors.html.j2`: los timestamps ISO 8601 UTC que antes se mostraban crudos ahora pasan por el
  filtro `format_datetime` (formato español/España por defecto, configurable — ver `date_format.py`
  arriba).

### Fixed

- `format_datetime()` degrada a mostrar el valor original (en vez de lanzar una excepción y tumbar la
  página) ante un timestamp no parseable o una zona horaria mal configurada — mismo criterio de
  tolerancia a datos corruptos que ya aplican `load_error_history`/`_load_dedup_history`.
- La persistencia del histórico de duración de ejecuciones se realiza ahora **antes** de emitir el evento
  `COMPLETED` (no después, en un `finally`): evita una carrera intermitente con la desconexión del cliente
  WebSocket, que cierra la conexión en cuanto recibe ese evento.
- Un fallo de E/S al escribir el histórico de tiempos de escaneo o el histórico de errores de escaneo
  (permiso denegado, disco lleno…) ya no aborta un escaneo que por lo demás terminó con éxito — ambas
  escrituras son ahora best-effort (se loguea un warning en vez de propagar la excepción).

---

## [0.4.0] - 2026-08-31

⚠️ **Rompe contratos públicos** (ver "Removed"/"Changed"): firma de `ScanCommand`, flags del CLI
`scan`, payload del WebSocket de escaneo y el enum `ScanEventType`. Sin release publicado de
`doc_organize` hasta la fecha — no se ofrece guía de migración formal, solo el detalle de cada
cambio abajo.

### Added

- `src/doc_organize/scan/scan_command.py`: nuevo método `ScanCommand.deduplicate(paths,
  duplicates_dir, folders_json) -> DeduplicationSummary` — busca y mueve duplicados de forma
  independiente al escaneo, a petición explícita del usuario. Nuevo dataclass
  `DeduplicationSummary` (`groups_found`, `moved`, `warnings`), exportado desde `doc_organize.scan`.
- `src/doc_organize/main.py`: nuevo subcomando CLI `deduplicate --paths ... [--project ...]
  [--duplicates-dir ...]`, con su propia resolución de rutas (`_resolve_dedup_paths`) — no exige
  `--output-dir`/`--cache-file` como `scan`, porque no convierte ni cachea nada.
- `src/doc_organize/web/routes/scan.py`: nuevo `POST /api/projects/{name}/scan/deduplicate` —
  equivalente web del subcomando CLI, sobre todas las carpetas guardadas del proyecto.
- `src/doc_organize/dedup/deduplication.py`: `DeduplicationManager.resolve_duplicates()` añade
  además una línea a `duplicados/DEDUP_HISTORY.jsonl` (JSON Lines, append-only) por cada ejecución
  — histórico incremental y consultable, a diferencia de `DEDUP_REPORT.json` (que solo refleja la
  última). Se registra toda ejecución, incluso sin duplicados encontrados.
- `src/doc_organize/web/templates/folder_selector.html.j2`: botón "Buscar duplicados" (menú
  Escaneo) — "Escanear" nace deshabilitado y solo se habilita tras una ejecución exitosa de
  "Buscar duplicados" en la misma visita a la página (gate de cliente, sin persistencia entre
  visitas; no sustituye ningún control de seguridad existente).
- `src/doc_organize/web/routes/duplicates.py` / `duplicates_resolver.html.j2`: sección "Histórico
  de deduplicaciones" — lista todas las ejecuciones registradas en `DEDUP_HISTORY.jsonl`, cada una
  con su propio detalle de archivos (conservado/movido), en un bloque colapsable
  (`<details>`/`<summary>` nativo, sin JavaScript de terceros). El buscador y el contador de la
  página cubren los grupos de todas las ejecuciones, no solo la más reciente.
- `src/doc_organize/core/constants.py`: `SCAN_FOLDERS_JSON_NAME` — nombre centralizado del fichero
  `folders.json`, usado por `main.py`, `web/routes/scan.py` y `web/routes/duplicates.py`.

### Changed

- `src/doc_organize/web/routes/scan.py`: el WebSocket `/api/projects/{name}/scan` ya no acepta
  `paths` del cliente — resuelve siempre todas las carpetas guardadas del proyecto
  (`ScannedFoldersStore`) del lado servidor. `mark_used()` ahora marca solo las rutas ya validadas
  por `FolderValidator`, no las carpetas guardadas sin validar (evita marcar como usada — y por
  tanto no eliminable — una carpeta que ya no existe en disco).
- `src/doc_organize/web/routes/duplicates.py`: la sección "Duplicados ya resueltos" desaparece
  como bloque independiente — su contenido pasa a ser, simplemente, el detalle de la ejecución más
  reciente dentro de "Histórico de deduplicaciones". "Última deduplicación" se deriva ahora de
  `DEDUP_HISTORY.jsonl` (primera entrada) en vez de leer `DEDUP_REPORT.json` aparte — elimina una
  posible inconsistencia entre ambas lecturas si un fallo interrumpe la escritura entre los dos
  ficheros. `DEDUP_REPORT.json` se sigue escribiendo en disco sin cambios (contrato externo).
- `src/doc_organize/web/templates/duplicates_resolver.html.j2`: al resolver un conflicto desde el
  formulario interactivo, la página se refresca (antes solo mostraba un texto de resultado sin
  actualizar el estado de pendientes/histórico).
- Lecturas de fichero en `web/routes/duplicates.py` (histórico, último reporte, re-escaneo de
  duplicados pendientes) pasan a ejecutarse en un hilo aparte (`asyncio.to_thread`) para no
  bloquear el bucle de eventos — relevante porque `DEDUP_HISTORY.jsonl` crece sin límite durante la
  vida del proyecto.

### Removed

- `src/doc_organize/scan/scan_command.py`: `ScanCommand.run()`/`run_streaming()` pierden los
  parámetros `deduplicate: bool` y `duplicates_dir: Path` — la deduplicación ya no forma parte del
  pipeline de escaneo (ver `deduplicate()` en "Added").
- `src/doc_organize/main.py`: `scan` pierde los flags `--deduplicate` y `--duplicates-dir`.
- `src/doc_organize/core/models.py`: `ScanEventType.DEDUPLICATED` eliminado del enum — el escaneo
  ya no emite ningún evento de deduplicación (`deduplicate()` no emite `ScanEvent`, devuelve un
  `DeduplicationSummary` de una sola vez).

## [0.3.0] - 2026-08-31

### Added

- `src/doc_organize/web/routes/duplicates.py` /
  `src/doc_organize/web/templates/duplicates_resolver.html.j2`: la página
  "Revisar Duplicados" ahora incluye un buscador de filtrado instantáneo en
  cliente (por nombre de archivo o carpeta, sin round-trip al servidor), muestra
  la carpeta contenedora y el tamaño legible (`1.5 MB`) de cada documento en una
  tabla en vez de una lista de radios en texto plano, añade una sección de
  solo lectura "Duplicados ya resueltos" con el detalle de los grupos que un
  escaneo previo con "Deduplicar" activado ya movió automáticamente (lee
  `duplicados/DEDUP_REPORT.json`), y un contador que se actualiza a
  "X de Y grupo(s)." mientras el filtro está activo (suma pendientes + ya
  resueltos). Sin cambios en los modelos Pydantic ni en las rutas JSON
  existentes (`GET`/`POST /api/projects/{name}/duplicates...`).
- `src/doc_organize/web/routes/cache.py` /
  `src/doc_organize/web/templates/cache_viewer.html.j2`: misma mejora de
  visualización aplicada a la página "Caché" — buscador de filtrado instantáneo
  en cliente (por nombre de archivo o carpeta) y columnas Archivo/Carpeta
  separadas en vez de la ruta completa en una sola celda; el contador de
  entradas se actualiza a "X de Y entradas." mientras el filtro está activo. Sin
  cambios en `CacheEntryResponse`/`CacheListResponse` ni en las rutas JSON.

### Fixed

- `src/doc_organize/web/routes/duplicates.py`: la página "Revisar Duplicados"
  ya no muestra el mensaje ambiguo "No se detectaron duplicados" cuando un
  escaneo previo con "Deduplicar" activado ya había resuelto y movido los
  duplicados fuera de las carpetas escaneadas — un re-escaneo en vivo no podía
  encontrarlos y el mensaje contradecía lo que el propio escaneo acababa de
  informar. Ahora se explica el porqué y se lista su detalle (ver Added).
- `src/doc_organize/web/routes/duplicates.py`: un `duplicados/DEDUP_REPORT.json`
  truncado o corrupto (p. ej. por un proceso interrumpido a mitad de escritura)
  ya no produce un error 500 permanente en la página — se ignora y se degrada
  al mismo comportamiento que si el fichero no existiera.

## [0.2.0] - 2026-08-29

### Added

- `Role.allowed_scan_roots` (revisión de seguridad, revisión 9 roles y gestión de
  usuarios): un rol no-admin ahora solo puede escanear las raíces del sistema de
  archivos que un admin le haya asignado explícitamente vía `/api/roles` o
  `/admin/users`. Sin raíces configuradas, no puede escanear ninguna carpeta
  externa. Los roles `is_admin` no se ven afectados (siguen sin restricción).
  - `src/doc_organize/core/models.py`: campo `Role.allowed_scan_roots`.
  - `src/doc_organize/auth/auth_store.py`: tabla `role_scan_roots`,
    `AuthStore.create_role()`/`update_role()`/`get_role()`/`list_roles()`.
  - `src/doc_organize/web/routes/admin.py`: `CreateRoleRequest`/`UpdateRoleRequest`/
    `RoleResponse` incluyen `allowed_scan_roots`.
  - `src/doc_organize/web/templates/admin_users.html`: formulario de raíces de
    escaneo permitidas.
- `LoginRateLimiter` (`src/doc_organize/web/auth.py`): bloquea `POST /login`
  durante 60s tras 5 fallos consecutivos para el mismo (tenant_id, username) —
  mitiga la fuerza bruta sobre el usuario `admin`/`admin` de bootstrap.
  Constantes `LOGIN_MAX_ATTEMPTS`/`LOGIN_LOCKOUT_SECONDS` en
  `src/doc_organize/core/constants.py`.

### Fixed

- `src/doc_organize/web/routes/scan.py`: el WebSocket
  `/api/projects/{name}/scan` rechaza (`close 1008`) cualquier ruta fuera de las
  `allowed_scan_roots` del rol de la sesión — antes, un rol restringido a
  `project_names` concretos podía igualmente escanear cualquier ruta legible por
  el proceso servidor (incluyendo proyectos de otros tenants), evadiendo por
  completo esa restricción.
- `src/doc_organize/web/routes/auth.py`: la cookie de sesión
  (`doc_organize_session`) se marca `Secure` cuando la petición de `/login` llega
  por HTTPS — antes nunca se marcaba, permitiendo que viajara en claro sobre HTTP
  en un despliegue no-loopback sin TLS en el propio proceso.

## [0.1.0] - Fase 1

Base inicial: CLI + interfaz web multi-tenant (scan, dedup, caché, auth por
sesión), sin este archivo de changelog (añadido en 0.2.0).
