"""Excel de la caché, de los errores de escaneo, del historial y de los documentos del contexto (L-7, G8; 2.0.0).

`openpyxl` (extra `export`) se importa al escribir, no al importar el módulo, y en modo `write_only`: las filas se
vuelcan según se generan. Ese modo guarda el XML de cada hoja en un temporal del sistema (`openpyxl.*.xml`) hasta
`save()`; si la escritura se cancela o falla, aquí se borran en el momento en vez de esperar a que acabe el proceso.

Los valores de texto que vienen de rutas o mensajes de error se protegen contra la inyección de fórmulas (OWASP
CSV/Excel Formula Injection) con `_excel_safe`.
"""

import contextlib
import os
import re

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, BinaryIO

from doc_organize.context.evaluation import document_keys
from doc_organize.core.constants import MAX_AUTO_ERROR_RETRIES, UNCLASSIFIED_SLUG
from doc_organize.core.exceptions import MissingDependencyError
from doc_organize.core.models import (
    AxisValue,
    CacheEntry,
    Context,
    ContextBuildRecord,
    ContextChange,
    ConversionStatus,
    DocumentClassification,
    DocumentVersionGroup,
    Domain,
    DomainDocument,
    ScanErrorEntry,
    ScanErrorReport,
    TaxonomyAxis,
    UnclassifiedDocument,
)
from doc_organize.core.progress import CancelToken, ExportProgress, ProgressCallback, checkpoint
from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

# Columnas de fichero compartidas por las hojas (caché y errores describen ficheros del proyecto): definidas una vez
# para que las cabeceras no puedan divergir entre sí.
_COL_ARCHIVO = "Archivo"
_COL_CARPETA = "Carpeta"
_COL_RUTA_COMPLETA = "Ruta completa"
_COL_MENSAJE_ERROR = "Mensaje de error"
_COL_REINTENTOS = "Reintentos"
_COL_LIMITE_ALCANZADO = "Límite alcanzado"

#: Hoja y cabeceras del Excel de caché.
CACHE_SHEET = "Cache"
CACHE_COLUMNS = (
    _COL_ARCHIVO,
    _COL_CARPETA,
    _COL_RUTA_COMPLETA,
    "Hash SHA-256",
    "Estado",
    "Conversión",
    "Última actualización (UTC)",
    # 2.15.0: metadatos del fichero que guarda el escaneo (1.5.0), al final para no mover las columnas anteriores. Vacíos
    # en entradas anteriores a 1.5.0, donde el sistema de ficheros no los da (fecha de creación en Linux, permisos en
    # Windows) y, el propietario, si no se escaneó con `capture_owner`.
    "Tamaño (bytes)",
    "Tipo MIME",
    "Fecha de creación (UTC)",
    "Permisos",
    "Propietario",
)
#: Hojas y cabeceras del Excel de errores de escaneo.
SCAN_ERRORS_CURRENT_SHEET = "Estado actual"
SCAN_ERRORS_HISTORY_SHEET = "Histórico"
SCAN_ERRORS_CURRENT_COLUMNS = (
    _COL_ARCHIVO,
    _COL_CARPETA,
    _COL_RUTA_COMPLETA,
    _COL_MENSAJE_ERROR,
    _COL_REINTENTOS,
    _COL_LIMITE_ALCANZADO,
)
SCAN_ERRORS_HISTORY_COLUMNS = (
    "Ejecución (scan_run_id)",
    "Fecha (UTC)",
    _COL_ARCHIVO,
    _COL_CARPETA,
    _COL_RUTA_COMPLETA,
    _COL_MENSAJE_ERROR,
    _COL_REINTENTOS,
    _COL_LIMITE_ALCANZADO,
)

