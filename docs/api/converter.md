# Converter — Referencia Técnica

API Reference para conversión de documentos.

## 1. Arquitectura y Diseño

```mermaid
classDiagram
    class DocumentConverter {
        -logger: Logger
        -converter_pool: dict
        +convert_document(source: DocumentMetadata, output_dir: Path, use_ocr: bool, use_gpu: bool, extract_images: bool, use_picture_description: bool, scan_roots: Sequence[str]) ConversionResult
    }
    
    class OCRScheduler {
        -converter: DocumentConverter
        +process_with_ocr(docs: list[DocumentMetadata], output_dir: Path, use_gpu: bool, extract_images: bool, use_picture_description: bool, scan_roots: Sequence[str]) list[ConversionResult]
    }
    
    class ConversionResult {
        +source_path: str
        +markdown_path: str | None
        +json_path: str | None
        +success: bool
        +error: str | None
        +source_sha256: str | None
        +ocr_required: bool
        +duration_seconds: float
        +images_dir: str | None
        +picture_description_applied: bool
    }
    
    DocumentConverter --> ConversionResult
    OCRScheduler --> DocumentConverter
```

## 2. API Reference

### Autodoc

*No aplica para este módulo.*

### Contratos

#### DocumentConverter

```python
class DocumentConverter:
    def __init__(self, *, artifacts_path: Path | str | None = None, allow_model_downloads: bool = True) -> None
    async def __aenter__(self) -> Self
    async def __aexit__(self, *exc_info: object) -> None
    
    async def convert_document(
        self,
        source_doc: DocumentMetadata,
        output_dir: Path,
        use_ocr: bool = False,
        use_gpu: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        scan_roots: Sequence[str] = (),
        *,
        include_root_name: bool = False,
        json_source_path: Literal["relative", "absolute"] = "relative",
        timeout_s: float | None = None,  # 1.1.0
        ocr_trigger: Literal["requested", "ocr_required"] = "requested",  # 2.17.0
    ) -> ConversionResult
    
    # Alias de doc_organize.projects.layout (desde 0.12.0, sin Docling)
    @staticmethod
    def resolve_output_paths(
        full_path: str, output_dir: Path, scan_roots: Sequence[str] = (), *, include_root_name: bool = False
    ) -> tuple[Path, Path]
    @staticmethod
    def resolve_images_dir(markdown_path: Path) -> Path
```

**Carpeta de modelos (0.12.0)**: `artifacts_path` se pasa a Docling (`PdfPipelineOptions.artifacts_path`), que carga
los modelos solo de esa carpeta (descargados antes con `docling-tools models download`). Con
`allow_model_downloads=False` hace falta una carpeta (la indicada o `DOCLING_ARTIFACTS_PATH`); antes del primer
PDF/imagen se inicializa el pipeline y, si falta un modelo, se lanza `ModelsNotAvailableError` (se propaga: no es un
fallo de un documento). Word, Excel, HTML… no usan modelos y no se comprueban.

| Parámetro | Tipo | Descripción |
|---|---|---|
| `source_doc` | `DocumentMetadata` | Documento a convertir |
| `output_dir` | `Path` | Directorio destino para .md y .json |
| `use_ocr` | `bool` | Usar OCR para documentos sin texto extraíble |
| `use_gpu` | `bool` | Usar GPU para OCR (requiere CUDA) |
| `extract_images` | `bool` | Extrae imágenes embebidas a `img/<stem>/` junto al `.md` y las referencia (`ImageRefMode.REFERENCED`) en vez del placeholder por defecto. Solo tiene efecto real en documentos PDF/imagen |
| `use_picture_description` | `bool` | Genera descripción textual de cada imagen (modelo local `smolvlm_picture_description`) en el `.json`. Solo tiene efecto en documentos PDF/imagen (`StandardPdfPipeline`); se ignora sin error en el resto de formatos |
| `scan_roots` | `Sequence[str]` | Carpetas raíz indicadas por el usuario al escanear. Si `source_doc.full_path` cuelga de alguna, `output_dir` replica esa jerarquía relativa a la raíz (no la ruta absoluta completa del disco de origen). Vacío por defecto: sin ninguna raíz conocida, la salida se aplana a `output_dir/<stem>` |
| `include_root_name` | `bool` | Antepone el nombre de la raíz a la ruta de salida (`2024/x/a.md`), para que varias raíces no colisionen (0.12.0). Por defecto `False` |
| `json_source_path` | `"relative" \| "absolute"` | `source_path` del `.json`: relativo a la raíz escaneada, en POSIX (por defecto desde 0.12.0), o la ruta absoluta (lo de antes) |
| `timeout_s` | `float \| None` | 1.1.0. Segundos máximos de Docling para este documento. Si se superan, el resultado es `success=False` con esa causa y no se escribe salida. El hilo de Docling sigue hasta terminar en segundo plano (no se puede interrumpir) y su resultado se descarta; el convertidor de ese modo se descarta también y el siguiente documento vuelve a cargar los modelos. `None`: sin límite |
| `ocr_trigger` | `"requested" \| "ocr_required"` | 2.17.0. Por qué se pide el OCR, para `conversion.options.ocr.automatic` del `.json`: `"requested"` (lo pidió quien llama) u `"ocr_required"` (segundo pase automático; lo pasa `OCRScheduler`). No cambia la conversión |

