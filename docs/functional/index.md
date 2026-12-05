# Funcionalidad por módulo

Organizados por capa, de fundacional a orquestación — ver
[Arquitectura](../api/index.md) para el diagrama y la explicación de las capas.

## Nivel 1 — Fundacional

### `core/`

Modelos Pydantic compartidos (`DocumentMetadata`, `Project`, `CacheEntry`,
`ScanEvent`, etc.), excepciones (`DocOrganizeError` y sus subclases) y constantes
(extensiones soportadas, límites de nombre, nombres de carpetas y ficheros). No depende de ningún otro módulo del paquete.

### `utils/`

`hash_utils.hash_file()` — única fuente de verdad para SHA-256 (async, lectura por
bloques). `path_utils.safe_path_join()` — construcción de rutas segura contra path
traversal, usada en cualquier sitio que combine una ruta base con un segmento
elegido por el usuario. `logging.get_logger()` — logging estructurado en JSON.

## Nivel 2 — Servicios independientes

### `validators/`

`FolderValidator` (REQ-001): valida un conjunto de carpetas de entrada (sin
redundancia entre ellas). `ProjectValidator` (REQ-008): valida y normaliza (NFC)
nombres de proyecto — caracteres prohibidos, nombres reservados de Windows,
longitud.

### `scanner/`

`DocumentScanner` (REQ-002): recorre carpetas recursivamente, descubre documentos
de extensión soportada y calcula su hash SHA-256 de forma concurrente. No sigue
symlinks (se tratan como nodo opaco).

### `converter/`

`DocumentConverter` (REQ-003): convierte un documento a Markdown + JSON con
Docling, replicando la estructura de carpetas de origen bajo el directorio de
salida. `OCRScheduler` (REQ-004): detecta si un documento necesita OCR (sin capa
de texto nativa — `confidence.parse_score` es `NaN`) y lo reprocesa bajo demanda,
en CPU (RapidOCR) o GPU (EasyOCR, extra `ocr-gpu`).

### `dedup/`

`DeduplicationManager` (REQ-005): detecta duplicados exactos (mismo hash),
conflictos de versión (mismo nombre base, hash distinto) y, opcionalmente, nombres parecidos, y mueve los documentos
descartados a una carpeta separada preservando su estructura, con una auditoría
(`DEDUP_REPORT.json`). Soporta que el llamante elija qué documento conservar por
grupo (`DuplicateGroup.user_choice`) — una interfaz (p. ej. doc_organize_web) lo usa para dar control al
usuario antes de mover nada. `ContentDuplicateFinder` (2.2.0) busca duplicados por contenido sobre el texto ya
convertido (mismo contenido y, con la tarea de IA `dedup`, contenido parecido); esos grupos nunca se resuelven solos.
Ver [Deduplicación](dedup.md).

### `cache/`

`CacheManager` (REQ-006): caché transaccional de hashes en SQLite (modo WAL),
permite lecturas concurrentes durante escrituras. Clasifica cada documento como
nuevo, modificado o sin cambios frente a la última pasada.

### `projects/`

`ProjectRegistry` (REQ-008): crea, lista y abre proyectos — cada uno con su propia
carpeta de conversión, caché y duplicados bajo una ubicación elegida por el
usuario. Registro en `~/.doc_organize/projects.json`, escritura atómica. Sin
tenants desde 1.0.0: el nombre es único en todo el registro.

## Nivel 3 — Orquestación

### `scan/`

`ScanCommand`: orquesta dos acciones independientes usando los servicios de
Nivel 2, sin cambiar ninguno de sus contratos. La usan el CLI (`main.py`) y
doc_organize_web — no pertenece a ninguno de los dos.

- `run()`/`run_streaming()`: escaneo + diff de caché + conversión + OCR
  opcional. `run()` devuelve solo el resumen final (uso del CLI);
  `run_streaming()` emite progreso incremental por evento (para retransmitirlo,
  p. ej. por WebSocket). Ya no deduplica.
- `deduplicate_streaming()`: busca y mueve duplicados, a petición explícita del
  usuario (subcomando `deduplicate` en el CLI), emitiendo progreso por grupo
  (mismo criterio que `run_streaming()`).

### `export/`

ZIP y Excel de un proyecto, Excel de documentos del contexto y paquete para IA — ver [Exportación](export.md).

### `main.py` (CLI)

Punto de entrada (`python -m doc_organize ...`): subcomandos `project`, `scan`,
`deduplicate` y `export`. Los subcomandos `web`, `tenant` y `user` se retiraron en
1.0.0 (L-11): ver [doc_organize_web](https://github.com/fmanza/doc_organize_web).

## Organización documental, IA y diagnóstico (2.x)

`context/` y `diagnostics` son Nivel 3 (orquestación), `ai/` Nivel 2 y `security/` Nivel 1; ver el diagrama de la
[Arquitectura](../api/index.md).

### `context/`

`ContextBuilder`, `Reorganizer` y `SiteGenerator`: clasifican los documentos convertidos por ejes (reglas, decisiones
de personas, semántica e IA), los copian a una carpeta reorganizada y generan un sitio navegable, también sin conexión —
ver [Organización documental](context.md). Decisiones, cola de revisión, evaluación, agentes y versiones (2.0.0): ver
[Revisión y calidad de la clasificación](revision_clasificacion.md).

### `ai/`

`LlmClient` (2.0.0): cliente único de IA a través de un LiteLLM Proxy, con ajustes por tarea (`classify`, `enrich`,
`taxonomy_design`, `agent`, `embed` y, desde 2.2.0, `dedup`), prompts versionados, caché de resultados y redacción de
credenciales antes de enviar nada. `AgentRunner`: agentes con herramientas y topes. `LiteLLMUsageClient`: consulta del
gasto en LiteLLM (GitHub Copilot, obsoleto desde 2.1.0, se retiró en 3.0.0) — ver [Monitorización de uso IA](ai_usage_monitoring.md).

### `security/`

`redact_credentials`/`scan_credentials` (1.7.0): redactan contraseñas, tokens y claves del texto antes de que salga
hacia la IA, el sitio o el paquete para IA. `neutralize_untrusted_markdown` (2.0.0): desactiva el contenido activo de
las páginas del sitio sin conexión.

### `diagnostics`

`check_environment` (2.0.0): diagnóstico del entorno (Python, Docling y sus modelos, extras, GPU, LibreOffice,
Zensical y, opcionalmente, los modelos de IA) — ver [Diagnóstico del entorno](diagnostics.md).