#: Hojas y cabeceras del Excel del historial del contexto (1.5.0).
CONTEXT_BUILDS_SHEET = "Construcciones"
CONTEXT_CHANGES_SHEET = "Cambios"
_COL_FECHA_UTC = "Fecha (UTC)"
CONTEXT_BUILDS_COLUMNS = (
    _COL_FECHA_UTC,
    "Construcción anterior (UTC)",
    "Proyecto",
    "Versión de doc_organize",
    "Manifiesto",
    "Modelo de clasificación",
    "Modelo de descripciones",
    "Clasificados",
    "Sin clasificar",
    "Cambios",
)
CONTEXT_CHANGES_COLUMNS = (
    _COL_FECHA_UTC,
    _COL_ARCHIVO,
    _COL_CARPETA,
    _COL_RUTA_COMPLETA,
    "Cambio",
    "Dominio anterior",
    "Dominio",
    "Tipo de material anterior",
    "Tipo de material",
    "Clasificado por",
)
_CHANGE_LABELS = {
    "added": "Entra",
    "removed": "Sale",
    "reclassified": "Cambia",
    "superseded": "Sale (versión antigua)",
    "excluded": "Sale (excluido)",
}
_UNCLASSIFIED_LABEL = "(sin clasificar)"

_FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@", "\t", "\r")
# Caracteres de control que el formato XLSX no admite (openpyxl lanza `IllegalCharacterError`); mismo patrón que
# `openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE`, copiado para no importar openpyxl al importar el módulo.
_ILLEGAL_CHARACTERS_RE = re.compile(r"[\000-\010]|[\013-\014]|[\016-\037]")

Row = Sequence[object]


def write_cache_xlsx(
    destination: str | Path | BinaryIO,
    entries: Iterable[CacheEntry],
    *,
    on_progress: ProgressCallback | None = None,
    cancel_token: CancelToken | None = None,
) -> int:
    """Escribe un Excel con todas las entradas de caché (hoja `Cache`), ordenadas por `file_path`.

    Lleva el hash SHA-256 completo y, desde 2.15.0, el tamaño, el tipo MIME, la fecha de creación, los permisos y el
    propietario de cada fichero (vacíos si la entrada no los tiene). El propietario es un dato personal: quien
    exporta para terceros debe quitarlo de `entries` si no deben verlo. Síncrona: un consumidor async la llama con `asyncio.to_thread`.

    Args:
        destination: Ruta del `.xlsx` (se crea o sobrescribe) o fichero binario abierto para escritura.
        entries: Entradas de una o varias cachés (ver `load_cache_entries`).
        on_progress: Recibe `ProgressEvent(operation="export")` por fila (`started`, `export`, `done`).
        cancel_token: Si se cancela, para entre dos filas.

    Returns:
        Filas de datos escritas (sin la cabecera).

    Raises:
        MissingDependencyError: Falta `openpyxl` (extra `export`).
        OperationCancelledError: Se canceló; si `destination` es una ruta, el fichero parcial se borra.

    Example:
        >>> import io
        >>> write_cache_xlsx(io.BytesIO(), [])
        0
    """
    rows = [_cache_row(entry) for entry in sorted(entries, key=lambda entry: entry.file_path)]
    return _write_workbook(destination, [(CACHE_SHEET, CACHE_COLUMNS, rows)], on_progress, cancel_token)


