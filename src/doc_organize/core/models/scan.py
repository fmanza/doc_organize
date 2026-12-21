"""Opciones del escaneo e históricos de errores y tiempos."""

from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ScanErrorEntry(BaseModel):
    """Un documento cuya conversión/OCR falló en una ejecución de escaneo concreta."""

    file_path: str = Field(..., description="Ruta absoluta al fichero que falló")
    error_message: str = Field(..., description="Mensaje de error capturado")
    error_retry_count: int = Field(..., description="Fallos consecutivos acumulados en este fichero, incluido este")
    capped: bool = Field(
        default=False,
        description="Si el fichero alcanzó MAX_AUTO_ERROR_RETRIES y no se reintentó automáticamente en esta ejecución",
    )


class ScanErrorReport(BaseModel):
    """Errores de conversión/OCR producidos en una ejecución de `ScanCommand.run_streaming()`.

    Se persiste solo cuando `entries` no está vacío (append-only, una línea JSON por
    ejecución con errores, mismo patrón que `DEDUP_HISTORY.jsonl`): un escaneo sin
    ningún error no añade línea al histórico, para que este quede acotado a lo
    relevante para la gestión de errores en vez de crecer con cada escaneo rutinario.
    """

    scan_run_id: str = Field(..., description="Identificador único de esta ejecución de escaneo (UUID4 hex)")
    timestamp: str = Field(..., description="Timestamp ISO 8601 de finalización del escaneo")
    total_scanned: int = Field(..., description="Total de documentos escaneados en esta ejecución")
    entries: list[ScanErrorEntry] = Field(default_factory=list, description="Errores detectados en esta ejecución")


class ScanRunReport(BaseModel):
    """Duración de una ejecución de `ScanCommand.run_streaming()` (histórico de tiempos).

    Se persiste siempre (append-only, una línea JSON por ejecución, mismo patrón que
    `ScanErrorReport`), a diferencia de `ScanErrorReport` que solo se escribe si hubo
    errores: aquí el objetivo es visibilidad de cuánto tarda cada escaneo, incluidas
    ejecuciones canceladas o interrumpidas por una excepción (`completed=False`).
    """

    scan_run_id: str = Field(..., description="Identificador único de esta ejecución de escaneo (UUID4 hex)")
    started_at: str = Field(..., description="Timestamp ISO 8601 de inicio del escaneo")
    finished_at: str = Field(..., description="Timestamp ISO 8601 de fin (éxito, error o cancelación)")
    duration_seconds: float = Field(..., description="Tiempo total transcurrido entre inicio y fin")
    total_scanned: int = Field(..., description="Total de documentos escaneados en esta ejecución (0 si no llegó a escanear)")
    completed: bool = Field(..., description="Si el escaneo llegó a emitir el evento COMPLETED, o se interrumpió antes")
    discovery_duration_seconds: float | None = Field(
        default=None, description="Tiempo empleado en descubrir/hashear ficheros (None en históricos previos a este campo)"
    )
    total_conversion_seconds: float | None = Field(
        default=None,
        description="Suma de la duración de conversión de cada documento procesado, incluido OCR (None en históricos previos a este campo)",
    )


#: Longitud máxima de un patrón de `ScanOptions.ignore_patterns` (G41, 1.3.0).
MAX_IGNORE_PATTERN_LENGTH: Final = 64

#: Escala máxima de las imágenes extraídas (`ScanOptions.images_scale`, G60, 3.3.0). La pone doc_organize por memoria:
#: el recorte de cada figura crece con el cuadrado de la escala. Docling no impone ninguna.
MAX_IMAGES_SCALE: Final = 4.0


