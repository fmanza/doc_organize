"""Ayudantes sin estado de `ScanCommand`: presupuesto de documentos, guardado periódico de la caché y progreso.

Separados de `scan_command.py` para que ese módulo quede en la orquestación. Son privados: `scan_command` los
reexporta para quien ya los importaba desde allí.
"""

import logging
import time

from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar

from doc_organize.cache import CacheManager
from doc_organize.core.models import CacheEntry, ScanOptions
from doc_organize.core.progress import ProgressCallback, ProgressEvent
from doc_organize.utils.logging import get_logger

# Mismo nombre de logger que antes de separarlo, para que la configuración de logs de los consumidores no cambie.
logger = get_logger("doc_organize.scan.scan_command")


def _conversion_kwargs(options: ScanOptions) -> dict[str, Any]:
    """Argumentos de `convert_document`/`process_with_ocr` añadidos desde 0.12.0, solo si no son los de por defecto.

    Con los valores por defecto la llamada es la de antes (compatibilidad con quien sustituye esos métodos).
    `images_scale` solo se pasa con `extract_images`, que es cuando tiene efecto (G60).
    """
    kwargs: dict[str, Any] = {}
    if options.root_name_in_output:
        kwargs["include_root_name"] = True
    if options.json_source_path != "relative":
        kwargs["json_source_path"] = options.json_source_path
    if options.document_timeout_s is not None:
        kwargs["timeout_s"] = options.document_timeout_s
    if options.page_markers:
        kwargs["page_markers"] = True
    if options.extract_images and options.images_scale != 1.0:
        kwargs["images_scale"] = options.images_scale
    if options.extension_in_output:
        kwargs["include_extension"] = True
    for name in ("max_pages", "max_file_size_mb"):
        if (value := getattr(options, name)) is not None:
            kwargs[name] = value
    return kwargs


def _ocr_kwargs(options: ScanOptions) -> dict[str, Any]:
    """Argumentos de `process_with_ocr` que solo cuentan en la pasada con OCR (3.6.0), si se indicaron."""
    kwargs: dict[str, Any] = {}
    for name in ("ocr_engine", "ocr_backend", "ocr_batch_size"):
        if (value := getattr(options, name)) is not None:
            kwargs[name] = value
    return kwargs


def _is_under_any(path: str, folders: Sequence[str]) -> bool:
    """Si `path` está dentro de alguna de `folders` (rutas ya resueltas por el mismo escaneo)."""
    candidate = Path(path)
    return any(candidate.is_relative_to(folder) for folder in folders)


class _DocumentBudget:
    """Conversiones de Docling que le quedan a un escaneo con `ScanOptions.max_documents` (G38, 1.1.0)."""

    def __init__(self, limit: int | None) -> None:
        self._left = limit

    @property
    def left(self) -> int | None:
        """Conversiones que quedan; `None` sin límite."""
        return self._left

    @property
    def exhausted(self) -> bool:
        return self._left is not None and self._left <= 0

    def consume(self, count: int = 1) -> None:
        if self._left is not None:
            self._left -= count


class _CacheCheckpoint:
    """Guarda en la caché lo convertido cada `every` documentos o `seconds` segundos (L-10a, G16).

    Así un fallo o un `kill` a mitad de un escaneo largo solo pierde lo convertido desde el último guardado. El
    guardado es un upsert: repetir entradas ya guardadas (p. ej. al terminar) no cambia el resultado. Un guardado
    intermedio que falla (p. ej. `database is locked`) se registra y se reintenta en el siguiente: no para el escaneo,
    que sigue guardándolo todo al terminar.
    """

    def __init__(self, cache: CacheManager, every: int, seconds: float) -> None:
        self._cache = cache
        self._every = every
        self._seconds = seconds
        self._saved = 0
        self._last_save = time.monotonic()

    async def maybe_save(self, entries: list[CacheEntry]) -> None:
        pending = len(entries) - self._saved
        if pending <= 0:
            return
        due_by_count = self._every > 0 and pending >= self._every
        due_by_time = self._seconds > 0 and time.monotonic() - self._last_save >= self._seconds
        if not (due_by_count or due_by_time):
            return
        try:
            await self._cache.save_entries(entries[self._saved :])
        except Exception as exc:  # noqa: BLE001 - guardado intermedio: el final sí propaga
            logger.warning("No se pudo guardar la caché a mitad del escaneo (se reintentará): %s: %s", type(exc).__name__, exc)
        else:
            self._saved = len(entries)
        self._last_save = time.monotonic()


class _ProgressTracker:
    """Traduce los eventos de una operación a `ProgressEvent` con unidades para `on_progress` (L-2).

    Lee las claves comunes de `data` (`to_process`, `index`, `total`, `path`, `groups_found`); un fallo del callback se
    registra y no interrumpe la operación.
    """

    _PHASES: ClassVar[dict[str, str]] = {
        "started": "started",
        "scanned": "conversion",
        "file_started": "conversion",
        "file_converted": "conversion",
        "ocr_started": "ocr",
        "ocr_file_started": "ocr",
        "ocr_processed": "ocr",
        "duplicates_found": "deduplication",
        "group_started": "deduplication",
        "group_resolved": "deduplication",
        "completed": "done",
    }

    def __init__(self, operation: str, callback: ProgressCallback | None, logger: logging.Logger) -> None:
        self._operation = operation
        self._callback = callback
        self._logger = logger
        self._phase = "started"
        self._processed = 0
        self._total: int | None = None

    def feed(self, event: str, data: dict[str, Any]) -> None:
        if self._callback is None or event == "cancelled":
            return
        phase = self._PHASES.get(event, self._phase)
        if phase != self._phase:
            # `done` cierra con las unidades de la última fase (2.4.1): el COMPLETED del escaneo trae el resumen, no
            # un total, y antes llegaba como `0/None`.
            carried = self._total if phase == "done" else None
            self._phase, self._processed, self._total = phase, 0, carried
        total = data.get("to_process", data.get("groups_found", data.get("total")))
        if isinstance(total, int):
            self._total = total
        current = data.get("path") if event in ("file_started", "ocr_file_started") else None
        if event in ("file_converted", "ocr_processed", "group_resolved"):
            self._processed += 1
        if event == "completed":
            if self._total is None:
                self._total = self._processed
            self._processed = self._total
        try:
            self._callback(
                ProgressEvent(
                    operation=self._operation,
                    phase=self._phase,
                    processed=self._processed,
                    total=self._total,
                    current=current if isinstance(current, str) else None,
                )
            )
        except Exception as exc:  # noqa: BLE001 - un callback del consumidor nunca debe parar la operación
            self._logger.warning("El callback de progreso falló: %s: %s", type(exc).__name__, exc)