def write_scan_errors_xlsx(
    destination: str | Path | BinaryIO,
    entries: Iterable[CacheEntry],
    history: Iterable[ScanErrorReport],
    *,
    on_progress: ProgressCallback | None = None,
    cancel_token: CancelToken | None = None,
) -> int:
    """Escribe un Excel de errores de escaneo con dos hojas: `Estado actual` e `Histórico`.

    `Estado actual` son las entradas de caché con `conversion_status=ERROR` (ordenadas por `file_path`); `Histórico`,
    una fila por error de cada ejecución, en el orden de `history` (ver `load_scan_error_history`).

    Args:
        destination: Ruta del `.xlsx` (se crea o sobrescribe) o fichero binario abierto para escritura.
        entries: Entradas de una o varias cachés (ver `load_cache_entries`).
        history: Ejecuciones con errores, normalmente las más recientes primero.
        on_progress: Recibe `ProgressEvent(operation="export")` por fila (`started`, `export`, `done`).
        cancel_token: Si se cancela, para entre dos filas.

    Returns:
        Filas de datos escritas en las dos hojas (sin las cabeceras).

    Raises:
        MissingDependencyError: Falta `openpyxl` (extra `export`).
        OperationCancelledError: Se canceló; si `destination` es una ruta, el fichero parcial se borra.

    Example:
        >>> import io
        >>> write_scan_errors_xlsx(io.BytesIO(), [], [])
        0
    """
    errors = sorted((entry for entry in entries if entry.conversion_status == ConversionStatus.ERROR), key=lambda entry: entry.file_path)
    current_rows = [_scan_error_current_row(entry) for entry in errors]
    history_rows = [_scan_error_history_row(report, entry) for report in history for entry in report.entries]
    sheets = [
        (SCAN_ERRORS_CURRENT_SHEET, SCAN_ERRORS_CURRENT_COLUMNS, current_rows),
        (SCAN_ERRORS_HISTORY_SHEET, SCAN_ERRORS_HISTORY_COLUMNS, history_rows),
    ]
    return _write_workbook(destination, sheets, on_progress, cancel_token)


def write_context_history_xlsx(
    destination: str | Path | BinaryIO,
    history: Iterable[ContextBuildRecord],
    *,
    on_progress: ProgressCallback | None = None,
    cancel_token: CancelToken | None = None,
) -> int:
    """Escribe un Excel con el historial del contexto (1.5.0): hojas `Construcciones` y `Cambios`.

    `Construcciones` tiene una fila por construcción y `Cambios` una por documento que entró, salió o cambió de dominio
    o tipo de material, ambas en el orden de `history` (ver `load_context_history`: las más recientes primero).

    Args:
        destination: Ruta del `.xlsx` (se crea o sobrescribe) o fichero binario abierto para escritura.
        history: Construcciones del contexto.
        on_progress: Recibe `ProgressEvent(operation="export")` por fila (`started`, `export`, `done`).
        cancel_token: Si se cancela, para entre dos filas.

    Returns:
        Filas de datos escritas en las dos hojas (sin las cabeceras).

    Raises:
        MissingDependencyError: Falta `openpyxl` (extra `export`).
        OperationCancelledError: Se canceló; si `destination` es una ruta, el fichero parcial se borra.

    Example:
        >>> import io
        >>> write_context_history_xlsx(io.BytesIO(), [])
        0
    """
    records = list(history)
    build_rows = [_context_build_row(record) for record in records]
    change_rows = [_context_change_row(record, change) for record in records for change in record.changes]
    sheets = [
        (CONTEXT_BUILDS_SHEET, CONTEXT_BUILDS_COLUMNS, build_rows),
        (CONTEXT_CHANGES_SHEET, CONTEXT_CHANGES_COLUMNS, change_rows),
    ]
    return _write_workbook(destination, sheets, on_progress, cancel_token)


#: Hojas y cabeceras fijas del Excel de los documentos del contexto (2.0.0, D4): tras ellas, una columna por cada eje
#: que solo etiqueta, en el orden de `Context.taxonomy_axes`.
CONTEXT_DOCUMENTS_SHEET = "Documentos"
CONTEXT_AXES_SHEET = "Ejes"
CONTEXT_VALUES_SHEET = "Valores"
CONTEXT_DOCUMENTS_COLUMNS = (
    _COL_ARCHIVO,
    _COL_CARPETA,
    _COL_RUTA_COMPLETA,
    "Título",
    "Tipo de documento",
    "Dominio",
    "Nombre del dominio",
    "Tipo de material",
    "Nombre del tipo de material",
    "Confianza",
    "Clasificado por",
    "Estado",
    "Autor",
    "Idioma",
    "Palabras clave",
    "Grupo de versiones",
    "Versión",
    "Vigente",
)
CONTEXT_VALUES_COLUMNS = (_COL_RUTA_COMPLETA, "Eje", "Valor", "Nombre del valor", "Clasificado por", "Confianza", "Evidencia", "Evidencia verificada")
CONTEXT_AXES_COLUMNS = ("Eje", "Nombre del eje", "Organiza", "Valor", "Nombre del valor", "Documentos")
_ORGANIZES_LABELS = {"folder": "Carpeta (dominio)", "subfolder": "Subcarpeta (tipo de material)"}
_UNCLASSIFIED_REASON_LABELS = {
    "incomplete_artifacts": "Sin clasificar: conversión incompleta",
    "below_threshold": "Sin clasificar: no llega al umbral",
}