class ScanOptions(BaseModel):
    """Opciones de un escaneo (G13): sustituyen a los indicadores sueltos de `ScanCommand.run`/`run_streaming`.

    Pasarlas con `options=ScanOptions(...)` evita desordenar argumentos posicionales del mismo tipo.

    Example:
        >>> ScanOptions(use_ocr=True).use_gpu
        False
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    use_ocr: bool = Field(default=True, description="Aplicar OCR a imágenes y PDF escaneados")
    use_gpu: bool = Field(default=False, description="Usar la GPU para el OCR si está disponible")
    force: bool = Field(default=False, description="Ignorar la caché y reconvertirlo todo")
    include_audio_video: bool = Field(default=False, description="Incluir audio y vídeo (requiere el extra `av`)")
    extract_images: bool = Field(default=False, description="Extraer las imágenes de los documentos")
    use_picture_description: bool = Field(default=False, description="Describir las imágenes con un modelo de visión")
    page_markers: bool = Field(
        default=False,
        description=(
            "Marcar en el Markdown el comienzo de cada página con una línea `<!-- page: N -->` (G58, 3.3.0). "
            "Solo hay páginas en PDF, imágenes, PowerPoint (una por diapositiva) y Excel (una por hoja)"
        ),
    )
    images_scale: float = Field(
        default=1.0,
        gt=0,
        le=MAX_IMAGES_SCALE,
        description=(
            "Escala de las imágenes extraídas de PDF e imágenes (1.0 = 72 ppp; G60, 3.3.0). Solo cuenta con `extract_images`: "
            f"más escala, más resolución, tiempo y disco. Hasta {MAX_IMAGES_SCALE:g}"
        ),
    )
    cache_save_every: int = Field(default=20, ge=0, description="Guardar la caché cada N documentos convertidos (0: no)")
    cache_save_seconds: float = Field(default=30.0, ge=0, description="Guardar la caché cada X segundos de conversión (0: no)")
    artifacts_path: Path | None = Field(default=None, description="Carpeta de modelos de Docling (sin ella, Docling los descarga)")
    allow_model_downloads: bool = Field(
        default=True, description="Permitir que Docling descargue modelos; con `False` falta un modelo → `ModelsNotAvailableError`"
    )
    root_name_in_output: bool = Field(default=False, description="Incluir el nombre de la carpeta escaneada en la ruta de salida")
    json_source_path: Literal["relative", "absolute"] = Field(
        default="relative", description="`source_path` del JSON de cada documento: relativo a la carpeta escaneada o absoluto"
    )
    max_documents: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Parar de forma ordenada tras N conversiones de Docling (primera pasada y OCR cuentan por separado); "
            "lo pendiente sigue en la llamada siguiente (G38, 1.1.0). None: sin límite"
        ),
    )
    document_timeout_s: float | None = Field(
        default=None, gt=0, description="Segundos máximos por documento y pasada; el que los supera queda en error (G11). None: sin límite"
    )
    io_retries: int = Field(
        default=0, ge=0, description="Reintentos ante errores de E/S transitorios al listar, leer, hashear y copiar (G11). 0: ninguno"
    )
    io_retry_backoff_s: float = Field(default=1.0, ge=0, description="Espera antes del primer reintento de E/S; se duplica en cada reintento (G11)")
    reuse_unchanged_hashes: bool = Field(
        default=False,
        description=(
            "No rehashear un fichero cuyo tamaño y fecha de modificación coinciden con la caché: se reutiliza su hash (G11). "
            "No detecta un cambio que conserve tamaño y fecha"
        ),
    )
    capture_owner: bool = Field(
        default=False,
        description=(
            "Guardar la cuenta propietaria de cada documento en `DocumentMetadata.owner_name` y en la caché (1.5.0). "
            "Desactivado por defecto: es un dato personal y en Windows cuesta una llamada al sistema por fichero"
        ),
    )
    exclude_paths: list[str] = Field(
        default_factory=list,
        description=(
            "Carpetas o ficheros (rutas absolutas) que no se recorren, ni ellos ni su contenido (G41, 1.3.0). "
            "Sin `force`, lo ya convertido se conserva; con `force`, cuenta como eliminado"
        ),
    )
    ignore_patterns: list[str] = Field(
        default_factory=list,
        description=(
            "Patrones `fnmatch` sobre el nombre de cada fichero o carpeta (nunca la ruta), sin distinguir mayúsculas, "
            f"que no se recorren; se suman a `IGNORED_NAMES` (G41, 1.3.0). Hasta {MAX_IGNORE_PATTERN_LENGTH} caracteres, "
            "sin separadores"
        ),
    )

    @field_validator("exclude_paths")
    @classmethod
    def _non_empty_paths(cls, paths: list[str]) -> list[str]:
        if any(not path.strip() for path in paths):
            raise ValueError("exclude_paths no admite rutas vacías")
        return paths

    @field_validator("ignore_patterns")
    @classmethod
    def _valid_patterns(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            if not pattern.strip():
                raise ValueError("ignore_patterns no admite patrones vacíos")
            if "/" in pattern or "\\" in pattern:
                raise ValueError(f"ignore_patterns son patrones de nombre, sin separadores: {pattern!r}")
            if len(pattern) > MAX_IGNORE_PATTERN_LENGTH:
                raise ValueError(f"ignore_patterns admite hasta {MAX_IGNORE_PATTERN_LENGTH} caracteres: {pattern!r}")
        return patterns
