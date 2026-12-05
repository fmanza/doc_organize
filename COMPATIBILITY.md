# Compatibilidad

Tabla de compatibilidad por versión de `doc_organize`. Generada a partir del historial real de
`pyproject.toml` (`git log --follow -- pyproject.toml`), no de la memoria/documentación —
`doc_organize` no tiene releases publicados en PyPI ni GitHub Releases todavía (ver
`CHANGELOG.md`): todas las versiones listadas son estados internos del repositorio, no paquetes
instalables desde fuera.

> **Nota (2026-10-31)**: desde la 0.9.3 hay wheel y sdist publicados en GitHub Releases; las versiones
> anteriores siguen siendo estados internos del repositorio.

> **Nota de corrección (2026-09-10)**: esta tabla llevaba desde 0.4.0 sin una fila nueva pese a que
> `pyproject.toml` ya iba por 0.7.0 — 3 versiones de diferencia. Las filas 0.5.0/0.6.0/0.7.0 se han
> reconstruido ahora verificando `git show <commit-de-bump>:pyproject.toml` de cada una (mismas
> cotas que 0.4.0 en los tres casos, sin cambios) al cerrar la 0.8.0.

> **Nota de corrección (2026-11-14)**: faltaban las filas de 0.14.0 a 1.3.0 (7 versiones publicadas) y 0.13.0
> seguía marcada como activa. Se han reconstruido con `git diff <tag-anterior> <tag> -- pyproject.toml` entre
> cada par de tags publicados: las dependencias solo cambian en 0.14.0 (cota de `ruff` en `[dev]`), 1.0.0rc1 (se
> retiran el extra `[web]` y las dependencias de la web de `[dev]`) y 1.4.0 (`zensical`); el resto de cada fila
> resume el CHANGELOG. Las rc de la 1.0.0 no tienen fila propia: la 1.0.0 es idéntica a 1.0.0rc1 en `pyproject.toml`.