def write_context_documents_xlsx(
    destination: str | Path | BinaryIO,
    context: Context,
    *,
    roots: Sequence[str] | None = None,
    on_progress: ProgressCallback | None = None,
    cancel_token: CancelToken | None = None,
) -> int:
    """Escribe un Excel con los documentos del contexto y sus ejes (2.0.0, D4): hojas `Documentos`, `Ejes` y `Valores`.

    `Documentos` tiene una fila por documento clasificado (en el orden de los dominios) y después una por cada
    documento sin clasificar, con su motivo; tras las columnas fijas (`CONTEXT_DOCUMENTS_COLUMNS`), una por cada eje que
    solo etiqueta, con los nombres de sus valores separados por «; ». `Ejes` tiene una fila por eje y valor del catálogo
    con el número de documentos que lo tienen (también los que no tiene ninguno): sirve para ver si un eje etiqueta de
    más. `Valores` tiene una fila por documento, eje y valor, con quién lo asignó, su confianza y la cita que lo
    justifica (también de los ejes que organizan). Si el contexto agrupa versiones (`Context.version_groups`), cada
    documento lleva su grupo, su versión y si es la vigente. Síncrona: un consumidor async la llama con
    `asyncio.to_thread`.

    Args:
        destination: Ruta del `.xlsx` (se crea o sobrescribe) o fichero binario abierto para escritura.
        context: Contexto del proyecto (`ContextRegistry.load_context`).
        roots: Raíces de escaneo (como en `document_keys`). Con ellas, las rutas de los originales se escriben como su
            clave relativa (la misma de las decisiones y la cola de revisión) y no sale ninguna ruta absoluta. Sin
            ellas, la ruta completa del original, como hasta ahora.
        on_progress: Recibe `ProgressEvent(operation="export")` por fila (`started`, `export`, `done`).
        cancel_token: Si se cancela, para entre dos filas.

    Returns:
        Filas de datos escritas en las tres hojas (sin las cabeceras).

    Raises:
        MissingDependencyError: Falta `openpyxl` (extra `export`).
        OperationCancelledError: Se canceló; si `destination` es una ruta, el fichero parcial se borra.

    Example:
        >>> import io
        >>> from doc_organize.core.models import Context
        >>> write_context_documents_xlsx(io.BytesIO(), Context(project_name="P", created_at="a", updated_at="b"))
        0
    """
    tag_axes = [axis for axis in context.taxonomy_axes if axis.organizes is None]
    columns = (*CONTEXT_DOCUMENTS_COLUMNS, *(_excel_safe(axis.name) for axis in tag_axes))
    pairs = [(domain, document) for domain in context.domains for document in domain.documents]
    sources = [document.source_path for _, document in pairs] + [detail.source_path for detail in context.unclassified_details]
    sources += [member for group in context.version_groups for member in group.members]
    paths = document_keys(sources, roots) if roots is not None else {source: source for source in sources}
    file_columns = _key_columns if roots is not None else _file_columns
    versions = _versions_by_source(context.version_groups)
    rows: list[Row] = [
        _context_document_row(domain, document, tag_axes, file_columns(paths[document.source_path]), versions.get(document.source_path))
        for domain, document in pairs
    ]
    rows += [
        _unclassified_detail_row(detail, tag_axes, file_columns(paths[detail.source_path]), versions.get(detail.source_path))
        for detail in context.unclassified_details
    ]
    value_rows: list[Row] = [
        _value_row(paths[document.source_path], key, value)
        for _, document in pairs
        for key, values in document.classification.axes.items()
        for value in values
    ]
    value_rows += [
        _value_row(paths[detail.source_path], key, value)
        for detail in context.unclassified_details
        for key, values in detail.classification.axes.items()
        for value in values
    ]
    counts = Counter(
        (key, value.slug)
        for domain in context.domains
        for document in domain.documents
        for key, values in document.classification.axes.items()
        for value in values
    )
    axis_rows: list[Row] = [
        (
            _excel_safe(axis.key),
            _excel_safe(axis.name),
            _ORGANIZES_LABELS.get(axis.organizes or "", "No (solo etiqueta)"),
            _excel_safe(entry.slug),
            _excel_safe(entry.name),
            counts.get((axis.key, entry.slug), 0),
        )
        for axis in context.taxonomy_axes
        for entry in axis.entries
    ]
    sheets = [
        (CONTEXT_DOCUMENTS_SHEET, columns, rows),
        (CONTEXT_AXES_SHEET, CONTEXT_AXES_COLUMNS, axis_rows),
        (CONTEXT_VALUES_SHEET, CONTEXT_VALUES_COLUMNS, value_rows),
    ]
    return _write_workbook(destination, sheets, on_progress, cancel_token)


