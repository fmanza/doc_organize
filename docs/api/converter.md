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
        page_markers: bool = False,  # 3.3.0
        images_scale: float = 1.0,   # 3.3.0
        # 3.6.0
        include_extension: bool = False,
        max_pages: int | None = None,
        max_file_size_mb: int | None = None,
        ocr_engine: Literal["auto", "rapidocr", "easyocr"] | None = None,
        ocr_backend: Literal["onnxruntime", "openvino", "paddle", "torch"] | None = None,
        ocr_batch_size: int | None = None,
    ) -> ConversionResult
    
    # Alias de doc_organize.projects.layout (desde 0.12.0, sin Docling)
    @staticmethod
    def resolve_output_paths(
        full_path: str, output_dir: Path, scan_roots: Sequence[str] = (), *,
        include_root_name: bool = False, include_extension: bool = False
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
| `timeout_s` | `float \| None` | 1.1.0. Segundos máximos de Docling para este documento, sin contar la carga de los modelos. En PDF e imágenes (3.6.0) lo aplica Docling: para, y las páginas hechas se guardan con `partial=True`; si no dio tiempo a ninguna, `success=False`. En el resto de formatos, `success=False` sin escribir salida: el hilo de Docling sigue en segundo plano hasta terminar y el siguiente documento usa otro convertidor. `None`: sin límite |
| `include_extension` | `bool` | 3.6.0. Conserva la extensión en el nombre de la salida (`acta.pdf.md`). Por defecto `False` |
| `max_pages` | `int \| None` | 3.6.0. Páginas máximas (diapositivas, hojas). Con más, `success=False` y no se convierte. `None`: sin límite |
| `max_file_size_mb` | `int \| None` | 3.6.0. Tamaño máximo en MB de 1 048 576 bytes. Por encima, `success=False` y ni se abre. `None`: sin límite |
| `ocr_engine`, `ocr_backend`, `ocr_batch_size` | | 3.6.0. Ver [Opciones de OCR](#opciones-de-ocr-360) |
| `ocr_trigger` | `"requested" \| "ocr_required"` | 2.17.0. Por qué se pide el OCR, para `conversion.options.ocr.automatic` del `.json`: `"requested"` (lo pidió quien llama) u `"ocr_required"` (segundo pase automático; lo pasa `OCRScheduler`). No cambia la conversión |
| `page_markers` | `bool` | 3.3.0 (G58). Marca en el `.md` el comienzo de cada página con una línea `<!-- page: N -->`, en PDF, imágenes, PowerPoint (una página por diapositiva) y Excel (una por hoja). Contrato en [Marcadores de página](formato_conversion.md#marcadores-de-pagina-g58-330). Por defecto `False`: el `.md` de siempre |
| `images_scale` | `float` | 3.3.0 (G60). Escala de las imágenes extraídas de PDF e imágenes: 1.0 (por defecto) son 72 ppp. Solo cuenta con `extract_images=True`. Mayor que 0 y como mucho `MAX_IMAGES_SCALE` (4.0); fuera de rango, `ValueError`. Coste medido en [Escala de las imágenes](#escala-de-las-imagenes-g60-330) |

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
| `partial` | `bool` | 3.6.0. Hay salida, pero incompleta: faltan páginas o Docling anotó errores. Va siempre con `success=True` |
| `partial_reason` | `str \| None` | 3.6.0. Qué falta y por qué: «Faltan 4 de 10 páginas (4-6, 10): se agotó el tiempo máximo» |

**Salida (formato 2, 2.17.0)**: el `.json` lleva el bloque `conversion` (versión del formato y de las librerías,
opciones efectivas, calidad de Docling, inventario de páginas, título del documento y huella del Markdown) y, por
fragmento, `id`, `labels`, tablas en Markdown con cabecera (`table_ordinal`, `sheet`) y las descripciones automáticas
fuera de `text`. Ver [Formato del `.json` de conversión](formato_conversion.md).

**Excepciones**:
- No relanza los fallos de un documento; devuelve resultado con `success=False`
- `ConversionError` si se usa fuera de `async with` (error de programación, se propaga)
- `ModelsNotAvailableError` con `allow_model_downloads=False` si faltan modelos (0.12.0)
- `ValueError` si `images_scale` está fuera de rango (3.3.0) o las opciones de OCR no se pueden combinar (3.6.0); es un
  error de programación y se propaga

#### Opciones de OCR (3.6.0)

| Parámetro | Valores | Por defecto |
|---|---|---|
| `ocr_engine` | `"rapidocr"`, `"easyocr"` o `"auto"` (el que elija Docling según lo instalado) | EasyOCR con `use_gpu`; sin ella, `"auto"` |
| `ocr_backend` | Solo con `"rapidocr"`: `"onnxruntime"`, `"openvino"`, `"paddle"` o `"torch"` | El de Docling (`"onnxruntime"`) |
| `ocr_batch_size` | Páginas por lote, 1 o más | El de Docling (4) |

El backend elegido tiene que estar instalado: doc_organize solo instala `onnxruntime`. Si falta, cada documento con OCR
queda en error con esa causa. RapidOCR también puede usar la GPU según el backend; el dispositivo lo decide Docling
(variable `DOCLING_DEVICE`), no `use_gpu`. Los valores por defecto son los de siempre: no hay una medida con GPU que
justifique cambiarlos.

#### Escala de las imágenes (G60, 3.3.0)

`images_scale` es la escala con que Docling recorta cada figura de un PDF o de una imagen: 1.0 son 72 ppp (el tamaño
de la página en puntos), 2.0 el doble en cada dirección. Solo se aplica con `extract_images=True`: Docling renderiza
cada página también a esa escala, aunque no guarde ninguna imagen, así que fuera de `extract_images` encarecería
todos los PDF sin ningún efecto.

Medición con `scripts/measure_conversion_options.py` (corpus sintético de 10 páginas con texto, figuras rasterizadas,
gráficos y tablas; 3 repeticiones por escala, cada una en un proceso propio y con los modelos ya cargados; Windows 11,
CPU, sin OCR; docling 2.156.0):

| Escala | Segundos por página (mediana) | `img/` (10 figuras) | Memoria máxima del proceso |
|---|---|---|---|
| 1.0 | 0,78 | 0,9 MiB | 1803 MiB |
| 2.0 | 0,80 (× 1,03) | 2,7 MiB (× 2,87) | 1846 MiB (× 1,02) |

El tiempo y la memoria apenas cambian: los dominan los modelos de maquetación y de tablas, no el renderizado. Lo que
crece es el disco, casi con el cuadrado de la escala. El valor por defecto sigue en 1.0; 2.0 es razonable cuando las
imágenes se van a ver ampliadas (un visor, una ficha) y el disco no aprieta. Son documentos sintéticos y una sola
máquina: en documentos con muchas figuras grandes, el disco y la memoria crecerán más.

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
        page_markers: bool = False,               # 3.3.0
        images_scale: float = 1.0,                # 3.3.0
        # 3.6.0: include_extension, max_pages, max_file_size_mb, ocr_engine, ocr_backend, ocr_batch_size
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
| `page_markers`, `images_scale` | | 3.3.0. Igual que en `convert_document`. Solo se pasan a `convert_document` si no son los de por defecto |
| `include_extension`, `max_pages`, `max_file_size_mb`, `ocr_engine`, `ocr_backend`, `ocr_batch_size` | | 3.6.0. Igual que en `convert_document`. `include_extension` debe coincidir con la primera pasada |

| Retorno | Tipo | Descripción |
|---|---|---|
| | `list[ConversionResult]` | Un resultado por documento procesado, en el orden de `docs`. Con `cancel_token` o `max_documents` puede tener menos elementos que `docs`: los que faltan son los del final, sin procesar |

#### Entrada

| Parámetro | Validación | Impacto si falla |
|---|---|---|
| Uso como `async with` | `_get_docling` | `ConversionError` (se propaga) |
| Documento legible y formato soportado | Docling | `success=False` y `error` en el resultado |
| Tiempo por documento | `timeout_s` | PDF e imágenes: `partial=True` con las páginas hechas, o `success=False` si no hay ninguna. Resto: `success=False` |
| Páginas y tamaño (3.6.0) | `max_pages`, `max_file_size_mb` | `success=False`; no se convierte nada |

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
    partial: bool = False              # 3.6.0
    partial_reason: str | None = None  # 3.6.0
```

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `DocumentConverter` | Context manager para conversión de documentos. |
| `OCRScheduler` | Reconvierte batch de documentos con OCR. |
| `ConversionResult` | Resultado de cada conversión (`doc_organize.core.models`). |

### Notas Internas

- **Pool de convertidores**: Cachea por `(use_ocr, use_gpu, extract_images, use_picture_description, images_scale)` y, desde 3.6.0, el límite de tiempo de Docling y las opciones de OCR, para evitar reinicialización. Sin `extract_images`, la escala no cuenta (vale 1.0 en la clave), así que no separa modos
- **Non-blocking**: Usa `asyncio.to_thread()` para I/O CPU-intensivo
- **Detección OCR**: Si el documento es PDF/imagen (`InputFormat.PDF`/`IMAGE`) y `parse_score == NaN`, marca `ocr_required=True`. El resto de formatos (docx, xlsx, pptx, html…) usan `SimplePipeline`, que no calcula `parse_score` (queda `NaN` por defecto): nunca requieren OCR (desde 1.0.1)
- **Errores capturados**: Nunca relanza en `convert_document()`
- **`InputFormat.IMAGE`**: configurado explícitamente con las mismas opciones que `InputFormat.PDF` (`StandardPdfPipeline`) — sin esto, docling aplicaba sus valores por defecto (`do_ocr=True`) a imágenes sueltas, ignorando `use_ocr`
- **`extract_images`**: usa `DoclingDocument.save_as_markdown(artifacts_dir=..., image_mode=ImageRefMode.REFERENCED)` con un `artifacts_dir` relativo `img/<stem>` (namespaced por documento, para que dos documentos en el mismo `output_dir` no compartan imágenes); si el documento no genera ninguna imagen, la carpeta vacía se borra y `images_dir` queda `None`
- **`page_markers`** (3.3.0): el `.md` lo escribe un serializador propio (`conversion_format.page_marked_markdown`, una subclase de `MarkdownDocSerializer` que solo redefine `serialize_doc`), no `page_break_placeholder` de Docling, que pierde el número de página y coloca mal los saltos en los documentos con grupos (PowerPoint). Con `extract_images`, las figuras las guarda `conversion_format.with_saved_pictures` con los mismos nombres y bytes que `save_as_markdown` (hay un test que lo compara). Sin la opción, las llamadas a Docling son las de siempre
- **`images_scale`** (3.3.0): se aplica a `PdfPipelineOptions.images_scale` solo con `extract_images`. Docling renderiza cada página también a esa escala, aunque no guarde ninguna imagen, así que fuera de `extract_images` encarecería todos los PDF sin ningún efecto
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
| `docling_core.transforms.serializer.markdown` (`MarkdownTableSerializer`, `MarkdownPictureSerializer`, `MarkdownDocSerializer`) | Serializador de los fragmentos del formato 2 (`converter/conversion_format.py`): tablas en Markdown, sin descripciones en el texto; y el de los marcadores de página (3.3.0) | Sí | — |
| `core.models.ConversionResult`, `DocumentMetadata` | Modelos | Sí | — |
| `core.exceptions.ConversionError`, `ModelsNotAvailableError` | Excepciones | Sí | — |
| `utils.logging` | Logging | Sí | — |

## 5. Ejemplos Relacionados

- [Convertir documentos a Markdown](../examples/converter-convert.md)