| Versión | Python | Dependencias clave | Estado |
|---|---|---|---|
| 3.0.0 | `>=3.12` | Mismas dependencias que 2.17.0. **Incompatible (MAJOR)**: se retiran `GitHubCopilotUsageClient`, `github_copilot_usage_config_from_env`, `GitHubCopilotUsageConfig` y `UsageSourceName.GITHUB_COPILOT`, y `DOC_ORGANIZE_GITHUB_USERNAME`/`DOC_ORGANIZE_GITHUB_PAT` dejan de leerse (ver [Hacia 3.0](docs/guides/migracion_3_0.md)). Nuevo `LlmClient.count_tokens` (`TokenCount`) | ✅ Activa |
| 2.17.0 | `>=3.12` | `docling[rapidocr]>=2.156.0` (antes `>=2.0.0`) y `docling-core>=2.109.0` (nueva declaración explícita). API ampliada sin cambios incompatibles: formato de conversión 2 (bloque `conversion`, `ConversionChunk`, `iter_passages`, `count_pages`). **Cambio de comportamiento**: en lo que se convierta desde esta versión, las tablas van en Markdown y las descripciones automáticas fuera de `text`; `validate_citations` exige cabecera o fila en citas a tablas en Markdown | ❌ EOL |
| 2.16.0 | `>=3.12` | Mismas dependencias que 2.15.2. API ampliada sin cambios incompatibles: tarea de IA `answer`, `doc_organize.ai.grounding` (`GroundedAnswer`, `validate_citations`…) y `LlmClient.model_info` | ❌ EOL |
| 2.15.2 | `>=3.12` | Mismas dependencias y API que 2.15.1. Corrección: el revisor (`ReviewAgent`) acepta claves de documento en otra forma Unicode (NFC/NFD) | ❌ EOL |
| 2.15.1 | `>=3.12` | Mismas dependencias y API que 2.15.0. **Cambio de comportamiento**: los PDF e imágenes con alguna página sin texto nativo (PDF mixtos) pasan por OCR en el escaneo con OCR; los ya guardados en caché como `success` no se reprocesan hasta que cambien o se fuerce el reescaneo | ❌ EOL |
| 2.15.0 | `>=3.12` | Mismas dependencias y API que 2.14.0. **Cambio de comportamiento**: el Excel de la caché tiene cinco columnas más al final (tamaño, tipo MIME, fecha de creación, permisos y propietario); `ia-iso42001` cambia palabras clave de `impacto` y `ficha-modelo` sin cambiar slugs, y un contexto construido con ella clasifica distinto al reconstruirlo | ❌ EOL |
| 2.14.0 | `>=3.12` | Mismas dependencias y API que 2.13.0 (más `DEPRECATED_BUILTIN_ALIASES`). **Cambio de comportamiento**: `calidad` pasa a `calidad-iso9001`, con dominios, tipos y marcos nuevos y los mismos slugs de antes; el nombre `calidad` la carga con un aviso hasta la 3.0 y ya no se lista. `sgi-integrado` añade marcos. Un contexto construido con `calidad` clasifica distinto al reconstruirlo | ❌ EOL |
| 2.13.0 | `>=3.12` | Mismas dependencias y API que 2.12.0. Añade las plantillas incluidas `ens`, `ia-iso42001` e `ia-reglamento-ue`; las existentes no cambian | ❌ EOL |
| 2.12.0 | `>=3.12` | Mismas dependencias y API que 2.11.0. **Cambio de comportamiento**: `sgi-iso27001` añade dominios (`incidentes`, `proveedores`, `operaciones-tecnologia`, `personas`, `proteccion-datos`), tipos y marcos, y cambia palabras clave; no quita ni renombra slugs. Un contexto construido con ella tiene carpetas nuevas al reconstruirlo. Añade `deploy/litellm/docker-compose.override.yml` | ❌ EOL |
| 2.11.0 | `>=3.12` | Mismas dependencias y API que 2.10.1. **Cambio de comportamiento**: `sgi-integrado` añade dominios (`personas`, `proteccion-datos`, `cumplimiento-legal`), tipos (`acuerdo`, `guia`) y marcos, y cambia palabras clave y orden; no quita ni renombra slugs. Un contexto construido con ella tiene carpetas nuevas al reconstruirlo | ❌ EOL |
| 2.10.1 | `>=3.12` | Igual que 2.10.0: mismas dependencias, API y plantillas. Solo corrige el despliegue de la documentación en GitHub Pages (CI) | ❌ EOL |
| 2.10.0 | `>=3.12` | Mismas dependencias que 2.9.0. Sin cambios en la API. **Cambio de comportamiento**: las plantillas incluidas (`calidad`, `sgi-integrado`, `sgi-iso27001`) tienen otras palabras clave, con los mismos slugs de dominios y tipos; las SGI añaden el eje de etiqueta `marcos` y `calidad` trae otras descripciones y un perfil. Un contexto construido con una de ellas clasifica distinto al reconstruirlo | ❌ EOL |
| 2.9.0 | `>=3.12` | Mismas dependencias que 2.8.0. Nuevos `folder` en `CacheManager.count_entries`, `load_cache_page` y `list_mime_types`, `CacheManager.list_subfolders` y `normalize_cache_folder`. **Cambio de comportamiento**: `guess_mime_type` da el tipo de Office (OOXML) y OpenDocument sin `/etc/mime.types` | ❌ EOL |
| 2.8.0 | `>=3.12` | Mismas dependencias que 2.7.0. Nuevo `ai_scope="all_axes"` (con manifiesto: como `"all"` y, en la misma llamada, los ejes que solo etiquetan y estén vacíos, que solo se rellenan). `"all"` no cambia. Un `context.json` construido con `ai_scope="all_axes"` necesita 2.8.0 para leerse | ❌ EOL |
| 2.7.0 | `>=3.12` | Mismas dependencias que 2.6.0. Nuevo `ai_scope="all"` (con manifiesto: la IA clasifica todos los documentos en los ejes organizadores y sustituye a las reglas); campos nuevos con valor por defecto `DomainDocument.rules_material_type`, `rules_material_type_confidence`, `AiPhaseStats.replaced`, y en `AxisEvaluation`/`AxisComparison` (línea base de mayoría, F1 macro). Un `context.json` construido con `ai_scope="all"` necesita 2.7.0 para leerse. **Cambio de comportamiento**: `AxisComparison.non_inferior` exige además el F1 macro y `improved` superar la mayoría | ❌ EOL |
| 2.6.0 | `>=3.12` | Mismas dependencias que 2.5.0. Nuevos `compare_classifications`, `ClassificationComparison`, `AxisComparison`, `MetricComparison`, `ValueMetrics`, `ConfidenceBin`, `UNCLASSIFIED_SLUG` y `Domain.is_placeholder`; campos nuevos con valor por defecto en `AxisEvaluation`. **Cambios de comportamiento**: el dominio `sin-clasificar` nace en `DomainStatus.DRAFT` (antes `CONFIRMED` con catálogo); `review_queue` añade `unclassified` en el eje de subcarpeta vacío cuando el de carpeta tiene valor | ❌ EOL |
| 2.5.0 | `>=3.12` | Mismas dependencias que 2.4.2. Nuevo `ContextBuilder.build(version_across_extensions=False)` y `Context.versions_across_extensions`. **Cambios de comportamiento**: la misma versión en varios formatos (o en dos nombres que solo cambian en un separador) es vigente entera, así que con `current_only` ya no se descarta uno de ellos; `LiteLLMUsageClient.get_usage` devuelve `product="litellm"` (antes `"anthropic"`) y `period_start` desde el último reinicio del presupuesto o la creación de la clave (antes, hoy) | ❌ EOL |
| 2.4.2 | `>=3.12` | Mismas dependencias que 2.4.1. Sin cambios de API. **Cambios de comportamiento**: las claves de `LiteLLMUsageConfig`, `GitHubCopilotUsageConfig` y `AiEndpoint` no salen en `repr()` (`model_dump()` sí); `review_queue` incluye las decisiones huérfanas como `stale_decision` (detalle `missing_document`); el historial del contexto espera hasta 30 s por su bloqueo | ❌ EOL |
| 2.4.1 | `>=3.12` | Mismas dependencias que 2.4.0. Sin cambios de API. **Cambios de comportamiento**: el `ProgressEvent` de la fase `done` del escaneo lleva `processed == total` (antes `0/None`), y con la misma `modified_time` el canónico de `find_duplicates` es la ruta menor | ❌ EOL |
| 2.4.0 | `>=3.12` | Mismas dependencias que 2.3.0. Sin cambios de comportamiento. Nuevos en `__all__` 31 nombres que doc_organize_web importaba de submódulos (excepciones de IA, uso y contexto; modelos del contexto; perfil, manifiesto e historial; `LiteLLMUsageClient`, `draft_taxonomy`, `render_prompt_preview`; constantes) ([API pública](docs/api/publica.md)) | ❌ EOL |
| 2.3.0 | `>=3.12` | Mismas dependencias que 2.2.0. Sin cambios de comportamiento. Nuevos en `__all__` los tipos que ya devolvía la API pública (`VersionGroup`, `VersionMember`, `AgentStep`, `AgentToolCall`, `AxisRulesReport`, `NearMiss`, `AuditFinding`, `LabelConfusion`, `OfflineIssue`, `EmbeddingIndexInfo`, `LlmResult`), `legacy_variables` y `REDACTED`; tipos para mypy y los IDE en todo `__all__` ([API pública](docs/api/publica.md)) | ❌ EOL |
| 2.2.0 | `>=3.12` | Mismas dependencias que 2.1.0 más `numpy>=1.26` declarado (ya llegaba con pandas y Docling). Nuevo: `ContentDuplicateFinder` (duplicados por contenido), tarea de IA `dedup`, `move_group(conversions=)`, `exclude_from_context`, `LlmResult.served_model`, `LlmClient.embed_detailed`. `AiTask` y `DuplicateReason` tienen valores nuevos ([Duplicados por contenido](docs/guides/duplicados_por_contenido.md)) | ❌ EOL |
| 2.1.0 | `>=3.12` | Mismas dependencias que 2.0.1. Sin cambios de comportamiento: `GitHubCopilotUsageClient`, `GitHubCopilotUsageConfig` y `github_copilot_usage_config_from_env()` emiten `DeprecationWarning` y se retiran en 3.0 ([Hacia 3.0](docs/guides/migracion_3_0.md)) | ❌ EOL |
| 2.0.1 | `>=3.12` | Mismas dependencias que 2.0.0. Sin cambios en la API: `detect_gpu_status` ya no cuenta la build de PyTorch solo CPU como soporte de GPU | ❌ EOL |
| 2.0.0 | `>=3.12` | Mismas dependencias que 2.0.0rc3 (la rueda lleva Mermaid e `iframe-worker`, MIT). **MAJOR con ruptura**: taxonomía por ejes, `LlmClient`/`AiSettings` por tarea, decisiones y cola de revisión, evaluación, versiones, semántica, agentes, sitio sin conexión y paquete para IA. Guía: [De 1.x a 2.0](docs/guides/migracion_2_0.md) | ❌ EOL |
| 2.0.0rc3 | `>=3.12` | Mismas dependencias que 2.0.0rc2. **Versión candidata MAJOR con ruptura**: el sitio sin conexión ya no publica el original ni el `.json` de la conversión de cada documento (`generate(include_originals=)`) | 🧪 Prerrelease |
| 2.0.0rc2 | `>=3.12` | Mismas dependencias que 2.0.0rc1. **Versión candidata MAJOR con ruptura**: peticiones de la web en W4–W8 (`check_environment` con modelos de embeddings, `dry_run_classify(baseline=)`, `document_keys`/`common_root` públicos, `embedding_index_info`/`clear_embedding_index`, progreso por paso de los agentes, `ReviewProposal.id`, `write_context_documents_xlsx(roots=)` con versiones y hoja `Valores`, `SiteGenerator.generate(work_dir=)`); la clave de `DocumentVersionGroup` pasa a ser relativa | 🧪 Prerrelease |
| 2.0.0rc1 | `>=3.12` | Mismas dependencias que 2.0.0a2; la rueda lleva Mermaid e `iframe-worker` (MIT) para el sitio sin conexión. **Versión candidata MAJOR con ruptura**: añade agentes (`AgentRunner`, `TaxonomyDesignAgent`, `ReviewAgent`, `audit_taxonomy`), `check_taxonomy_rules`, sitio sin conexión (`generate(offline=True)`, `check_site_offline`, `write_site_zip`), paquete para IA (`write_ai_context_bundle`, `llms.txt`) y ajustes por tarea (`TaskSettings.timeout_s`, `retries`, `max_documents`) | 🧪 Prerrelease |
| 2.0.0a2 | `>=3.12` | Mismas dependencias que 2.0.0a1. **Prerrelease MAJOR con ruptura**: añade versiones de un documento (`build(versions=)`, `detect_document_versions`, decisión `set_current_version`; en el historial, `superseded` y `excluded`) y embeddings (`EmbeddingIndex` en `.doc_organize/embeddings/`, `build(semantic=)`, ejemplos y preselección para la IA). `ContextChangeKind` gana `superseded` y `excluded` | 🧪 Prerrelease |
| 2.0.0a1 | `>=3.12` | Mismas dependencias que 1.7.1. **Prerrelease MAJOR con ruptura** (la API puede cambiar hasta 2.0.0): taxonomía por ejes y `context.json` v2 (se migra al leerlo), cliente único de IA (`LlmClient`, `AiSettings`) en lugar de los cuatro clientes de 1.x, decisiones (`.doc_organize/decisions.json`), evaluación y cola de revisión. Ver `docs/guides/migracion_2_0.md` | 🧪 Prerrelease |
| 1.7.1 | `>=3.12` | Mismas dependencias que 1.7.0; sin cambios de API. El `zensical.toml` generado activa `navigation.prune` (sitio de 2600 documentos: de ~1,9 GB a ~170 MB) | ✅ Activa |
| 1.7.0 | `>=3.12` | Mismas dependencias que 1.6.0; sin migración de `cache.db`. API pública ampliada (`doc_organize.security`: `redact_credentials`, `scan_credentials`, `RedactionResult`, `CredentialFinding`; `ContextBuilder(ai_redact_credentials=)`, `Context.ai_redact_credentials`/`credential_findings` y `DocumentCredentialFindings`, `SiteGenerator.generate(redact_credentials=)`/`SiteResult.credentials_redacted`, `LiteLLMTaxonomyManifestDraftConfig.redact_credentials`). Cambio de comportamiento por defecto: lo que se envía a la IA y lo que publica el sitio sale con las credenciales redactadas | ❌ EOL |
| 1.6.0 | `>=3.12` | Mismas dependencias que 1.5.0; sin migración de `cache.db`. API pública ampliada (`Context.unclassified_details` y `UnclassifiedDocument` con `unclassified.json`, `ContextBuilder(properties_concurrency=, history_policy=)`, `ContextHistoryPolicy`, `CacheOrderBy` con `mime_type`/`created_time`/`owner_name`, filtro `mime_type` y `CacheManager.list_mime_types`) | ❌ EOL |
| 1.5.0 | `>=3.12` | Dependencias de ejecución nuevas: `py3langid>=0.4` (idioma de cada documento del contexto) y `pypdfium2>=4.0` declarada (ya la instalaba Docling); mismos extras que 1.4.0. `cache.db` gana 4 columnas (migración aditiva al abrirse en escritura); API pública ampliada (metadatos de fichero, `ScanOptions.capture_owner`, autor/descripción/palabras clave/idioma y trazabilidad en `DomainDocument`, `DocumentEnrichmentClient`, historial del contexto y `write_context_history_xlsx`) | ❌ EOL |
| 1.4.0 | `>=3.12` | Mismas dependencias de ejecución que 1.3.0; los extras `[site]` y `[docs]` pasan a `zensical>=0.1.1` (límite del índice de búsqueda en posiciones de token, en el que se basa la exclusión de páginas del buscador); API pública ampliada (`SiteResult.search_excluded`, `SiteBuildError.cause`/`output_tail`) | ❌ EOL |
| 1.3.0 | `>=3.12` | Mismas dependencias que 1.2.0; exclusiones en el escaneo (`ScanOptions.exclude_paths`/`ignore_patterns`, `ScanSummary.excluded_cached`) | ❌ EOL |
| 1.2.0 | `>=3.12` | Mismas dependencias que 1.1.1; `CacheManager.load_cache_page(order_by=, descending=)` y `CacheOrderBy` | ❌ EOL |
| 1.1.1 | `>=3.12` | Mismas dependencias que 1.1.0; sin cambios de API (borrado de proyectos y salidas con ficheros de solo lectura en Windows) | ❌ EOL |
| 1.1.0 | `>=3.12` | Mismas dependencias que 1.0.1; escaneos largos, carpetas de red y duplicados desde la caché (`ScanOptions.max_documents`, `document_timeout_s`, `io_retries`…, columna `size_bytes` en `cache.db` con migración aditiva) | ❌ EOL |
| 1.0.1 | `>=3.12` | Mismas dependencias que 1.0.0; sin cambios de API (solo PDF e imágenes requieren OCR) | ❌ EOL |
| 1.0.0 | `>=3.12` | **Incompatible (MAJOR)**. Se retira el extra `[web]` (fastapi, uvicorn, jinja2, python-multipart, cryptography) y esas dependencias de `[dev]`; mismas dependencias de ejecución que 0.14.0. Sin web integrada ni `auth/` (ver doc_organize_web) | ❌ EOL |
| 0.14.0 | `>=3.12` | Mismas dependencias de ejecución que 0.13.0; `[dev]`: `ruff>=0.1.0,<0.18` (antes `<0.16`). Aditiva: límites de la Sub-fase B (`ai_max_failures`, `ai_max_documents`, reintentos en las `*Config` de `doc_organize.ai`), recuentos de IA en `Context`, `resolve_organized_paths`; la web integrada queda obsoleta (se retira en 1.0.0) | ❌ EOL |
| 0.13.0 | `>=3.12` | Mismas dependencias de ejecución que 0.12.1; el extra `[site]` pasa a `zensical>=0.0.71` (sustituye a `mkdocs`: sitio de contexto con `SiteGenerator`); API pública ampliada (rutas del contexto en `ProjectLayout`, plantillas de taxonomía como texto, `SiteBuildError`); `MkDocsGenerator` y `Context.mkdocs_*` obsoletos (se retiran en 1.0.0); la reorganización ya no sigue enlaces simbólicos | ❌ EOL |
| 0.12.1 | `>=3.12` | Mismas dependencias que 0.12.0; parámetro opcional `relative_to` en la resolución de duplicados (ruta relativa en `duplicados/`); la resolución ya no sigue enlaces simbólicos (una ruta que pase por un enlace falla) | ❌ EOL |
| 0.12.0 | `>=3.12` | Mismas dependencias que 0.11.0; API pública ampliada (rutas de salida sin Docling, caché de solo lectura con filtros, carpeta de modelos, `CacheNotFoundError`, `ModelsNotAvailableError`); `source_path` del JSON de cada documento relativo a la carpeta escaneada por defecto | ❌ EOL |
| 0.11.0 | `>=3.12` | Mismas dependencias de ejecución que 0.10.0; nuevo extra `[export]`: `openpyxl>=3.1` (Excel de `doc_organize.export`); API pública ampliada (exportación, `MissingDependencyError`) sin cambios incompatibles | ❌ EOL |
| 0.10.0 | `>=3.12` | Mismas dependencias de ejecución que 0.9.3; extra `[docs]`: `zensical>=0.0.71`, `mkdocstrings-python>=2.0` (sustituye a mkdocs); nuevo extra `[site]`: `mkdocs>=1.4` (sitio del contexto); API pública estable para doc_organize_web | ❌ EOL |
| 0.9.3 | `>=3.12` | Mismas dependencias que 0.9.0; Python mínimo sube a 3.12 (el CI ya no prueba 3.11); primera versión con wheel en GitHub Releases | ❌ EOL |
| 0.9.0 | `>=3.11` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0`, nueva `cryptography>=41.0` (cifrado Fernet de credenciales de IA); `[ai]`: `httpx>=0.24`; `[context]`: `pyyaml>=6.0` | ❌ EOL |
| 0.8.0 | `>=3.11` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0`; nuevos extras `[ai]`: `httpx>=0.24`, `[context]`: `pyyaml>=6.0` | ❌ EOL |
| 0.7.0 | `>=3.11` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0` | ❌ EOL |
| 0.6.0 | `>=3.11` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0` | ❌ EOL |
| 0.5.0 | `>=3.11` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0` | ❌ EOL |
| 0.4.0 | `>=3.11` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0` | ❌ EOL |
| 0.3.0 | `>=3.11` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0` | ❌ EOL |
| 0.2.0 | `>=3.10` → `>=3.11`¹ | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0` | ❌ EOL |
| 0.1.0 | `>=3.10` | `docling[rapidocr]>=2.0.0`, `pydantic>=2.0`, `aiosqlite>=0.19`, extra `[web]`: `fastapi>=0.100`, `jinja2>=3.1.0` | ❌ EOL |

