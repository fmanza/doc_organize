"""Proyectos, validaciones y configuración de Docling y de la caché."""

from pydantic import BaseModel, Field

from doc_organize.core.constants import DEFAULT_CACHE_DB_NAME
from doc_organize.core.models.enums import OcrMode


class ValidationResult(BaseModel):
    """Resultado de la validación de carpetas."""

    is_valid: bool = Field(..., description="Si las carpetas son válidas (sin redundancia)")
    warnings: list[str] = Field(default_factory=list, description="Lista de avisos")
    clean_paths: list[str] = Field(..., description="Rutas validadas, sin redundancia")


class Project(BaseModel):
    """Un proyecto de doc_organize: una carpeta de trabajo con nombre que agrega el estado de scan/convert/dedup/cache (REQ-008).

    Sin `tenant_id` desde 1.0.0 (L-12): un `projects.json` antiguo que lo traiga se sigue leyendo y el campo se
    ignora. Los tenants los gestiona doc_organize_web en su base de datos.
    """

    name: str = Field(..., description="Nombre único del proyecto en el registro (validado por ProjectValidator)")
    root_path: str = Field(..., description="Ruta absoluta a la carpeta de trabajo del proyecto")
    created_at: str = Field(..., description="Timestamp ISO 8601 de creación del proyecto")


class ProjectNameValidation(BaseModel):
    """Resultado de validar un nombre de proyecto candidato (REQ-008).

    Modelo dedicado, no una reutilización de ValidationResult: ese modelo trata
    semánticamente de una lista de rutas de carpetas (`clean_paths`), no de un
    único identificador de proyecto.
    """

    is_valid: bool = Field(..., description="Si el nombre es válido")
    warnings: list[str] = Field(default_factory=list, description="Motivos por los que se rechazó el nombre, si los hay")
    normalized_name: str | None = Field(default=None, description="Nombre normalizado a NFC y sin espacios, si es válido")


# ===== Modelos de configuración =====


class DoclingConfig(BaseModel):
    """Configuración para la conversión de documentos con Docling."""

    ocr_mode: OcrMode = Field(default=OcrMode.DEFAULT, description="Modo de OCR a usar")
    do_ocr: bool = Field(default=False, description="Activar OCR para los documentos")
    use_gpu: bool = Field(default=False, description="Usar GPU si está disponible (torch/cuda)")
    max_workers: int = Field(default=4, description="Número de workers async para la conversión")


class CacheConfig(BaseModel):
    """Configuración de la base de datos de cache."""

    cache_db_path: str = Field(default=DEFAULT_CACHE_DB_NAME, description="Ruta a la base de datos SQLite de cache")
    enable_wal: bool = Field(default=True, description="Activar modo WAL para concurrencia")
    auto_backup: bool = Field(default=True, description="Backup automático de cache.db antes de escrituras masivas")


class ScannedFolder(BaseModel):
    """Una carpeta guardada en la lista persistente de escaneo de un proyecto (menú Escaneo).

    `used=True` es permanente una vez marcado: registra que la carpeta se usó
    alguna vez en un escaneo real, tanto para informar a qué carpetas se ha
    escaneado como para impedir su eliminación accidental de la lista.
    """

    path: str = Field(..., description="Ruta absoluta de la carpeta")
    added_at: str = Field(..., description="Timestamp ISO 8601 de cuándo se añadió a la lista")
    used: bool = Field(default=False, description="Si esta carpeta ya se ha usado en algún escaneo")
