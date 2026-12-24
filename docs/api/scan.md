# Escaneo — Referencia Técnica

`ScanCommand` orquesta escaneo, caché y conversión (Nivel 3). Lo comparten el CLI y
[doc_organize_web](https://github.com/fmanza/doc_organize_web). Las opciones van en `ScanOptions`.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    Caller["CLI / doc_organize_web"] --> SC[ScanCommand]
    SC --> FV[FolderValidator]
    SC --> DS[DocumentScanner]
    SC --> CM[CacheManager]
    SC --> DC[DocumentConverter]
    SC --> OCR[OCRScheduler]
    SC -->|deduplicate_streaming| DM[DeduplicationManager]
    SC --> EV["ScanEvent / DedupEvent"]
    EV --> SUM["ScanSummary / DeduplicationSummary"]
```

## 2. API Reference

### Autodoc

*No aplica para este módulo.*

### Contratos

#### ScanCommand

```python
class ScanCommand:
    async def run(
        self,
        paths: list[str],
        output_dir: Path,
        cache_db: Path,
        folders_json: Path,
        use_ocr: bool | None = None,
        use_gpu: bool | None = None,
        force: bool = False,
        include_audio_video: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        error_log_path: Path | None = None,
        history_log_path: Path | None = None,
        *,
        options: ScanOptions | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
    ) -> ScanSummary

    async def run_streaming(...)  # mismos argumentos que run
        -> AsyncIterator[ScanEvent]

    async def deduplicate_streaming(
        self,
        paths: list[str],
        duplicates_dir: Path,
        folders_json: Path,
        *,
        report_dir: Path | None = None,
        mode: DedupMode = "move",
        relative_to: Path | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
        io_retries: int = 0,              # 1.1.0
        io_retry_backoff_s: float = 1.0,  # 1.1.0
    ) -> AsyncIterator[DedupEvent]
```

`run` consume `run_streaming` y devuelve el resumen del evento `COMPLETED`. Si el escaneo se cancela, lanza
`OperationCancelledError`. Los indicadores sueltos (`use_ocr`, `use_gpu`…) y `options` son excluyentes: pasa uno u
otro. Mezclarlos, o no pasar `options` ni `use_ocr` y `use_gpu`, lanza `TypeError`.

`run_streaming` emite `STARTED`, `SCANNED`, un `FILE_STARTED`/`FILE_CONVERTED` por documento y, con OCR,
`OCR_STARTED` y un `OCR_FILE_STARTED`/`OCR_PROCESSED` por documento. Termina con `COMPLETED` (resumen) o con
`CANCELLED`.

`on_progress` recibe un `ProgressEvent(operation="scan")` por evento: fases `started`, `conversion` y, con OCR, `ocr`,
con `processed`/`total` en documentos y `current` = la ruta en curso. Cierra con `done`, que lleva las unidades de la
última fase con `processed == total` (`0/0` si no había nada que convertir), como al terminar una exportación. Hasta
2.4.0, `done` llegaba como `0/None`. Un fallo del callback se registra y no para el escaneo.

`deduplicate_streaming` emite `STARTED`, `DUPLICATES_FOUND` (`groups_found`, `warnings`), un
`GROUP_STARTED`/`GROUP_RESOLVED` por grupo y termina con `COMPLETED` (los campos de `DeduplicationSummary`) o con
`CANCELLED` (para entre grupos; los ya movidos quedan en `DEDUP_REPORT.json`).

#### ScanOptions

Modelo inmutable (`frozen`, `extra="forbid"`). Con los valores por defecto, un escaneo de 1.1.0 se comporta como uno
de 1.0.

| Campo | Tipo | Defecto | Descripción |
|---|---|---|---|
| `use_ocr` | `bool` | `True` | Aplicar OCR a imágenes y PDF escaneados (segunda pasada) |
| `use_gpu` | `bool` | `False` | Motor de OCR con GPU (EasyOCR) si está disponible |
| `force` | `bool` | `False` | Ignorar la caché y reconvertirlo todo |
| `include_audio_video` | `bool` | `False` | Incluir audio y vídeo (extra `av`) |
| `extract_images` | `bool` | `False` | Extraer las imágenes de los documentos |
| `use_picture_description` | `bool` | `False` | Describir las imágenes con un modelo de visión |
| `page_markers` | `bool` | `False` | **3.3.0.** Marcar en el Markdown el comienzo de cada página con `<!-- page: N -->` (PDF, imágenes, PowerPoint y Excel); ver [Marcadores de página](formato_conversion.md#marcadores-de-pagina-g58-330) |
| `images_scale` | `0 < float ≤ 4` | `1.0` | **3.3.0.** Escala de las imágenes extraídas de PDF e imágenes (1.0 = 72 ppp). Solo cuenta con `extract_images`; ver [Escala de las imágenes](converter.md#escala-de-las-imagenes-g60-330) |
| `cache_save_every` | `int ≥ 0` | `20` | Guardar la caché cada N documentos convertidos (0: no) |
| `cache_save_seconds` | `float ≥ 0` | `30.0` | Guardar la caché cada X segundos de conversión (0: no) |
| `artifacts_path` | `Path \| None` | `None` | Carpeta de modelos de Docling |
| `allow_model_downloads` | `bool` | `True` | Permitir que Docling descargue modelos |
| `root_name_in_output` | `bool` | `False` | Incluir el nombre de la carpeta escaneada en la ruta de salida |
| `extension_in_output` | `bool` | `False` | **3.6.0.** Conservar la extensión en el nombre de la salida (`acta.pdf.md`); ver [Salidas compartidas](#salidas-compartidas-360) |
| `json_source_path` | `"relative" \| "absolute"` | `"relative"` | `source_path` del JSON de cada documento |
| `max_documents` | `int ≥ 1 \| None` | `None` | **1.1.0.** Parar de forma ordenada tras N conversiones de Docling |
| `document_timeout_s` | `float > 0 \| None` | `None` | **1.1.0.** Segundos máximos por documento y pasada |
| `max_pages` | `int ≥ 1 \| None` | `None` | **3.6.0.** Páginas máximas de un documento (diapositivas, hojas) |
| `max_file_size_mb` | `int ≥ 1 \| None` | `None` | **3.6.0.** Tamaño máximo de un documento, en MB de 1 048 576 bytes |
| `ocr_engine`, `ocr_backend`, `ocr_batch_size` | | `None` | **3.6.0.** Motor, backend y lote del OCR; ver [Opciones de OCR](converter.md#opciones-de-ocr-360) |
| `io_retries` | `int ≥ 0` | `0` | **1.1.0.** Reintentos ante errores de E/S transitorios |
| `io_retry_backoff_s` | `float ≥ 0` | `1.0` | **1.1.0.** Espera antes del primer reintento; se duplica en cada uno |
| `reuse_unchanged_hashes` | `bool` | `False` | **1.1.0.** Reutilizar el hash de la caché si coinciden tamaño y fecha |
| `allow_empty_roots` | `bool` | `False` | **3.7.0.** Aceptar que una carpeta escaneada aparezca vacía cuando la caché tenía documentos suyos; ver [Documentos borrados](#documentos-borrados-370) |
| `repair_outputs` | `bool` | `False` | **4.3.0.** Volver a convertir los documentos sin cambios cuya salida falta o está dañada; ver [Salidas perdidas o dañadas](#salidas-perdidas-o-danadas-430) |
| `exclude_paths` | `list[str]` | `[]` | **1.3.0.** Carpetas o ficheros (rutas absolutas) que no se recorren, ni ellos ni su contenido |
| `ignore_patterns` | `list[str]` | `[]` | **1.3.0.** Patrones `fnmatch` de nombre (fichero o carpeta) que no se recorren, sin distinguir mayúsculas |
| `capture_owner` | `bool` | `False` | **1.5.0.** Guardar la cuenta propietaria de cada documento (`owner_name`); ver [Metadatos de fichero](scanner.md#metadatos-de-fichero-150) |

#### Escaneos por tramos (`max_documents`, G38)

Cada conversión de Docling cuenta una vez: la primera pasada de un documento y su pasada de OCR cuentan por separado.
Al llegar al límite, el escaneo:

1. no empieza el siguiente documento (el que está en curso termina);
2. guarda la caché y el informe de errores;
3. termina con `COMPLETED`, con `stopped_reason="max_documents"` y `remaining` en el resumen.

`remaining` son las conversiones pendientes: documentos sin convertir más candidatos de OCR sin procesar. Lo
convertido queda en la caché y los candidatos de OCR quedan `ocr_pending`, así que la llamada siguiente, con los mismos
argumentos, solo hace lo que falta. El escaneo se ha completado cuando `stopped_reason` es `None`.

```python
options = ScanOptions(use_ocr=True, max_documents=200)
while True:
    summary = await ScanCommand().run(paths, output_dir, cache_db, folders_json, options=options)
    if summary.stopped_reason is None:
        break
```

Si cada tramo se lanza en un proceso nuevo (como el worker de doc_organize_web), la memoria de cada tramo se devuelve
al sistema al terminar ese proceso. Ver [Memoria en escaneos largos](../guides/troubleshooting.md#memoria-en-escaneos-largos).

#### Cancelación (`cancel_token`)

El escaneo para **entre documentos**, también en la fase de OCR desde 1.1.0. El documento en curso termina. Lo ya
convertido, y lo ya procesado con OCR, se guarda en la caché; el resto de candidatos de OCR sigue `ocr_pending`. El
último evento es `CANCELLED`. Hasta 1.0.1, cancelar durante el OCR descartaba los documentos ya procesados en ese lote.

#### Carpetas de red (`io_retries`, `document_timeout_s`, `reuse_unchanged_hashes`, G11)

- **Reintentos**: listar una carpeta, leer los metadatos de un fichero y calcular su hash se repiten hasta
  `io_retries` veces ante un `OSError` transitorio. Se espera `io_retry_backoff_s`, luego el doble, y así
  sucesivamente. No se reintentan los errores que no cambian al repetir: `FileNotFoundError`, `NotADirectoryError`,
  `IsADirectoryError` y `FileExistsError`. Un fichero que agota los reintentos:
    - no aborta la carpeta: queda fuera de este escaneo;
    - aparece en el aviso del evento `SCANNED`, en `ScanSummary.io_errors` y en el `ScanErrorReport` (`error_log_path`);
    - no se da por eliminado: con `force`, ni se borra su salida ni se pierde su entrada de caché.

  Un fichero que desaparece durante el escaneo se omite sin más, como en 1.0.
- **Timeout por documento**: un PDF o una imagen que tarda más de `document_timeout_s` se guarda con las páginas que dio
  tiempo a convertir y queda [a medias](#conversiones-a-medias-360) (3.6.0; antes quedaba en error). Si no dio tiempo a
  ninguna, queda en `ERROR` con la causa («Superado el tiempo máximo de conversión por documento»). El límite lo aplica
  Docling y no cuenta la carga de los modelos. En el resto de formatos queda siempre en `ERROR`: el hilo de Docling no se
  puede interrumpir, sigue hasta terminar en segundo plano y su resultado se descarta. En los dos casos el escaneo sigue
  con el siguiente documento.
- **Sin rehashear lo que no cambia**: con `reuse_unchanged_hashes=True`, un fichero cuya caché tiene el mismo
  `size_bytes` y la misma fecha de modificación (`timestamp`) reutiliza su hash sin leerlo. No detecta un cambio que
  conserve tamaño y fecha. Las entradas anteriores a 1.1.0 no tienen tamaño y se rehashean una vez. Con `force` se
  rehashea todo.
- **Enlaces**: los enlaces simbólicos, y desde 1.1.0 las *junctions* de Windows, no se siguen. Solo se resuelve la
  carpeta raíz indicada.

#### Documentos borrados (3.7.0)

Un escaneo marca con `DocumentStatus.DELETED` (`CacheEntry.status`) los documentos de la caché cuyo original ya no está.
Marcar no borra nada: la conversión sigue en su sitio hasta un escaneo con `force`. `ScanSummary.deleted` cuenta los que se
detectan en ese escaneo, y `check_context_freshness` los da por quitados.

| Situación | Se marca |
|---|---|
| El fichero ya no está y su carpeta se leyó bien | Sí |
| Su carpeta o el propio fichero no se pudieron leer | No |
| Lo cubre una exclusión | No |
| Sigue en disco, pero este escaneo no lo incluye (un vídeo sin `include_audio_video`) | No |
| La carpeta escaneada aparece vacía o deja de responder a mitad | No, con un aviso: puede ser una unidad desmontada |
| Es de una carpeta que no se ha escaneado esta vez | No |
| El original vuelve con el mismo contenido | Se quita la marca, sin reconvertir |

Si has vaciado una carpeta a propósito, `allow_empty_roots=True` marca sus documentos o, con `force`, los borra de la caché
junto con sus conversiones. Solo se vigilan las carpetas escaneadas: una unidad montada en una **subcarpeta** que se cae y
aparece vacía sí se toma por borrada, así que escanéala como carpeta propia.

#### Salidas compartidas (3.6.0)

La salida de un documento sale de su nombre sin la extensión, así que `acta.pdf` y `acta.docx` de una misma carpeta irían
los dos a `acta.md`. Antes, el último sobrescribía al otro y los dos constaban como correctos. Ahora el escaneo lo
comprueba antes de convertir:

- **Se convierte uno solo**: el que ya tiene la salida (figura en su `.json`). Si no la tiene nadie, el que menos veces ha
  fallado y, con empate, el primero por ruta.
- **Los demás quedan en `ERROR`** con el motivo y el nombre del otro. Cuentan en `ScanSummary.output_collisions`, no en
  `conversion_errors`, y no suman intentos: se vuelven a comprobar en cada escaneo y se convierten en cuanto la salida queda
  libre.
- **Un documento excluido, o de una carpeta que no se pudo leer, conserva su salida**: nadie se la quita.
- Dos nombres que solo difieren en mayúsculas comparten salida si la carpeta de destino no las distingue.

Para convertirlos todos, activa `extension_in_output`: cada documento tiene su salida (`acta.pdf.md`, `acta.docx.md`). Es
una opción de todo el proyecto, haya choques o no, para que quien calcule las rutas con `resolve_output_paths` no tenga
que saber si los hubo. Si la cambias en un proyecto ya convertido, escanea con `force`: reconvierte todo y borra las
salidas con el nombre anterior.

#### Salidas perdidas o dañadas (4.3.0)

La caché recuerda que el original no ha cambiado, no que su `.md` y su `.json` sigan ahí. Con `repair_outputs=True` (en el
CLI, `--repair-outputs`), el escaneo mira las dos salidas de cada documento sin cambios y convierte de nuevo **solo** los que
las han perdido. Los cuenta `ScanSummary.broken_outputs` y los avisa el evento `SCANNED`.

- **Qué detecta**: un `.md` o un `.json` que falta, un `.json` vacío, cortado o relleno de ceros, y un `.md` vacío que la
  conversión no dejó vacío. No detecta un fichero dañado por el medio ni imágenes extraídas que falten. Un `.md` corregido a
  mano se respeta.
- **Carpeta de conversiones vacía o que no existe**: no se rehace nada y se avisa, porque puede ser una unidad desmontada. Si se
  borró a propósito, usa `force`.
- **Salidas con el nombre de otras opciones** (`extension_in_output`, `root_name_in_output`): no se dan por perdidas. Cambiar
  esas opciones sigue exigiendo `force`.
- **Sin OCR**: un PDF o una imagen que conserva una de las dos salidas no se rehace, porque sin OCR se podría perder el texto que
  tenía. Se avisa; un escaneo con OCR lo arregla.
- **Coste**: está apagado por defecto porque mira dos ficheros por documento. En una carpeta de Windows montada en Docker Desktop,
  unos 6 ms por documento (una medida con 600). **No se ha medido en carpetas de red** (SMB, NFS).

#### Conversiones a medias (3.6.0)

Docling puede terminar sin haber convertido todas las páginas, porque se agotó el tiempo o porque alguna falló. Ese
documento queda en `SUCCESS`, porque el texto que hay es válido, con `CacheEntry.partial=True`. El motivo está en
`ConversionResult.partial_reason` y las páginas que faltan, en `conversion.pages.unknown` del `.json`.
`ScanSummary.partial` cuenta los de ese escaneo, y `CacheManager.load_cache_page(partial=True)` los lista.

No se reintentan solos, porque podría costar minutos para acabar igual. Se reconvierten con `force` o cuando cambia el
fichero. Si un PDF necesitó OCR, el resultado es el del pase con OCR, que tarda más: con un límite de tiempo justo puede
tener menos páginas que el primero.

#### Límites de entrada (`max_pages`, `max_file_size_mb`, 3.6.0)

Un documento por encima de un límite queda en `ERROR` («Supera el límite de entrada: …») y no se convierte. El de tamaño
se comprueba sin abrir el fichero. El de páginas lo comprueba Docling al abrirlo y solo cuenta en los formatos con
páginas. No suma intentos: al subir el límite, el siguiente escaneo lo convierte. Sin indicarlos no hay límite.

#### Exclusiones (`exclude_paths`, `ignore_patterns`, G41)

Desde 1.3.0, un escaneo puede dejar fuera subcarpetas o ficheros concretos y nombres que encajan con un patrón:

```python
options = ScanOptions(
    exclude_paths=["/mnt/origen/expedientes/borradores", "/mnt/origen/expedientes/old/2023"],
    ignore_patterns=["~$*", "@eaDir", "#recycle", "$RECYCLE.BIN", "System Volume Information"],
)
```

- **`exclude_paths`**: rutas absolutas (una relativa se resuelve contra el directorio actual, como las carpetas
  escaneadas). Se resuelve su carpeta padre y se conserva el último tramo, así que excluir un enlace o una *junction*
  lo quita del árbol sin seguirlo. Se comparan con `os.path.normcase`: sin distinguir mayúsculas en Windows, exactas
  en POSIX. Una exclusión que no existe no es un error; una que es la carpeta escaneada, o la contiene, deja esa raíz
  vacía.
- **`ignore_patterns`**: patrones `fnmatch` (`*`, `?`, `[…]`) sobre el **nombre** de cada fichero o carpeta, nunca
  sobre la ruta, y sin distinguir mayúsculas en ningún sistema. Una carpeta que encaja no se recorre. No se aplican a
  las carpetas escaneadas. Se suman a los nombres que se ignoran siempre (`.git`, `__pycache__`, `.DS_Store`). Cada
  patrón: no vacío, sin `/` ni `\` y de hasta 64 caracteres (`ValidationError` si no).
- **No es un error**: lo excluido no aparece en `ScanResult.unreadable_dirs`/`unreadable_files`, ni en
  `ScanSummary.io_errors`, ni en los avisos.

Qué pasa con lo que ya estaba convertido:

| Situación | Sin `force` | Con `force` |
|---|---|---|
| Pasa a estar excluido o a encajar con un patrón | Se conservan su salida y su entrada de caché; no se procesa | Cuenta como eliminado, igual que un fichero borrado: se borran su salida y su entrada de caché |
| Se quita la exclusión o el patrón | Vuelve al recorrido como `unchanged`: no se reconvierte | Igual |
| Se quita después de un `force` que lo borró | Vuelve como `new` y se reconvierte | Igual |

Con `force` siguen protegidos los documentos de carpetas o ficheros que no se pudieron leer (L-10d, G11). Y si una carpeta
aparece **sin ningún documento** cuando la caché tenía documentos suyos, el escaneo lanza `InvalidPathError` sin borrar
nada (3.5.3): suele ser una unidad de red desmontada. Si la has vaciado a propósito, escanea con
`allow_empty_roots=True` (3.7.0).
`ScanSummary.excluded_cached` cuenta cuántas entradas de la caché anterior al escaneo quedan bajo una exclusión o
encajan con un patrón (en algún tramo de su ruta bajo la carpeta escaneada); se calcula desde la caché, sin recorrer
el disco. Con `force`, son las que se han borrado por estar excluidas.

#### ScanSummary

```python
@dataclass
class ScanSummary:
    scanned: int = 0
    new: int = 0
    modified: int = 0
    unchanged: int = 0
    converted: int = 0
    conversion_errors: int = 0
    ocr_required: int = 0
    ocr_processed: int = 0
    error_retries: int = 0
    error_retries_capped: int = 0
    duration_seconds: float = 0.0
    discovery_duration_seconds: float = 0.0
    total_conversion_seconds: float = 0.0
    io_errors: int = 0                # 1.1.0: ficheros que no se pudieron leer (G11)
    remaining: int = 0                # 1.1.0: conversiones pendientes por max_documents (G38)
    stopped_reason: str | None = None # 1.1.0: "max_documents" o None
    excluded_cached: int = 0          # 1.3.0: entradas de la caché bajo exclusiones o patrones (G41)
    partial: int = 0                  # 3.6.0: documentos convertidos a medias
    output_collisions: int = 0        # 3.6.0: documentos sin convertir porque su salida es la de otro
    deleted: int = 0                  # 3.7.0: documentos de la caché cuyo original ya no está
    broken_outputs: int = 0           # 4.3.0: documentos sin cambios que se rehacen por salida perdida o dañada

    def render(self) -> str           # resumen legible, el que imprime el CLI
```

El evento `COMPLETED` lleva estos campos en `data` (`dataclasses.asdict`). Los campos nuevos se añaden siempre,
con sus valores por defecto si no aplican.

#### DeduplicationSummary

```python
@dataclass
class DeduplicationSummary:
    groups_found: int = 0
    moved: int = 0
    duration_seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    failed_paths: list[str] = field(default_factory=list)
    mode: DedupMode = "move"         # 4.0.0

    def render(self) -> str
```

Resumen del evento `COMPLETED` de `deduplicate_streaming`: `DeduplicationSummary(**event.data, mode=...)`. `mode` (4.0.0, `move`
por defecto) es el modo con el que se llamó; `render()` lo usa para decir si se movió, se copió o solo se informó.

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `ScanCommand` | Orquesta escaneo, caché y conversión (`run`, `run_streaming`) y la deduplicación por grupos (`deduplicate_streaming`). |
| `ScanOptions` | Opciones del escaneo: modelo inmutable que sustituye a los indicadores sueltos de `run`. |
| `ScanSummary` | Resumen del escaneo; viaja en `data` del evento `COMPLETED` y `render()` da el texto que imprime el CLI. |
| `DeduplicationSummary` | Resumen del evento `COMPLETED` de `deduplicate_streaming`. |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `validators.FolderValidator` | Valida las carpetas y las guarda en `folders_json` | Sí | — |
| `scanner.DocumentScanner` | Recorrido y hash de los documentos | Sí | — |
| `cache.CacheManager` | Caché del escaneo (`cache_db`) | Sí | — |
| `converter.DocumentConverter`, `OCRScheduler` | Conversión y segunda pasada de OCR | Sí | — |
| `dedup.DeduplicationManager` | Grupos de duplicados de `deduplicate_streaming` | Sí | — |
| `core.progress` (`CancelToken`, `ProgressCallback`) | Cancelación y progreso | Sí | — |
| `core.exceptions.OperationCancelledError` | Cancelación en `run` | Sí | — |

## 5. Ejemplos Relacionados

- [Escanear y convertir con ScanCommand](../examples/scan-command.md): escaneo con `ScanOptions`, progreso con `ProgressEvent` y `ScanSummary` en tres pasadas (nuevos, sin cambios y modificado)