¹ El suelo mínimo subió de `>=3.10` a `>=3.11` **dentro** de la propia 0.2.0 (commit `83504cc`,
2026-08-29, antes de que `pyproject.toml` avanzara a 0.3.0) — ver
`.ai/sessions/2026-08-29-python-3-11/TRACEABILITY.md`. La columna refleja el estado final de esa
versión tal como quedó commiteado (`>=3.11`), no su estado inicial.

Las dependencias clave (`docling`, `pydantic`, `aiosqlite`) no han cambiado de cota mínima en
ninguna versión hasta la fecha — la columna se repite igual en la mayoría de filas porque es un
hecho verificado (`git show <commit>:pyproject.toml`), no una omisión. La 0.8.0 fue la primera en
sumar cotas nuevas, vía dos extras opcionales (`ai`, `context`) que no afectan a la instalación
base. La 0.9.0 añade `cryptography>=41.0` al extra `[web]` (cifrado en reposo de credenciales de
IA guardadas desde `/admin/configuracion-ia`) — sigue sin afectar a la instalación base
(`pip install doc_organize` sin extras).

## Cómo mantener esta tabla

Al cerrar una versión (fase VERSION, ver `.github/instructions/sync.instructions.md`):
1. Añadir una fila nueva arriba con la versión que se cierra, marcada `✅ Activa`.
2. Cambiar la fila que era `✅ Activa` a `❌ EOL` (este proyecto no publica releases externos que
   pudieran seguir en uso durante una transición — no hay estado `⚠️ Legacy` real hasta que eso
   cambie).
3. Verificar Python/dependencias clave contra el `pyproject.toml` real de ese commit, no copiar la
   fila anterior sin comprobar — si algo cambió, esta tabla debe reflejarlo exactamente.