def _axis_cells(classification: DocumentClassification, tag_axes: Sequence[TaxonomyAxis]) -> list[str]:
    """Una celda por eje que etiqueta: los nombres de sus valores separados por «; »."""
    return [_excel_safe("; ".join(value.name for value in classification.axes.get(axis.key, []))) for axis in tag_axes]


_Version = tuple[str, str, bool]
"""Grupo (clave), versión y si es la vigente."""


def _versions_by_source(groups: Sequence[DocumentVersionGroup]) -> dict[str, _Version]:
    found: dict[str, _Version] = {}
    for group in groups:
        for member, version in zip(group.members, group.versions, strict=False):
            found[member] = (group.key, version, member == group.current)
    return found


def _version_cells(version: _Version | None) -> tuple[str, str, str]:
    if version is None:
        return "", "", ""
    key, number, current = version
    return _excel_safe(key), _excel_safe(number), "Sí" if current else "No"


def _value_row(path: str, axis: str, value: AxisValue) -> Row:
    verified = "" if value.evidence_verified is None else ("Sí" if value.evidence_verified else "No")
    return (
        _excel_safe(path),
        _excel_safe(axis),
        _excel_safe(value.slug),
        _excel_safe(value.name),
        _excel_safe(value.classified_by),
        round(value.confidence, 4),
        _excel_safe(value.evidence or ""),
        verified,
    )


def _context_document_row(
    domain: Domain, document: DomainDocument, tag_axes: Sequence[TaxonomyAxis], files: tuple[str, str, str], version: _Version | None
) -> Row:
    unclassified = domain.slug == UNCLASSIFIED_SLUG
    material = None if document.material_type == UNCLASSIFIED_SLUG else document.material_type
    return (
        *files,
        _excel_safe(document.title),
        _excel_safe(document.document_type),
        _UNCLASSIFIED_LABEL if unclassified else _excel_safe(domain.slug),
        "" if unclassified else _excel_safe(domain.name),
        _placement_label(material, True),
        _excel_safe(document.material_type_name or ""),
        round(document.confidence, 4),
        _excel_safe(document.classified_by),
        "Sin clasificar: ningún dominio llega al umbral" if unclassified else "Clasificado",
        _excel_safe(document.author or ""),
        _excel_safe(document.language or ""),
        _excel_safe("; ".join(document.keywords)),
        *_version_cells(version),
        *_axis_cells(document.classification, tag_axes),
    )


