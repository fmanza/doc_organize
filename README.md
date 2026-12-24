# doc_organize

> Escanea, convierte a Markdown/JSON, deduplica y cachea documentos — librería de
> Python y línea de comandos. La interfaz web es [doc_organize_web](https://github.com/fmanza/doc_organize_web).

## Descripción

`doc_organize` escanea carpetas de documentos (PDF, Word, Excel, PowerPoint,
imágenes), calcula su hash SHA-256, los convierte a Markdown + JSON con
[Docling](https://github.com/docling-project/docling) (con detección y
reprocesado de OCR), detecta y resuelve duplicados, y mantiene un caché
incremental para no reconvertir lo que no ha cambiado. Cada conjunto de trabajo
se organiza como un **proyecto**: una carpeta raíz propia con su conversión, su
caché y sus duplicados.

Sobre la conversión, el **contexto documental** clasifica cada documento según una taxonomía por **ejes** (dominio y
tipo de material, que organizan carpetas, y los que solo etiquetan, como el marco normativo), por reglas y, si se
quiere, con embeddings e IA a través de un LiteLLM Proxy; reorganiza una copia en carpetas y genera un sitio navegable
con Zensical, también para verlo sin conexión, y un paquete para subir a un chat o agente de IA.

> **4.3.0**: un escaneo puede rehacer solo los documentos cuya salida falta o está dañada (`repair_outputs`), el contexto se puede
> guardar después de copiar (`ContextBuilder.save`) y la copia incremental conserva las copias en carpetas de Windows montadas en Docker.
> **4.2.0**: la clasificación semántica tarda segundos en lugar de minutos, un fallo a medias no pierde los embeddings ya pedidos y
> `suggest_semantic_threshold` propone un umbral para cada modelo.
> **4.1.0**: lo que una persona excluye sigue excluido aunque cambie el original, y la carpeta reorganizada se puede copiar solo
> con lo que cambió (`incremental=True`) y cancelar.
> **4.0.0**: en la búsqueda de duplicados, las versiones solo se buscan dentro de la misma carpeta, se conserva la nueva y la
> orden `deduplicate` solo informa si no se le pide mover ([De 3.x a 4.0](docs/guides/migracion_4_0.md)).
> **3.7.0**: el escaneo marca los documentos cuyo original se ha borrado, no confunde una unidad desmontada con un borrado y
> recorre las carpetas de red mucho más rápido.
> **3.6.0**: ningún documento pierde su salida en silencio (`acta.pdf` y `acta.docx` ya no se pisan;
> `extension_in_output` les da una a cada uno), las conversiones a medias se marcan (`partial`), y hay límites de páginas
> y tamaño y elección del motor de OCR.
> **3.4.0**: `LlmClient.stream_json` (salida estructurada en streaming, con el valor validado al final) y
> `parse_partial_json` para mostrar una respuesta JSON mientras llega.
> **3.3.0**: marcadores de página opcionales en el Markdown (`page_markers`, `<!-- page: N -->`) y escala
> configurable de las imágenes extraídas de PDF (`images_scale`).
> **3.2.0**: `CacheExclusions` aplica a la caché las exclusiones de un escaneo: filtro `exclude=` en los listados y
> recuentos de `CacheManager`, y `delete_excluded`/`delete_entries` para borrar entradas sin leer la caché entera.
> **3.1.0**: `LlmClient.stream_text` entrega el texto según llega (streaming); `complete_json` repite una vez con el
> esquema en el mensaje del sistema si el modelo ignora la salida estructurada (`AiStructuredOutputUnsupportedError`
> si sigue sin JSON); `deployment_model` da el modelo real detrás del alias del LiteLLM Proxy.
> **3.0.0** (MAJOR): se retira el soporte de GitHub Copilot, obsoleto desde 2.1.0 (ver
> [Hacia 3.0](docs/guides/migracion_3_0.md)); `LlmClient.count_tokens` cuenta los tokens de una petición en el LiteLLM
> Proxy antes de enviarla.
> **2.17.0**: formato de conversión 2, apto para citar: versión y opciones de la conversión, inventario de páginas,
> fragmentos con identidad, tablas en Markdown con cabecera, descripciones automáticas aparte y `iter_passages`.
> **2.16.0**: API para el chat documental de doc_organize_web: tarea de IA `answer`, respuestas con citas validadas
> de forma determinista y capacidades del modelo leídas del LiteLLM Proxy.
> **2.15.2**: el revisor propone también para ficheros con nombres creados en macOS (tildes descompuestas).
> **2.15.1**: los PDF mixtos (páginas con texto y páginas escaneadas) pasan por OCR y no pierden el texto
> escaneado.
> **2.15.0**: el Excel de la caché lleva tamaño, tipo, fecha de creación, permisos y propietario; `ia-iso42001` reconoce
> mejor las evaluaciones de impacto y las fichas técnicas.
> **2.14.0**: `calidad` pasa a `calidad-iso9001` (dominios, tipos y marcos nuevos; el nombre antiguo sigue cargándola
> hasta la 3.0); `sgi-integrado` con marcos ISO/IEC 42001, RIA, ISO/IEC 27002 e ISO 45001.
> **2.13.0**: plantillas incluidas nuevas `ens` (Esquema Nacional de Seguridad), `ia-iso42001` (ISO/IEC 42001) e
> `ia-reglamento-ue` (Reglamento (UE) 2024/1689 de IA).
> **2.12.0**: `sgi-iso27001` con dominios `incidentes`, `proveedores`, `operaciones-tecnologia`, `personas` y
> `proteccion-datos`, tipos nuevos y la imagen de LiteLLM fijada (sin quitar slugs).
> **2.11.0**: `sgi-integrado` con dominios `personas`, `proteccion-datos` y `cumplimiento-legal`, tipos `acuerdo` y
> `guia`, y marcos nuevos (sin quitar slugs).
> **2.10.1**: la documentación se publica en GitHub Pages (el paquete no cambia).
> **2.10.0**: plantillas incluidas con palabras clave escritas para las reglas (mismos slugs; las SGI añaden el eje
> `marcos`).
> **2.9.0**: subcarpetas en la caché (`folder`, `list_subfolders`) y tipos MIME de Office sin `/etc/mime.types`.
> **2.8.0**: `ai_scope="all_axes"`: lo de `"all"` y, en la misma llamada, los ejes que solo etiquetan y estén vacíos.
> **2.7.0**: la IA puede clasificar todos los documentos (`ai_scope="all"`) y sustituir a las reglas, y la puerta de
> `compare_classifications` exige F1 macro y superar la línea base de mayoría. **2.6.0**: medir la clasificación antes de cambiarla (métricas por valor, `compare_classifications` y benchmark
> reproducible); el marcador `sin-clasificar` nace en borrador. **2.5.0**: versiones de un documento aunque cambie el formato (`version_across_extensions`) y periodo real del
> gasto de LiteLLM. **2.4.2**: las claves de las configuraciones de uso y de diagnóstico ya no salen en `repr()`, y la cola de revisión
> muestra las decisiones de documentos que ya no están. **2.4.1**: el progreso final del escaneo llega con sus unidades y el canónico de la deduplicación no depende del orden
> del escaneo. **2.4.0**: API pública para lo que usaba doc_organize_web (excepciones, modelos y funciones del contexto; ver
> [API pública](docs/api/publica.md)). **2.3.0**: API pública completa y tipada (los tipos que ya devolvía, ahora en `__all__`; ver
> [API pública](docs/api/publica.md)). **2.2.0**: duplicados por **contenido** (`ContentDuplicateFinder`) sobre el Markdown ya convertido: mismo texto
> sin IA y, opcionalmente, contenido parecido con embeddings de la tarea de IA `dedup`. Guía:
> [Duplicados por contenido](docs/guides/duplicados_por_contenido.md). **2.1.0**: GitHub Copilot queda obsoleto (se
> retira en 3.0); el uso de IA se consulta en LiteLLM: [Hacia 3.0](docs/guides/migracion_3_0.md).

> **2.0.0**: taxonomía por ejes, un solo cliente de IA por tarea (`LlmClient`), decisiones humanas y cola de revisión,
> evaluación, versiones de un documento, semántica, agentes que proponen sin aplicar, sitio sin conexión y paquete para
> IA. Cambios incompatibles y cómo actualizar: [De 1.x a 2.0](docs/guides/migracion_2_0.md).

> **1.0.0 (L-11)**: la interfaz web integrada (`doc_organize.web`, `doc_organize.auth`, los subcomandos `web`,
> `tenant` y `user` del CLI y el extra `[web]`), obsoleta desde 0.14.0, se ha retirado. Usa [doc_organize_web](https://github.com/fmanza/doc_organize_web), que ofrece
> lo mismo (usuarios, tenants, roles y progreso en tiempo real) sobre esta librería. El CLI de `scan`, `project`,
> `deduplicate` y `export` no cambia. Guía: [De la web integrada a doc_organize_web](docs/guides/migracion_web.md);
> cambios incompatibles: [CHANGELOG](CHANGELOG.md#100rc1---2026-11-05).

## Requisitos

- Python 3.14+
- Para convertir Excel legado (`.xls`, distinto de `.xlsx`): LibreOffice
  instalado y accesible en el `PATH` como `soffice` — ver
  [instalación](docs/guides/installation.md#excel-legado-xls-libreoffice-opcional).

## Instalación

```bash
pip install doc_organize            # núcleo: CLI, OCR en CPU incluido
pip install doc_organize[export]    # + Excel de caché, de errores y del contexto (`export cache-xlsx`/`errors-xlsx`/`context-xlsx`)
pip install doc_organize[context]   # + contexto documental (manifiestos, plantillas y prompts)
pip install doc_organize[ai]        # + IA vía LiteLLM Proxy (ver docs/guides/litellm_proxy_setup.md)
pip install doc_organize[site]      # + sitio navegable con Zensical
pip install doc_organize[ocr-gpu]   # + OCR acelerado por GPU NVIDIA (EasyOCR)
pip install doc_organize[av]        # + audio/vídeo (Whisper; requiere ffmpeg)
```

### Desarrollo

```bash
python -m venv .venv
source .venv/bin/activate  # En Windows: .venv\Scripts\activate

pip install -e ".[dev,docs]"
```

## Uso básico

```bash
# Crear un proyecto, ver los duplicados (--mode move los aparta) y escanear una carpeta
python -m doc_organize project create "Mi Proyecto" --location /ruta/a/workspaces
python -m doc_organize deduplicate --project "Mi Proyecto" --paths /ruta/a/documentos
python -m doc_organize scan --project "Mi Proyecto" --paths /ruta/a/documentos

# Exportar: ZIP de Conversión/ + cache_export.json, y Excel de caché o de errores (extra [export])
python -m doc_organize export zip --project "Mi Proyecto" --preview
python -m doc_organize export zip --project "Mi Proyecto" -o export.zip
python -m doc_organize export errors-xlsx --output-root /ruta/salidas --state-root /ruta/estado -o errores.xlsx

```

Ver la [documentación completa](https://fmanza.github.io/doc_organize) —
[instalación](docs/guides/installation.md), [inicio rápido](docs/guides/quick_start.md)
y [funcionalidad por módulo](docs/functional/index.md).

## Testing

```bash
python -m pytest                    # todos los tests
python -m pytest -m "not slow"      # sin los de integración con Docling real
python -m pytest --cov=src          # con cobertura
```

## Linting y type checking

```bash
python -m ruff check src tests
python -m ruff format src tests
python -m mypy src
```

## Documentación

```bash
zensical serve    # documentación local (http://127.0.0.1:8000)
zensical build --strict    # sitio estático en ./site
```

### Descarga Offline

La documentación completa se empaqueta automáticamente en ZIP con checksums para distribución offline:

```bash
# Generar ZIP manualmente
python scripts/build_docs_zip.py

# Resultado:
# - dist/doc_organize-docs-{version}.zip
# - dist/doc_organize-docs-{version}.zip.sha256
# - dist/CHECKSUMS.txt (histórico de builds)
```

**Descarga en Releases:** https://github.com/fmanza/doc_organize/releases (busca tags `docs-v*`)

**Verificación de integridad:**
```bash
sha256sum -c doc_organize-docs-*.zip.sha256
# Output: doc_organize-docs-4.3.0.zip: OK
```

## Estructura del proyecto

```
doc_organize/
├── src/doc_organize/
│   ├── core/            # modelos, excepciones, constantes (Nivel 1)
│   ├── utils/            # hash_file, safe_path_join, logging (Nivel 1)
│   ├── validators/       # FolderValidator, ProjectValidator (Nivel 2)
│   ├── scanner/           # DocumentScanner (Nivel 2)
│   ├── converter/         # DocumentConverter, OCRScheduler (Nivel 2)
│   ├── dedup/              # DeduplicationManager, ContentDuplicateFinder (Nivel 2)
│   ├── cache/               # CacheManager, SQLite+WAL (Nivel 2)
│   ├── projects/             # ProjectRegistry (Nivel 2)
│   ├── security/          # redacción de credenciales, Markdown no confiable (Nivel 2)
│   ├── ai/                 # LlmClient, AiSettings, prompts, caché, embeddings, agentes (Nivel 2)
│   ├── scan/                   # ScanCommand: orquestación del escaneo (Nivel 3)
│   ├── context/               # contexto por ejes, reorganización, sitio, decisiones, agentes (Nivel 3)
│   ├── export/                 # ZIP, Excel y paquete para IA de un proyecto (Nivel 3)
│   ├── diagnostics.py            # check_environment: diagnóstico del entorno
│   └── main.py                   # CLI (Nivel 3)
├── tests/
│   ├── unit/
│   └── conftest.py
├── docs/
├── pyproject.toml
└── README.md
```

## Commits

Usar [Conventional Commits](https://www.conventionalcommits.org/):

```
feat:     nueva funcionalidad
fix:      corrección de bug
refactor: cambio sin impacto funcional
test:     solo tests
docs:     solo documentación
chore:    mantenimiento
```

## Contacto

Autor: Paco Manzano — fmanzano.trabajo@gmail.com

## Licencia

MIT License. Ver LICENSE para más detalles.
