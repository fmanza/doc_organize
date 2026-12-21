"""Errores de conversión de un escaneo: qué reintentar y qué anotar en el histórico de errores (`ScanErrorReport`).

Separado de `scan_command.py`; `ScanCommand` expone estas funciones con sus nombres privados de siempre.
"""

from doc_organize.core.constants import MAX_AUTO_ERROR_RETRIES
from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentMetadata, ScanErrorEntry


def collect_stale_error_paths(
    cached_entries: dict[str, CacheEntry],
    docs_by_path: dict[str, DocumentMetadata],
    to_process_paths: set[str],
) -> tuple[set[str], set[str]]:
    """Devuelve `(reintentables, límite_agotado)`: rutas de documentos sin
    cambios cuya conversión anterior quedó en `ERROR`, separadas según si ya
    acumulan `MAX_AUTO_ERROR_RETRIES` fallos consecutivos.

    Sin esto, `get_changes()` clasifica estos ficheros como `unchanged` (su
    hash no varió) y quedarían excluidos de `docs_to_process` para siempre,
    obligando a "forzar rescan completo" (que reprocesa todo el proyecto)
    para poder reintentar un único fichero fallido. El límite evita que un
    fichero irrecuperable (p.ej. cifrado) se reprocese en cada escaneo para
    siempre; las rutas con límite agotado se devuelven igualmente (no se
    descartan sin más) para que el llamante las refleje en
    `ScanSummary.error_retries_capped` — el límite no debe volver a excluir
    ficheros del resumen en silencio, que es justo el bug que este método
    resuelve para el caso general.
    """
    retryable: set[str] = set()
    capped: set[str] = set()
    for entry in cached_entries.values():
        if entry.conversion_status != ConversionStatus.ERROR:
            continue
        if entry.file_path in to_process_paths or entry.file_path not in docs_by_path:
            continue
        if entry.error_retry_count >= MAX_AUTO_ERROR_RETRIES:
            capped.add(entry.file_path)
        else:
            retryable.add(entry.file_path)
    return retryable, capped


def collect_error_entries(
    entries: list[CacheEntry],
    capped_paths: set[str],
    cached_entries: dict[str, CacheEntry],
) -> list[ScanErrorEntry]:
    """Construye los `ScanErrorEntry` de esta ejecución: ficheros reprocesados que
    siguen en `ERROR` (`entries`) más los que agotaron `MAX_AUTO_ERROR_RETRIES` y
    no se reintentaron en esta pasada (`capped_paths`) — su `error_message`/
    `error_retry_count` se leen de la caché anterior (`cached_entries`), ya que
    `_collect_stale_error_paths` los excluye deliberadamente de `entries`.

    Ordena el resultado por `file_path` (AUDIT_CODE): `entries` recorre
    `docs_to_process`, cuyo orden depende de la iteración de un `set`
    (`already_converting`, en `run_streaming`) — sin este orden explícito, el
    orden de los ficheros dentro de un mismo `ScanErrorReport` persistido sería
    no determinista entre ejecuciones idénticas.
    """
    error_entries = [
        ScanErrorEntry(
            file_path=entry.file_path,
            error_message=entry.error_message or "",
            error_retry_count=entry.error_retry_count,
            capped=False,
        )
        for entry in entries
        if entry.conversion_status == ConversionStatus.ERROR
    ]
    for path in capped_paths:
        cached = cached_entries.get(path)
        if cached is not None:
            error_entries.append(
                ScanErrorEntry(
                    file_path=path,
                    error_message=cached.error_message or "",
                    error_retry_count=cached.error_retry_count,
                    capped=True,
                )
            )
    return sorted(error_entries, key=lambda entry: entry.file_path)