| Retorno | Tipo | Descripción |
|---|---|---|
| `source_path` | `str` | Ruta del documento original |
| `markdown_path` | `str \| None` | Ruta del .md generado (si éxito) |
| `json_path` | `str \| None` | Ruta del .json generado (si éxito) |
| `success` | `bool` | `True` si conversión completó |
| `error` | `str \| None` | Mensaje de error (si falló) |
| `ocr_required` | `bool` | `True` si necesita segunda pasada con OCR |
| `duration_seconds` | `float` | Duración de conversión |
| `source_sha256` | `str \| None` | 2.0.0. SHA-256 del original según la caché, para `check_context_freshness`; no lo rellena `convert_document` |
| `images_dir` | `str \| None` | Carpeta con las imágenes extraídas (`img/<stem>/`), si `extract_images=True` y el documento tenía alguna |
| `picture_description_applied` | `bool` | `True` si `use_picture_description=True` tuvo efecto real (solo PDF/imagen) |

**Salida (formato 2, 2.17.0)**: el `.json` lleva el bloque `conversion` (versión del formato y de las librerías,
opciones efectivas, calidad de Docling, inventario de páginas, título del documento y huella del Markdown) y, por
fragmento, `id`, `labels`, tablas en Markdown con cabecera (`table_ordinal`, `sheet`) y las descripciones automáticas
fuera de `text`. Ver [Formato del `.json` de conversión](formato_conversion.md).

**Excepciones**:
- No relanza los fallos de un documento; devuelve resultado con `success=False`
- `ConversionError` si se usa fuera de `async with` (error de programación, se propaga)
- `ModelsNotAvailableError` con `allow_model_downloads=False` si faltan modelos (0.12.0)

---

#### OCRScheduler

```python
class OCRScheduler:
    def __init__(self, *, artifacts_path: Path | str | None = None, allow_model_downloads: bool = True) -> None

    async def process_with_ocr(
        self,
        docs: list[DocumentMetadata],
        output_dir: Path,
        use_gpu: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        scan_roots: Sequence[str] = (),
        progress_callback: Callable[[DocumentMetadata, int, int], Awaitable[None]] | None = None,
        *,
        include_root_name: bool = False,
        json_source_path: Literal["relative", "absolute"] = "relative",
        timeout_s: float | None = None,           # 1.1.0
        cancel_token: CancelToken | None = None,  # 1.1.0
        max_documents: int | None = None,         # 1.1.0
    ) -> list[ConversionResult]
```

| Parámetro | Tipo | Descripción |
|---|---|---|
| `docs` | `list[DocumentMetadata]` | Documentos que requieren OCR |
| `output_dir` | `Path` | Directorio destino |
| `use_gpu` | `bool` | Usar GPU (EasyOCR + CUDA) |
| `extract_images` | `bool` | Igual que en `convert_document`; propagado desde la primera pasada para que un documento con OCR no pierda esta opción |
| `use_picture_description` | `bool` | Igual que en `convert_document`, propagado desde la primera pasada |
| `scan_roots` | `Sequence[str]` | Igual que en `convert_document`; debe coincidir con la primera pasada para que ambas calculen la misma ruta de salida para un mismo documento |
| `progress_callback` | `Callable \| None` | `await progress_callback(doc, index, total)` justo antes de cada documento |
| `include_root_name`, `json_source_path` | | Igual que en `convert_document`; deben coincidir con la primera pasada |
| `timeout_s` | `float \| None` | 1.1.0. Límite por documento, igual que en `convert_document` |
| `cancel_token` | `CancelToken \| None` | 1.1.0. Si se cancela, para **entre documentos** sin lanzar excepción: el documento en curso termina |
| `max_documents` | `int \| None` | 1.1.0. Procesa como mucho estos documentos |

| Retorno | Tipo | Descripción |
|---|---|---|
| | `list[ConversionResult]` | Un resultado por documento procesado, en el orden de `docs`. Con `cancel_token` o `max_documents` puede tener menos elementos que `docs`: los que faltan son los del final, sin procesar |

#### Entrada

| Parámetro | Validación | Impacto si falla |
|---|---|---|
| Uso como `async with` | `_get_docling` | `ConversionError` (se propaga) |
| Documento legible y formato soportado | Docling | `success=False` y `error` en el resultado |
| Tiempo por documento | `timeout_s` | `success=False` con la causa del límite |

#### Salida