def _unclassified_detail_row(
    detail: UnclassifiedDocument, tag_axes: Sequence[TaxonomyAxis], files: tuple[str, str, str], version: _Version | None
) -> Row:
    return (
        *files,
        _excel_safe(detail.title or ""),
        _excel_safe(detail.document_type),
        _UNCLASSIFIED_LABEL,
        "",
        "",
        "",
        None,
        "",
        _UNCLASSIFIED_REASON_LABELS[detail.reason],
        _excel_safe(detail.author or ""),
        _excel_safe(detail.language or ""),
        _excel_safe("; ".join(detail.keywords)),
        *_version_cells(version),
        *_axis_cells(detail.classification, tag_axes),
    )


def _excel_safe(value: str) -> str:
    """Neutraliza la inyección de fórmulas: `value` viene de un nombre de fichero o un mensaje de error reales, no
    controlados por quien abre el Excel. Un fichero llamado p. ej. `=cmd|'/c calc'!A1` se interpretaría como fórmula al
    abrirlo en Excel/LibreOffice si se escribe tal cual: se antepone `'` cuando empieza por un carácter disparador.
    También quita los caracteres de control que XLSX no admite. Las columnas que vienen de enums de la aplicación
    (`Estado`, `Conversión`) no lo necesitan."""
    value = _ILLEGAL_CHARACTERS_RE.sub("", value)
    if value.startswith(_FORMULA_TRIGGER_CHARS):
        return f"'{value}"
    return value


def _key_columns(key: str) -> tuple[str, str, str]:
    """Archivo, carpeta y clave relativa (`document_keys`, siempre con `/`), protegidos."""
    path = PurePosixPath(key)
    folder = str(path.parent)
    return _excel_safe(path.name), _excel_safe("" if folder == "." else folder), _excel_safe(key)


def _file_columns(file_path: str) -> tuple[str, str, str]:
    """Archivo, carpeta y ruta completa, protegidos."""
    path = Path(file_path)
    return _excel_safe(path.name), _excel_safe(str(path.parent)), _excel_safe(file_path)


def _cache_row(entry: CacheEntry) -> Row:
    return (
        *_file_columns(entry.file_path),
        entry.sha256_hash,
        entry.status.value,
        entry.conversion_status.value if entry.conversion_status else "",
        datetime.fromtimestamp(entry.timestamp, tz=UTC).isoformat(),
        entry.size_bytes if entry.size_bytes is not None else "",
        _excel_safe(entry.mime_type or ""),
        datetime.fromtimestamp(entry.created_time, tz=UTC).isoformat() if entry.created_time is not None else "",
        _excel_safe(entry.file_permissions or ""),
        _excel_safe(entry.owner_name or ""),
    )


def _scan_error_current_row(entry: CacheEntry) -> Row:
    return (
        *_file_columns(entry.file_path),
        _excel_safe(entry.error_message or ""),
        entry.error_retry_count,
        "Sí" if entry.error_retry_count >= MAX_AUTO_ERROR_RETRIES else "No",
    )


def _scan_error_history_row(report: ScanErrorReport, entry: ScanErrorEntry) -> Row:
    return (
        _excel_safe(report.scan_run_id),
        _excel_safe(report.timestamp),
        *_file_columns(entry.file_path),
        _excel_safe(entry.error_message),
        entry.error_retry_count,
        "Sí" if entry.capped else "No",
    )


def _context_build_row(record: ContextBuildRecord) -> Row:
    return (
        _excel_safe(record.built_at),
        _excel_safe(record.previous_built_at or ""),
        _excel_safe(record.project_name),
        _excel_safe(record.built_with_version or ""),
        "Sí" if record.taxonomy_manifest_used else "No",
        _excel_safe(record.ai_classification_model or ""),
        _excel_safe(record.ai_enrichment_model or ""),
        record.classified,
        record.unclassified,
        len(record.changes),
    )


