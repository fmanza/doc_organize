"""Grupos de duplicados e informe de deduplicación."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from doc_organize.core.models.documents import DocumentMetadata
from doc_organize.core.models.enums import DuplicateReason


class DuplicateGroup(BaseModel):
    """Grupo de documentos identificados como duplicados o conflictos de versión."""

    group_id: str = Field(..., description="ID único de este grupo (UUID)")
    canonical_doc: DocumentMetadata = Field(..., description="Documento a conservar (canónico)")
    duplicates: list[DocumentMetadata] = Field(..., description="Documentos a descartar")
    reason: DuplicateReason = Field(..., description="Motivo por el que se agrupan")
    user_choice: DocumentMetadata | None = Field(default=None, description="Selección del usuario si sobrescribe la elección por defecto")
    similarity: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Similitud semántica del grupo (2.2.0): la menor entre sus miembros; None si no es por contenido parecido",
    )
    lexical_similarity: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Similitud de texto (Jaccard de trozos de 5 palabras, 2.2.0): la menor entre sus miembros. Alta = casi el mismo"
            " texto; baja con similitud semántica alta = reescrito o la misma plantilla con otros datos"
        ),
    )
    contained: bool = Field(
        default=False,
        description="Algún miembro está contenido en otro (2.2.0): el parecido es alto en un sentido y no en el otro",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "group_id": "550e8400-e29b-41d4-a716-446655440000",
                "canonical_doc": {
                    "full_path": "/repo/file.pdf",
                    "display_name": "file.pdf",
                    "extension": "pdf",
                    "size_bytes": 1048576,
                    "modified_time": 1693152000.0,
                    "sha256_hash": "abc123...",
                },
                "duplicates": [
                    {
                        "full_path": "/repo/file_copy.pdf",
                        "display_name": "file_copy.pdf",
                        "extension": "pdf",
                        "size_bytes": 1048576,
                        "modified_time": 1693152001.0,
                        "sha256_hash": "abc123...",
                    }
                ],
                "reason": "exact_duplicate",
                "user_choice": None,
            }
        }
    )


#: Qué hacer con los descartados de cada grupo (L-6): moverlos, copiarlos (el origen no se toca) o solo informar.
DedupMode = Literal["move", "copy", "report_only"]


class DeduplicationReport(BaseModel):
    """Resultado del proceso de deduplicación."""

    timestamp: str = Field(..., description="Timestamp ISO 8601 de cuándo se ejecutó la deduplicación")
    mode: DedupMode = Field(default="move", description="Modo aplicado: move, copy o report_only (L-6)")
    total_exact_duplicates: int = Field(..., description="Número de ficheros duplicados exactos movidos (o copiados/señalados según `mode`)")
    total_version_conflicts: int = Field(..., description="Número de conflictos de versión resueltos")
    duplicates_folder_path: str = Field(..., description="Ruta a la carpeta donde se movieron los duplicados")
    audit_json_path: str = Field(..., description="Ruta al fichero DEDUP_REPORT.json")
    groups: list[DuplicateGroup] = Field(default_factory=list, description="Grupos detallados")
    started_at: str | None = Field(
        default=None, description="Timestamp ISO 8601 de inicio de esta ejecución (None en históricos previos a este campo)"
    )
    duration_seconds: float | None = Field(
        default=None, description="Tiempo total transcurrido entre inicio y fin (None en históricos previos a este campo)"
    )
    failed_paths: list[str] = Field(
        default_factory=list,
        description=(
            "Rutas que no se pudieron mover (permiso denegado, fichero ausente/bloqueado, "
            "colisión doble tras sufijo de hash) — no abortan el resto del lote (AUDIT_CODE, "
            "sesión 2026-09-04). Lista vacía en históricos previos a este campo."
        ),
    )