```python
class ConversionResult(BaseModel):  # doc_organize.core.models
    source_path: str
    markdown_path: str | None = None
    json_path: str | None = None
    success: bool
    error: str | None = None
    source_sha256: str | None = None  # 2.0.0
    ocr_required: bool = False
    duration_seconds: float = 0.0
    images_dir: str | None = None
    picture_description_applied: bool = False
```

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `DocumentConverter` | Context manager para conversión de documentos. |
| `OCRScheduler` | Reconvierte batch de documentos con OCR. |
| `ConversionResult` | Resultado de cada conversión (`doc_organize.core.models`). |

### Notas Internas

- **Pool de convertidores**: Cachea por `(use_ocr, use_gpu, extract_images, use_picture_description)` para evitar reinicialización
- **Non-blocking**: Usa `asyncio.to_thread()` para I/O CPU-intensivo
- **Detección OCR**: Si el documento es PDF/imagen (`InputFormat.PDF`/`IMAGE`) y `parse_score == NaN`, marca `ocr_required=True`. El resto de formatos (docx, xlsx, pptx, html…) usan `SimplePipeline`, que no calcula `parse_score` (queda `NaN` por defecto): nunca requieren OCR (desde 1.0.1)
- **Errores capturados**: Nunca relanza en `convert_document()`
- **`InputFormat.IMAGE`**: configurado explícitamente con las mismas opciones que `InputFormat.PDF` (`StandardPdfPipeline`) — sin esto, docling aplicaba sus valores por defecto (`do_ocr=True`) a imágenes sueltas, ignorando `use_ocr`
- **`extract_images`**: usa `DoclingDocument.save_as_markdown(artifacts_dir=..., image_mode=ImageRefMode.REFERENCED)` con un `artifacts_dir` relativo `img/<stem>` (namespaced por documento, para que dos documentos en el mismo `output_dir` no compartan imágenes); si el documento no genera ninguna imagen, la carpeta vacía se borra y `images_dir` queda `None`
- **`use_picture_description`**: solo tiene efecto si el documento resuelve a `InputFormat.PDF`/`InputFormat.IMAGE` (`StandardPdfPipeline`); el resto de formatos usan `SimplePipeline`, que no tiene ese paso — se acepta el flag sin error pero `picture_description_applied` queda en `False`
- **`scan_roots` / `resolve_output_paths`**: la ruta de salida se calcula relativa a la raíz de escaneo que contiene al documento, nunca replicando la ruta absoluta completa del disco de origen bajo `output_dir` — si ninguna raíz coincide, se aplana a `output_dir/<stem>`. Sin esto, un `output_dir` ubicado en otra rama del árbol de ficheros que la raíz escaneada podía generar una jerarquía duplicada e inexistente al escribir (p.ej. imágenes extraídas de un `.docx`)
- **Espacios/puntos finales en nombres de origen**: `resolve_output_paths` aplica `rstrip(" .")` a cada segmento de la ruta mirroreada (carpetas intermedias y `stem` final). Windows quita esos caracteres solo del último componente de una ruta al crearla, pero no al referenciarlo después como componente intermedio — un `stem` como `"Anti SPAM correo Virtual Desk "` (con espacio final) generaba una carpeta `img/<stem>/` sin el espacio, y una escritura posterior dentro de ella buscaba el nombre con espacio, inexistente (`[Errno 2] No such file or directory`)
- **Mensaje de error vacío**: si la excepción capturada en `convert_document()` no lleva mensaje (`str(exc) == ""`), `ConversionResult.error` usa un texto de respaldo (`"{TipoDeExcepcion} sin mensaje de error"`) en vez de quedar en blanco; el traceback completo igualmente se registra en el log (`exc_info=True`). Para `MemoryError` (sin mensaje propio por diseño de Python) se usa un mensaje específico con el tamaño del documento (`source_doc.size_bytes`) en vez del fallback genérico

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `docling` | Conversión principal (DocumentConverter) | Sí | — |
| `docling.InputFormat`, `EasyOcrOptions`, `PdfPipelineOptions`, `smolvlm_picture_description` | Configuración de Docling | Sí | — |
| `docling_core.types.doc.base.ImageRefMode` | Modo de referencia de imágenes al exportar Markdown | Sí | — |
| `docling_core.types.doc.items.picture.picture.PictureItem` | Descripciones de imagen para el `.json` (`meta.description` o, en Docling antiguo, las anotaciones) | Sí | — |
| `docling_core.transforms.serializer.markdown` (`MarkdownTableSerializer`, `MarkdownPictureSerializer`) | Serializador de los fragmentos del formato 2 (`converter/conversion_format.py`): tablas en Markdown, sin descripciones en el texto | Sí | — |
| `core.models.ConversionResult`, `DocumentMetadata` | Modelos | Sí | — |
| `core.exceptions.ConversionError`, `ModelsNotAvailableError` | Excepciones | Sí | — |
| `utils.logging` | Logging | Sí | — |

## 5. Ejemplos Relacionados

- [Convertir documentos a Markdown](../examples/converter-convert.md)
