"""Enumeraciones de los modelos de doc_organize."""

from enum import Enum

# ===== Enumeraciones =====


class DocumentStatus(str, Enum):
    """Estado de un documento en el pipeline."""

    NEW = "new"
    UNCHANGED = "unchanged"
    MODIFIED = "modified"
    DELETED = "deleted"


class ConversionStatus(str, Enum):
    """Estado de progreso de la conversión."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    SUCCESS = "success"
    ERROR = "error"
    OCR_PENDING = "ocr_pending"
    OCR_IN_PROGRESS = "ocr_in_progress"


class DuplicateReason(str, Enum):
    """Motivo por el que se agrupan documentos como duplicados.

    `SAME_CONTENT` y `SEMANTIC_CONTENT_MATCH` (2.2.0) salen de `ContentDuplicateFinder`, sobre el texto ya convertido:
    el mismo texto normalizado en ficheros distintos (p. ej. un `.docx` y su `.pdf`) y un contenido parecido según los
    embeddings. Como `FUZZY_NAME_MATCH`, nunca se resuelven sin que una persona elija qué conservar.
    """

    EXACT_DUPLICATE = "exact_duplicate"
    VERSION_CONFLICT = "version_conflict"
    FUZZY_NAME_MATCH = "fuzzy_name_match"
    SAME_CONTENT = "same_content"
    SEMANTIC_CONTENT_MATCH = "semantic_content_match"


class OcrMode(str, Enum):
    """Modo de procesamiento OCR para Docling."""

    FULL_PAGE = "full_page"
    LAYOUT_REGIONS = "layout_regions"
    PDF_AWARE_LAYOUT_REGIONS = "pdf_aware_layout_regions"
    DEFAULT = "default"


class ScanEventType(str, Enum):
    """Tipo de evento de progreso emitido por `ScanCommand.run_streaming()` (Fase D-2b, §2.7.3)."""

    STARTED = "started"
    SCANNED = "scanned"
    FILE_STARTED = "file_started"
    FILE_CONVERTED = "file_converted"
    OCR_STARTED = "ocr_started"
    OCR_FILE_STARTED = "ocr_file_started"
    OCR_PROCESSED = "ocr_processed"
    COMPLETED = "completed"
    #: Parada a petición del llamador (L-2); es el último evento, en lugar de `COMPLETED`.
    CANCELLED = "cancelled"


class DedupEventType(str, Enum):
    """Tipo de evento de progreso emitido por `ScanCommand.deduplicate_streaming()`.

    Mismo criterio que `ScanEventType`: `DUPLICATES_FOUND` (tras `find_duplicates()`)
    es el análogo de `SCANNED`, y `GROUP_STARTED`/`GROUP_RESOLVED` (antes/después de
    mover cada grupo) el análogo de `FILE_STARTED`/`FILE_CONVERTED`.
    """

    STARTED = "started"
    DUPLICATES_FOUND = "duplicates_found"
    GROUP_STARTED = "group_started"
    GROUP_RESOLVED = "group_resolved"
    COMPLETED = "completed"
    #: Parada a petición del llamador (L-2); es el último evento, en lugar de `COMPLETED`.
    CANCELLED = "cancelled"


class ContextBuildEventType(str, Enum):
    """Tipo de evento de progreso emitido al construir un contexto (semáforo
    de "Reconstruir/Construir contexto"). `AI_CLASSIFYING_STARTED`/`AI_DOCUMENT_CLASSIFIED`
    solo se emiten si la Sub-fase B está activa; `REORGANIZE_STARTED` lleva el
    `total` de documentos a copiar, pero `AI_CLASSIFYING_STARTED` no (el total de la
    Sub-fase B no se conoce hasta que termina la Sub-fase A, dentro de la misma
    llamada a `ContextBuilder.build()`) — el cliente toma el `total` del primer
    `AI_DOCUMENT_CLASSIFIED` que reciba."""

    STARTED = "started"
    AI_CLASSIFYING_STARTED = "ai_classifying_started"
    AI_DOCUMENT_CLASSIFIED = "ai_document_classified"
    REORGANIZE_STARTED = "reorganize_started"
    DOCUMENT_COPIED = "document_copied"
    #: Un documento no se pudo copiar a la carpeta reorganizada (L-8a); el resto sigue. `data`: `index`, `total`,
    #: `path`, `error`.
    DOCUMENT_FAILED = "document_failed"
    #: Generación del sitio de contexto (con Zensical desde 0.13.0; el valor conserva el nombre de antes).
    MKDOCS_STARTED = "mkdocs_started"
    COMPLETED = "completed"
    #: Parada a petición del llamador (L-2); es el último evento, en lugar de `COMPLETED`.
    CANCELLED = "cancelled"


class ContextDeleteEventType(str, Enum):
    """Tipo de evento de progreso emitido al eliminar un contexto (semáforo
    de "Eliminar contexto"). Solo 3 pasos macro, sin bucles reales que reportar —
    a diferencia de `ContextBuildEventType`, no hay eventos por documento."""

    STARTED = "started"
    OUTPUT_DELETED = "output_deleted"
    SITE_DELETED = "site_deleted"
    COMPLETED = "completed"


class UsageSourceName(str, Enum):
    """Fuente que produjo un `UsageSnapshot` (monitorización de uso/coste de IA, fase 2)."""

    LITELLM = "litellm"


class DomainStatus(str, Enum):
    """Estado de un `Domain` dentro del contexto de un proyecto (organización documental)."""

    DRAFT = "borrador"
    CONFIRMED = "confirmado"