def _placement_label(value: str | None, present: bool) -> str:
    """Dominio o tipo de material; vacío si el documento no estaba en ese lado, «(sin clasificar)» si estaba sin él."""
    if not present:
        return ""
    return _excel_safe(value) if value is not None else _UNCLASSIFIED_LABEL


def _context_change_row(record: ContextBuildRecord, change: ContextChange) -> Row:
    before, after = change.change != "added", change.change in ("added", "reclassified")
    return (
        _excel_safe(record.built_at),
        *_file_columns(change.source_path),
        _CHANGE_LABELS[change.change],
        _placement_label(change.previous_domain, before),
        _placement_label(change.domain, after),
        _excel_safe(change.previous_material_type or ""),
        _excel_safe(change.material_type or ""),
        _excel_safe(change.classified_by or ""),
    )


def _openpyxl() -> ModuleType:
    try:
        import openpyxl
    except ImportError as exc:
        raise MissingDependencyError("openpyxl", "export") from exc
    return openpyxl


def _write_workbook(
    destination: str | Path | BinaryIO,
    sheets: Sequence[tuple[str, Sequence[str], Sequence[Row]]],
    on_progress: ProgressCallback | None,
    cancel_token: CancelToken | None,
) -> int:
    openpyxl = _openpyxl()
    total = sum(len(rows) for _, _, rows in sheets)
    progress = ExportProgress(on_progress, total, logger)
    path = Path(destination) if isinstance(destination, str | os.PathLike) else None
    workbook = openpyxl.Workbook(write_only=True)
    written = 0
    try:
        progress.emit("started", 0)
        for title, columns, rows in sheets:
            sheet = workbook.create_sheet(title)
            sheet.append(_header(sheet, columns))
            for row in rows:
                checkpoint(cancel_token)
                sheet.append(row)
                written += 1
                progress.emit("export", written)
        checkpoint(cancel_token)
        workbook.save(destination)
    except BaseException:
        _discard_temporary_sheets(workbook)
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    progress.emit("done", written)
    return written


def _header(sheet: Any, columns: Sequence[str]) -> list[Any]:
    """Cabecera en negrita (como la escribía pandas)."""
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    font = Font(bold=True)
    cells = []
    for column in columns:
        cell = WriteOnlyCell(sheet, value=column)
        cell.font = font
        cells.append(cell)
    return cells


def _discard_temporary_sheets(workbook: Any) -> None:
    """Borra los temporales `openpyxl.*.xml` de las hojas `write_only` que no llegaron a guardarse.

    Usa el escritor interno de cada hoja (`_writer`, API privada de openpyxl 3.1): si cambia, no se hace nada y openpyxl
    los borra al terminar el proceso, como antes.
    """
    for sheet in getattr(workbook, "worksheets", []):
        writer = getattr(sheet, "_writer", None)
        if writer is None:
            continue
        with contextlib.suppress(Exception):
            writer.close()
        with contextlib.suppress(Exception):
            writer.cleanup()


__all__ = [
    "CACHE_COLUMNS",
    "CACHE_SHEET",
    "CONTEXT_AXES_COLUMNS",
    "CONTEXT_AXES_SHEET",
    "CONTEXT_BUILDS_COLUMNS",
    "CONTEXT_BUILDS_SHEET",
    "CONTEXT_CHANGES_COLUMNS",
    "CONTEXT_CHANGES_SHEET",
    "CONTEXT_DOCUMENTS_COLUMNS",
    "CONTEXT_DOCUMENTS_SHEET",
    "SCAN_ERRORS_CURRENT_COLUMNS",
    "SCAN_ERRORS_CURRENT_SHEET",
    "SCAN_ERRORS_HISTORY_COLUMNS",
    "SCAN_ERRORS_HISTORY_SHEET",
    "write_cache_xlsx",
    "write_context_documents_xlsx",
    "write_context_history_xlsx",
    "write_scan_errors_xlsx",
]
