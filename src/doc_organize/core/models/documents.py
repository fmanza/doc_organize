"""Documentos, resultados de conversión, caché y árbol de carpetas."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from doc_organize.core.models.enums import ConversionStatus, DocumentStatus

# ===== Modelos Pydantic (API / serialización JSON) =====


class DocumentMetadata(BaseModel):
    """Metadatos de un fichero de documento descubierto."""

    full_path: str = Field(..., description="Ruta absoluta al fichero del documento")
    display_name: str = Field(..., description="Nombre para mostrar en la UI (gestiona unicidad)")
    extension: str = Field(..., description="Extensión del fichero (p. ej. 'pdf', 'docx')")
    size_bytes: int = Field(..., description="Tamaño del fichero en bytes")
    modified_time: float = Field(..., description="Timestamp Unix de la última modificación")
    sha256_hash: str = Field(..., description="Hash SHA-256 (cadena hexadecimal de 64 caracteres)")
    created_time: float | None = Field(
        default=None,
        description="Timestamp Unix de creación (`st_birthtime`, 1.5.0); None en Linux, que no la da",
    )
    mime_type: str | None = Field(default=None, description="Tipo MIME según la extensión (1.5.0); None si la extensión no es conocida")
    file_permissions: str | None = Field(default=None, description="Permisos POSIX en octal, p. ej. '644' (1.5.0); None en Windows")
    owner_name: str | None = Field(
        default=None,
        description="Cuenta propietaria (1.5.0); solo con `ScanOptions.capture_owner=True`, None si no se resuelve",
    )

    @classmethod
    def from_cache_entry(cls, entry: CacheEntry) -> DocumentMetadata:
        """Metadatos de un documento a partir de su entrada de caché, sin leer ni rehashear el fichero (G25, 1.1.0).

        Pensado para buscar duplicados con `DeduplicationManager.find_duplicates` desde la caché. `display_name` es
        el nombre del fichero y `extension` su sufijo en minúsculas, como los calcula `DocumentScanner`.

        Args:
            entry: Entrada guardada por un escaneo de 1.1.0 o posterior (con `size_bytes`).

        Returns:
            DocumentMetadata con el hash, el tamaño, la fecha de modificación y los metadatos de fichero de 1.5.0
            (`None` si la entrada es anterior) de la caché.

        Raises:
            ValueError: La entrada no tiene `size_bytes` (la escribió una versión anterior a 1.1.0); se rellena en el
                siguiente escaneo del documento.

        Example:
            >>> entry = CacheEntry(file_path="/repo/Informe.PDF", sha256_hash="ab" * 32, timestamp=1693152000.0,
            ...                    status=DocumentStatus.UNCHANGED, size_bytes=2048)
            >>> doc = DocumentMetadata.from_cache_entry(entry)
            >>> doc.display_name, doc.extension, doc.size_bytes
            ('Informe.PDF', 'pdf', 2048)
        """
        if entry.size_bytes is None:
            raise ValueError(f"La entrada de caché de '{entry.file_path}' no tiene tamaño (anterior a 1.1.0): vuelve a escanear")
        path = Path(entry.file_path)
        return cls(
            full_path=entry.file_path,
            display_name=path.name,
            extension=path.suffix.lower().lstrip("."),
            size_bytes=entry.size_bytes,
            modified_time=entry.timestamp,
            sha256_hash=entry.sha256_hash,
            created_time=entry.created_time,
            mime_type=entry.mime_type,
            file_permissions=entry.file_permissions,
            owner_name=entry.owner_name,
        )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "full_path": "/repo/docs/report.pdf",
                "display_name": "report.pdf",
                "extension": "pdf",
                "size_bytes": 1048576,
                "modified_time": 1693152000.0,
                "sha256_hash": "abc123def456...",
                "created_time": 1693151000.0,
                "mime_type": "application/pdf",
                "file_permissions": "644",
                "owner_name": None,
            }
        }
    )


class ConversionResult(BaseModel):
    """Resultado de convertir un único documento."""

    source_path: str = Field(..., description="Ruta al documento de origen")
    markdown_path: str | None = Field(default=None, description="Ruta al fichero .md de salida")
    json_path: str | None = Field(default=None, description="Ruta al fichero .json de metadatos de salida")
    success: bool = Field(..., description="Si la conversión tuvo éxito")
    error: str | None = Field(default=None, description="Mensaje de error si falló")
    source_sha256: str | None = Field(
        default=None,
        description=(
            "SHA-256 del original según la caché (`CacheEntry.sha256_hash`, 2.0.0): el consumidor lo pasa al construir el "
            "contexto para poder comprobar después si está al día (`check_context_freshness`); None si no se conoce"
        ),
    )
    ocr_required: bool = Field(default=False, description="Si se necesitó OCR (y quedó diferido)")
    duration_seconds: float = Field(default=0.0, description="Tiempo empleado en convertir (segundos)")
    images_dir: str | None = Field(
        default=None,
        description="Carpeta con las imágenes extraídas del documento (subcarpeta de 'img' por documento), si `extract_images=True` y el documento generó alguna",
    )
    picture_description_applied: bool = Field(
        default=False,
        description="Si `use_picture_description=True` tuvo efecto real en esta conversión (solo aplica al pipeline PDF/imagen; se ignora en silencio para el resto de formatos)",
    )

    partial: bool = Field(
        default=False,
        description="Si hay salida, pero incompleta (3.6.0): faltan páginas o Docling avisó de errores al convertir. Va siempre con `success=True`",
    )
    partial_reason: str | None = Field(default=None, description="Qué falta y por qué, si `partial` (3.6.0)")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "source_path": "/repo/docs/report.pdf",
                "markdown_path": "/Conversión/docs/report.md",
                "json_path": "/Conversión/docs/report.json",
                "success": True,
                "error": None,
                "ocr_required": False,
                "duration_seconds": 2.5,
                "images_dir": None,
                "picture_description_applied": False,
                "partial": False,
                "partial_reason": None,
            }
        }
    )


class CacheEntry(BaseModel):
    """Entrada individual en la base de datos de cache."""

    file_path: str = Field(..., description="Ruta absoluta al fichero (PK en cache.db)")
    sha256_hash: str = Field(..., description="SHA-256 del fichero")
    timestamp: float = Field(..., description="Fecha de modificación del fichero (timestamp Unix) cuando se escaneó")
    status: DocumentStatus = Field(..., description="Estado del documento (new/unchanged/modified/deleted)")
    conversion_status: ConversionStatus | None = Field(default=None, description="Estado de progreso de la conversión")
    error_message: str | None = Field(default=None, description="Mensaje de error de la última conversión fallida")
    error_retry_count: int = Field(default=0, description="Fallos consecutivos sin cambios en el fichero (0 si el último intento tuvo éxito)")
    size_bytes: int | None = Field(
        default=None, description="Tamaño del fichero en bytes cuando se escaneó (None en entradas anteriores a 1.1.0, G25)"
    )
    created_time: float | None = Field(default=None, description="`DocumentMetadata.created_time` (1.5.0; None en entradas anteriores)")
    mime_type: str | None = Field(default=None, description="`DocumentMetadata.mime_type` (1.5.0; None en entradas anteriores)")
    file_permissions: str | None = Field(default=None, description="`DocumentMetadata.file_permissions` (1.5.0; None en entradas anteriores)")
    owner_name: str | None = Field(default=None, description="`DocumentMetadata.owner_name` (1.5.0; None en entradas anteriores)")
    partial: bool | None = Field(
        default=None, description="`ConversionResult.partial` de la última conversión con salida (3.6.0; None en error y en entradas anteriores)"
    )


class CacheExportSnapshot(BaseModel):
    """Instantánea de solo lectura del cache para descarga/exportación."""

    export_timestamp: str = Field(..., description="Timestamp ISO 8601 de cuándo se exportó")
    total_entries: int = Field(..., description="Total de ficheros en cache")
    new_files: list[str] = Field(default_factory=list, description="Rutas de ficheros nuevos")
    modified_files: list[str] = Field(default_factory=list, description="Rutas de ficheros modificados")
    unchanged_files: list[str] = Field(default_factory=list, description="Rutas de ficheros sin cambios")
    entries: list[CacheEntry] = Field(default_factory=list, description="Todas las entradas del cache")


class DirectoryTreeNode(BaseModel):
    """Nodo individual del árbol de directorios (fichero o carpeta)."""

    name: str = Field(..., description="Nombre del fichero o carpeta")
    type: str = Field(..., description="'file' o 'dir'")
    path: str = Field(..., description="Ruta relativa o absoluta")
    size_bytes: int | None = Field(default=None, description="Tamaño del fichero (si type='file')")
    children: list[DirectoryTreeNode] = Field(default_factory=list, description="Nodos hijos (si type='dir')")


DirectoryTreeNode.model_rebuild()  # Necesario para un modelo autorreferencial


class DirectoryTree(BaseModel):
    """Estructura jerárquica de directorios obtenida del escaneo."""

    root_name: str = Field(..., description="Nombre del directorio raíz")
    root_path: str = Field(..., description="Ruta absoluta de la raíz")
    root_node: DirectoryTreeNode = Field(..., description="Estructura de árbol con raíz aquí")
    total_files: int = Field(..., description="Número de ficheros encontrados")
    file_extension_counts: dict[str, int] = Field(default_factory=dict, description="Conteo por extensión")


class ScanResult(BaseModel):
    """Resultado de escanear carpetas en busca de documentos."""

    documents: list[DocumentMetadata] = Field(..., description="Todos los documentos encontrados")
    summary: dict[str, int] = Field(..., description="Conteo de ficheros por extensión")
    tree: DirectoryTree = Field(..., description="Estructura de directorios")
    scan_duration_seconds: float = Field(..., description="Tiempo empleado en completar el escaneo")
    unreadable_dirs: list[str] = Field(
        default_factory=list,
        description="Carpetas que no se pudieron listar (permiso denegado, montaje caído); su contenido falta de `documents`",
    )
    unreadable_files: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Ficheros descubiertos que no se pudieron leer tras agotar los reintentos (ruta → error, G11, 1.1.0); faltan "
            "de `documents` pero no han desaparecido. Un fichero borrado durante el escaneo no aparece aquí"
        ),
    )
