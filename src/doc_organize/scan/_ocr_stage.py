"""Segunda pasada de OCR de un escaneo: candidatos pendientes y lote de `OCRScheduler` con progreso en vivo.

Separado de `scan_command.py`; `ScanCommand` expone estas funciones con sus nombres privados de siempre.
"""

import asyncio
import contextlib

from collections.abc import AsyncGenerator, Sequence
from pathlib import Path
from typing import Any

from doc_organize.converter import OCRScheduler
from doc_organize.core.exceptions import DocOrganizeError
from doc_organize.core.models import CacheEntry, ConversionResult, ConversionStatus, DocumentMetadata, ScanEvent, ScanEventType, ScanOptions
from doc_organize.core.progress import CancelToken
from doc_organize.scan._support import _conversion_kwargs, _ocr_kwargs


def collect_stale_ocr_candidates(
    cached_entries: dict[str, CacheEntry],
    docs_by_path: dict[str, DocumentMetadata],
    to_process_paths: set[str],
    ocr_candidates: list[DocumentMetadata],
) -> None:
    """Añade (in-place) documentos sin cambios que quedaron `OCR_PENDING` en una
    ejecución anterior, para que `--use-ocr` los recoja aunque no se hayan vuelto
    a escanear como nuevos/modificados en esta pasada."""
    already_candidate_paths = {doc.full_path for doc in ocr_candidates}
    for entry in cached_entries.values():
        if (
            entry.conversion_status == ConversionStatus.OCR_PENDING
            and entry.file_path not in to_process_paths
            and entry.file_path not in already_candidate_paths
            and entry.file_path in docs_by_path
        ):
            ocr_candidates.append(docs_by_path[entry.file_path])


async def stream_ocr_batch(
    ocr_candidates: list[DocumentMetadata],
    output_dir: Path,
    use_gpu: bool,
    extract_images: bool,
    use_picture_description: bool,
    scan_roots: Sequence[str],
    *,
    options: ScanOptions | None = None,
    cancel_token: CancelToken | None = None,
    max_documents: int | None = None,
) -> AsyncGenerator[ScanEvent | list[ConversionResult]]:
    """Ejecuta `OCRScheduler.process_with_ocr()` en paralelo, yieldeando un
    `OCR_FILE_STARTED` según arranca cada documento y terminando con la lista de
    `ConversionResult` del batch completo como último elemento yieldeado.

    `process_with_ocr()` es una única llamada bloqueante que procesa todo el batch
    de un tirón (a diferencia de `_convert_documents`, que yieldea entre documento y
    documento porque itera ella misma) -- para poder yieldear progreso en vivo
    mientras ese `await` sigue en curso, se lanza como una `asyncio.Task` en
    paralelo cuyo `progress_callback` empuja eventos a una cola que este generador
    va drenando en orden FIFO. La propia tarea empuja al final el resultado (o la
    excepción, para no dejar la cola esperando para siempre si `process_with_ocr`
    falla) como último elemento -- así se garantiza que todo el progreso ya se
    yiendeó antes de que el llamador lea el resultado final. Si este generador se
    cierra antes de que la tarea termine (p. ej. el cliente WebSocket se desconecta
    a mitad del OCR), el `finally` cancela la tarea -- deja de esperarla y de
    consumir sus eventos -- en vez de dejarla huérfana enviando progreso que ya
    nadie escucha. Ojo: esto NO interrumpe el documento que `DocumentConverter`
    esté procesando en ese instante -- `convert_document()` delega el parseo real
    a un hilo (`asyncio.to_thread`, ver `converter.py`), y ese hilo sigue corriendo
    en segundo plano hasta terminar por su cuenta aunque cancelemos la `Task` que
    lo esperaba; mismo comportamiento que ya tenía el `await` bloqueante original.
    """
    options = options or ScanOptions()
    progress_queue: asyncio.Queue[ScanEvent | list[ConversionResult] | Exception] = asyncio.Queue()
    # G38: parada entre documentos dentro del lote (cancelación o tope); solo si se piden, para no cambiar la
    # llamada de siempre (compatibilidad con quien sustituye `process_with_ocr`).
    stop_kwargs: dict[str, Any] = {}
    if cancel_token is not None:
        stop_kwargs["cancel_token"] = cancel_token
    if max_documents is not None:
        stop_kwargs["max_documents"] = max_documents

    async def _on_progress(doc: DocumentMetadata, index: int, total: int) -> None:
        await progress_queue.put(ScanEvent(event=ScanEventType.OCR_FILE_STARTED, data={"path": doc.full_path, "index": index, "total": total}))

    async def _run_batch() -> None:
        try:
            scheduler = OCRScheduler(artifacts_path=options.artifacts_path, allow_model_downloads=options.allow_model_downloads)
            batch_results = await scheduler.process_with_ocr(
                ocr_candidates,
                output_dir,
                use_gpu=use_gpu,
                extract_images=extract_images,
                use_picture_description=use_picture_description,
                scan_roots=scan_roots,
                progress_callback=_on_progress,
                **_conversion_kwargs(options),
                **_ocr_kwargs(options),
                **stop_kwargs,
            )
        except (
            OSError,
            ValueError,
            RuntimeError,
            TypeError,
            DocOrganizeError,
        ) as exc:  # reenviado tal cual al consumidor de la cola; `asyncio.CancelledError`
            # (BaseException, no Exception) se deja propagar sin capturar aquí a propósito: si esta tarea se
            # cancela desde `_stream_ocr_batch` (cliente desconectado a mitad de OCR), debe completarse como
            # "cancelada" de verdad, no como "terminada con éxito y un CancelledError metido en la cola".
            await progress_queue.put(exc)
            return
        await progress_queue.put(batch_results)

    task = asyncio.create_task(_run_batch())
    try:
        while True:
            item = await progress_queue.get()
            if isinstance(item, Exception):
                raise item
            yield item
            if not isinstance(item, ScanEvent):
                return
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
