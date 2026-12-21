"""
Orquestación de escaneo + caché + conversión, y deduplicación bajo demanda.

Extraído de `main.py` en Fase D-2b (§2.7.3): `ScanCommand` es un módulo de
orquestación Level 3 (`architecture.instructions.md`) usado por el CLI (`main.py`)
y por consumidores como doc_organize_web, así que no pertenece a ninguno; vive en su
propio módulo para que ninguno dependa del otro.

`run`/`run_streaming` (escanear+cachear+convertir) y `deduplicate_streaming`
(buscar y mover duplicados) son dos acciones independientes, no un único
pipeline: la deduplicación es una acción explícita a petición del usuario, no
un paso automático del escaneo — ambos entry points la ofrecen como una
operación separada que el usuario ejecuta antes de escanear.
"""

import asyncio
import contextlib
import json
import logging
import shutil
import time
import uuid

from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Final

from doc_organize.cache import CacheManager
from doc_organize.converter import DocumentConverter, OCRScheduler
from doc_organize.core.constants import MAX_AUTO_ERROR_RETRIES
from doc_organize.core.exceptions import DocOrganizeError, OperationCancelledError
from doc_organize.core.models import (
    CacheEntry,
    ConversionResult,
    ConversionStatus,
    DedupEvent,
    DedupEventType,
    DedupMode,
    DocumentMetadata,
    DocumentStatus,
    DuplicateGroup,
    ScanErrorEntry,
    ScanErrorReport,
    ScanEvent,
    ScanEventType,
    ScanOptions,
    ScanRunReport,
)
from doc_organize.core.progress import CancelToken, ProgressCallback, ProgressEvent, checkpoint
from doc_organize.dedup import DeduplicationManager
from doc_organize.projects.layout import resolve_images_dir, resolve_output_paths
from doc_organize.scan.scan_history_store import append_scan_run
from doc_organize.scanner import DocumentScanner
from doc_organize.scanner.document_scanner import EntryFilter
from doc_organize.utils.date_format import format_duration
from doc_organize.utils.logging import get_logger
from doc_organize.utils.memory import MemoryReleaser, release_memory
from doc_organize.validators import FolderValidator

logger = get_logger(__name__)

#: Máximo de avisos de salidas compartidas entre raíces en el evento `SCANNED` (G18).
_MAX_COLLISION_WARNINGS = 20


@dataclass
class ScanSummary:
    """Resumen imprimible del resultado de `scan` (uso interno, no un modelo de dominio)."""

    scanned: int = 0
    new: int = 0
    modified: int = 0
    unchanged: int = 0
    converted: int = 0
    conversion_errors: int = 0
    ocr_required: int = 0
    ocr_processed: int = 0
    error_retries: int = 0
    error_retries_capped: int = 0
    duration_seconds: float = 0.0
    discovery_duration_seconds: float = 0.0
    total_conversion_seconds: float = 0.0
    #: Ficheros que no se pudieron leer tras agotar los reintentos de E/S (G11, 1.1.0).
    io_errors: int = 0
    #: Conversiones que quedaron sin hacer al parar por `ScanOptions.max_documents` (G38, 1.1.0): documentos sin
    #: convertir más candidatos de OCR sin procesar. Se hacen en la llamada siguiente.
    remaining: int = 0
    #: `"max_documents"` si el escaneo paró al llegar al límite; `None` si terminó todo (G38, 1.1.0).
    stopped_reason: str | None = None
    #: Entradas de la caché anterior al escaneo bajo `ScanOptions.exclude_paths` o que encajan con `ignore_patterns`
    #: (G41, 1.3.0): sin `force` se conservan; con `force` se han borrado. Se cuenta desde la caché, sin recorrer el disco.
    excluded_cached: int = 0

    def render(self) -> str:
        lines = [
            f"Documentos escaneados: {self.scanned}",
            f"  nuevos: {self.new} | modificados: {self.modified} | sin cambios: {self.unchanged}",
            f"Convertidos: {self.converted} (errores: {self.conversion_errors}, reintentos de errores previos: {self.error_retries})",
            f"Requieren OCR: {self.ocr_required} (procesados con OCR: {self.ocr_processed})",
        ]
        if self.error_retries_capped:
            lines.append(f"Sin reintentar (límite de {MAX_AUTO_ERROR_RETRIES} reintentos alcanzado): {self.error_retries_capped}")
        if self.io_errors:
            lines.append(f"No se pudieron leer (errores de E/S): {self.io_errors}")
        if self.stopped_reason == "max_documents":
            lines.append(f"Parado al llegar al máximo de documentos: quedan {self.remaining} conversiones pendientes")
        if self.excluded_cached:
            lines.append(f"Documentos de la caché excluidos del escaneo: {self.excluded_cached}")
        lines.append(
            f"Descubrimiento de ficheros: {format_duration(self.discovery_duration_seconds)} "
            f"| Conversión (total acumulado): {format_duration(self.total_conversion_seconds)}"
        )
        lines.append(f"Tiempo de ejecución: {format_duration(self.duration_seconds)}")
        return "\n".join(lines)


@dataclass
class DeduplicationSummary:
    """Resumen imprimible del resultado de `ScanCommand.deduplicate_streaming()`
    (su evento `COMPLETED`), uso interno, no un modelo de dominio — un consumidor
    retransmite `DedupEvent` tal cual."""

    groups_found: int = 0
    moved: int = 0
    duration_seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    failed_paths: list[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [
            f"Grupos de duplicados detectados: {self.groups_found}",
            f"Archivos movidos a duplicados/: {self.moved}",
            f"Tiempo de ejecución: {format_duration(self.duration_seconds)}",
        ]
        if self.warnings:
            lines.append(f"Avisos ({len(self.warnings)}):")
            lines.extend(f"  - {warning}" for warning in self.warnings)
        if self.failed_paths:
            lines.append(f"No se pudieron mover ({len(self.failed_paths)}):")
            lines.extend(f"  - {path}" for path in self.failed_paths)
        return "\n".join(lines)


def resolve_scan_options(
    options: ScanOptions | None,
    *,
    use_ocr: bool | None,
    use_gpu: bool | None,
    force: bool,
    include_audio_video: bool,
    extract_images: bool,
    use_picture_description: bool,
) -> ScanOptions:
    """Opciones efectivas de un escaneo: `options` o, si no se pasa, los indicadores sueltos (forma anterior a G13).

    Raises:
        TypeError: Se pasan a la vez `options` e indicadores sueltos, o falta `use_ocr`/`use_gpu` sin `options`.
    """
    loose = (force, include_audio_video, extract_images, use_picture_description)
    if options is not None:
        if use_ocr is not None or use_gpu is not None or any(loose):
            raise TypeError("Pasa las opciones del escaneo en `options` o como argumentos sueltos, no de las dos formas")
        return options
    if use_ocr is None or use_gpu is None:
        raise TypeError("Indica `options=ScanOptions(...)` (o `use_ocr` y `use_gpu`)")
    return ScanOptions(
        use_ocr=use_ocr,
        use_gpu=use_gpu,
        force=force,
        include_audio_video=include_audio_video,
        extract_images=extract_images,
        use_picture_description=use_picture_description,
    )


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
    return kwargs


#: Campos de `CacheEntry` que vienen del sistema de ficheros y no del contenido: se refrescan aunque el hash no cambie.
_FILE_METADATA_FIELDS: Final = ("size_bytes", "created_time", "mime_type", "file_permissions", "owner_name")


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


class ScanCommand:
    """Orquesta escaneo + caché + conversión, y deduplicación bajo demanda (Fase D-1, Fase D-2b).

    No es un módulo de dominio nuevo (`workflow/` sigue fuera de alcance, v0.2.0):
    es una capa de pegamento — Level 3 según `architecture.instructions.md` — que
    solo llama a los servicios ya implementados de Level 2 con las rutas resueltas
    por `ProjectRegistry` o por flags explícitos, sin cambiar ninguno de sus
    contratos. Compartida por el CLI (`main.py`) y doc_organize_web.

    Attributes:
        logger (logging.Logger): Logger estructurado de la instancia.
    """

    def __init__(self) -> None:
        self.logger = get_logger(__name__)

    async def run(
        self,
        paths: list[str],
        output_dir: Path,
        cache_db: Path,
        folders_json: Path,
        use_ocr: bool | None = None,
        use_gpu: bool | None = None,
        force: bool = False,
        include_audio_video: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        error_log_path: Path | None = None,
        history_log_path: Path | None = None,
        *,
        options: ScanOptions | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
    ) -> ScanSummary:
        """Ejecuta el pipeline y devuelve solo el resumen final (contrato sin cambios,
        Fase D-1). Consume `run_streaming()` y se queda con su evento `completed` —
        ver `§2.7.3` (Fase D-2b): la orquestación real vive ahora ahí.
        """
        summary = ScanSummary()
        async for event in self.run_streaming(
            paths,
            output_dir,
            cache_db,
            folders_json,
            use_ocr,
            use_gpu,
            force,
            include_audio_video,
            extract_images,
            use_picture_description,
            error_log_path,
            history_log_path,
            options=options,
            on_progress=on_progress,
            cancel_token=cancel_token,
        ):
            if event.event is ScanEventType.CANCELLED:
                raise OperationCancelledError("Escaneo cancelado")
            if event.event is ScanEventType.COMPLETED:
                summary = ScanSummary(**event.data)
        return summary

    async def run_streaming(
        self,
        paths: list[str],
        output_dir: Path,
        cache_db: Path,
        folders_json: Path,
        use_ocr: bool | None = None,
        use_gpu: bool | None = None,
        force: bool = False,
        include_audio_video: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        error_log_path: Path | None = None,
        history_log_path: Path | None = None,
        *,
        options: ScanOptions | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
    ) -> AsyncIterator[ScanEvent]:
        """Orquesta escaneo + caché + conversión, emitiendo un `ScanEvent` por paso (detalle en `_run_pipeline`).

        Args:
            on_progress: Recibe un `ProgressEvent` (fase, `processed`/`total`, documento actual) por cada evento
                (L-2). Un fallo del callback se registra y no para el escaneo.
            cancel_token: Si se cancela, el escaneo para **entre documentos**: guarda en `cache_db` lo ya convertido
                (un escaneo posterior continúa desde ahí), escribe el `ScanErrorReport` de lo procesado (si hay
                `error_log_path` y errores), registra la ejecución como incompleta y emite `CANCELLED` como último
                evento en lugar de `COMPLETED`. Desde 1.1.0 también entre documentos de la fase OCR (G38): lo ya
                procesado con OCR se guarda y el resto sigue `ocr_pending`.

        Durante la conversión, lo convertido se guarda en `cache_db` cada `ScanOptions.cache_save_every` documentos o
        `cache_save_seconds` segundos, y también si el escaneo termina por una excepción o se cierra el generador
        (L-10a): el siguiente escaneo no reconvierte lo ya hecho. En la fase de OCR los resultados llegan al final del
        lote (o al pararlo), así que una excepción o un `kill` durante el OCR deja esos documentos en `ocr_pending`.

        Con `ScanOptions.max_documents` (G38, 1.1.0) el escaneo para de forma ordenada tras ese número de conversiones
        de Docling (la primera pasada y la de OCR cuentan por separado), guarda la caché y termina con `COMPLETED`;
        su resumen trae `stopped_reason="max_documents"` y `remaining` (conversiones pendientes, que hace la llamada
        siguiente con los mismos argumentos).

        El resto de argumentos se describe en `_run_pipeline`.
        """
        tracker = _ProgressTracker("scan", on_progress, self.logger)
        async with contextlib.aclosing(
            self._run_pipeline(
                paths,
                output_dir,
                cache_db,
                folders_json,
                use_ocr,
                use_gpu,
                force,
                include_audio_video,
                extract_images,
                use_picture_description,
                error_log_path,
                history_log_path,
                options=options,
                cancel_token=cancel_token,
            )
        ) as events:
            async for event in events:
                tracker.feed(event.event.value, event.data)
                yield event

    async def _run_pipeline(
        self,
        paths: list[str],
        output_dir: Path,
        cache_db: Path,
        folders_json: Path,
        use_ocr: bool | None = None,
        use_gpu: bool | None = None,
        force: bool = False,
        include_audio_video: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        error_log_path: Path | None = None,
        history_log_path: Path | None = None,
        *,
        options: ScanOptions | None = None,
        cancel_token: CancelToken | None = None,
    ) -> AsyncGenerator[ScanEvent]:
        """Orquesta escaneo + caché + conversión, emitiendo progreso.

        Fase D-2b (`§2.7.3`): misma orquestación que antes vivía solo en `run()`,
        ahora factorizada aquí para que un consumidor pueda retransmitir cada
        evento (p. ej. por WebSocket o SSE) sin duplicar la lógica del pipeline. Cada fase delega en
        un método privado (reduce la complejidad ciclomática de este método a la de
        "qué fases hay y en qué orden", no al detalle de cada una).

        La deduplicación NO forma parte de este pipeline: es una acción separada y
        explícita a petición del usuario (`deduplicate()`, más abajo) — la página
        "Escanear" bloquea este paso hasta que esa otra se haya ejecutado en la
        misma visita. Antes de esta sesión, `run_streaming()` deduplicaba
        internamente (opcional primero, incondicional después); se separó porque
        un pipeline combinado no permite exigir "deduplicar antes de escanear"
        como dos pasos distintos que el usuario controla.

        Args:
            options: Opciones del escaneo (`ScanOptions`, recomendado desde 0.10.0). Si se pasa,
                no se pueden pasar también `use_ocr`, `use_gpu`, `force`, `include_audio_video`,
                `extract_images` ni `use_picture_description` (`TypeError`).
            force: Si `True`, ignora la caché existente (se vacía antes de
                comparar, así que `get_changes()` trata todos los documentos
                como nuevos) y borra los `.md`/`.json` ya generados de
                ficheros que estaban en la caché anterior pero ya no aparecen
                en este escaneo (renombrados, movidos o eliminados desde la
                última pasada). Los ficheros que sí siguen presentes no se
                borran de antemano: `DocumentConverter` ya sobrescribe su
                salida al reconvertirlos, en el mismo path derivado de su ruta.
                Los documentos de carpetas que no se pudieron listar
                (`ScanResult.unreadable_dirs`) no cuentan como desaparecidos: se
                conservan su salida y su entrada de caché (L-10d, G19).
            error_log_path: Si se indica y esta ejecución produce algún error de
                conversión/OCR, se añade una línea `ScanErrorReport` a este fichero
                JSONL (append-only, se crea la carpeta si falta). `None` (por
                defecto) desactiva la persistencia del histórico de errores sin
                afectar al resto del pipeline — usado por llamadores que no operan
                sobre un proyecto (p. ej. el CLI sin `--project`).
            history_log_path: Si se indica, se añade una línea `ScanRunReport` a
                este fichero JSONL (append-only, se crea la carpeta si falta) al
                terminar la ejecución — con `completed=True` si se alcanzó el
                evento `COMPLETED`, o `completed=False` si una excepción
                interrumpió el pipeline antes. A diferencia de `error_log_path`,
                se registra SIEMPRE (no solo si hubo errores): mide cuánto tarda
                cada ejecución, no gestiona errores. `None` (por defecto)
                desactiva la persistencia del histórico de tiempos.
        """
        opts = resolve_scan_options(
            options,
            use_ocr=use_ocr,
            use_gpu=use_gpu,
            force=force,
            include_audio_video=include_audio_video,
            extract_images=extract_images,
            use_picture_description=use_picture_description,
        )
        use_ocr, use_gpu, force = opts.use_ocr, opts.use_gpu, opts.force
        include_audio_video, extract_images = opts.include_audio_video, opts.extract_images
        use_picture_description = opts.use_picture_description
        scan_run_id = uuid.uuid4().hex
        started_at = datetime.now(UTC).isoformat()
        start = time.monotonic()
        summary = ScanSummary()
        completed_ok = False
        try:
            yield ScanEvent(event=ScanEventType.STARTED, data={})

            clean_paths, path_warnings = await self._resolve_scan_paths(paths, folders_json)

            # G11: con `reuse_unchanged_hashes`, la caché se lee antes del recorrido para no rehashear lo que no cambió.
            known_entries: dict[str, CacheEntry] | None = None
            scan_kwargs: dict[str, Any] = {}
            if opts.reuse_unchanged_hashes and not force:
                async with CacheManager(cache_db) as cache:
                    known_entries = await cache.load_cache()
                scan_kwargs["known_entries"] = known_entries
            # G41: solo si hay exclusiones, para que quien sustituye `scan_folders` siga recibiendo la llamada de antes.
            if opts.exclude_paths:
                scan_kwargs["exclude_paths"] = opts.exclude_paths
            if opts.ignore_patterns:
                scan_kwargs["ignore_patterns"] = opts.ignore_patterns

            async with DocumentScanner(
                io_retries=opts.io_retries, io_retry_backoff_s=opts.io_retry_backoff_s, capture_owner=opts.capture_owner
            ) as scanner:
                # exclude_dir=output_dir: sin esto, si una de `clean_paths` contiene el
                # `output_dir` de un escaneo previo con `extract_images=True`, el escaneo
                # redescubre las imagenes ya extraidas (`img/<stem>/*.png`) como
                # documentos nuevos; una reconversion posterior en el mismo pase borra esa
                # carpeta (`shutil.rmtree` en `DocumentConverter._write_outputs`) y la
                # "conversion" de esa imagen falla con FileNotFoundError.
                scan_result = await scanner.scan_folders(
                    clean_paths, include_audio_video=include_audio_video, exclude_dir=output_dir.resolve(), **scan_kwargs
                )
            summary.scanned = len(scan_result.documents)
            summary.discovery_duration_seconds = scan_result.scan_duration_seconds
            unreadable_dirs = scan_result.unreadable_dirs
            unreadable_files = scan_result.unreadable_files
            summary.io_errors = len(unreadable_files)
            path_warnings = [
                *path_warnings,
                *(f"No se pudo leer la carpeta '{folder}': sus documentos no se procesan en este escaneo." for folder in unreadable_dirs),
                *(f"No se pudo leer '{path}': {error}. No se procesa en este escaneo." for path, error in unreadable_files.items()),
                *self._output_collision_warnings(scan_result.documents, output_dir, clean_paths, opts),
            ]

            async with CacheManager(cache_db) as cache:
                cached_entries = known_entries if known_entries is not None else await cache.load_cache()
                if opts.exclude_paths or opts.ignore_patterns:
                    # G41: lo excluido no aparece en el recorrido; sin `force` su entrada sigue en la caché (no se toca)
                    # y con `force` cuenta como huérfano más abajo, igual que un fichero borrado.
                    entry_filter = EntryFilter.build(opts.exclude_paths, opts.ignore_patterns)
                    resolved_roots = [str(Path(root).expanduser().resolve()) for root in clean_paths]
                    summary.excluded_cached = sum(1 for path in cached_entries if entry_filter.covers_cached(path, resolved_roots))
                if force:
                    current_paths = {doc.full_path for doc in scan_result.documents}
                    orphaned_paths = set(cached_entries) - current_paths
                    # L-10d: lo que cuelga de una carpeta que no se pudo listar no ha desaparecido (p. ej. un montaje de
                    # red caído): ni se borra su salida ni se pierde su entrada de caché.
                    # G11: lo mismo con un fichero que no se pudo leer.
                    unlisted_paths = {path for path in orphaned_paths if _is_under_any(path, unreadable_dirs) or path in unreadable_files}
                    await self._delete_orphaned_outputs(
                        orphaned_paths - unlisted_paths, output_dir, clean_paths, include_root_name=opts.root_name_in_output
                    )
                    await cache.clear()
                    await cache.save_entries([cached_entries[path] for path in sorted(unlisted_paths)])
                    cached_entries = {}
                new_files, modified_files, unchanged_files = cache.get_changes(cached_entries, scan_result.documents)
                summary.new, summary.modified, summary.unchanged = (
                    len(new_files),
                    len(modified_files),
                    len(unchanged_files),
                )
                new_set = set(new_files)
                modified_set = set(modified_files)
                to_process_paths = new_set | modified_set
                docs_by_path = {doc.full_path: doc for doc in scan_result.documents}
                await self._refresh_file_metadata(cache, cached_entries, docs_by_path, unchanged_files)
                error_retry_paths, error_retries_capped_paths = self._collect_stale_error_paths(cached_entries, docs_by_path, to_process_paths)
                summary.error_retries = len(error_retry_paths)
                summary.error_retries_capped = len(error_retries_capped_paths)
                already_converting = to_process_paths | error_retry_paths
                docs_to_process = [docs_by_path[path] for path in already_converting if path in docs_by_path]
                yield ScanEvent(
                    event=ScanEventType.SCANNED,
                    data={
                        "scanned": summary.scanned,
                        "new": summary.new,
                        "modified": summary.modified,
                        "unchanged": summary.unchanged,
                        # Total real de ficheros que se van a convertir en esta
                        # ejecucion -- distinto de "scanned" (todos los documentos
                        # descubiertos, incluidos los que no se tocan) y de
                        # "new + modified" (tambien incluye reintentos de ficheros
                        # en ERROR sin cambios, ver `_collect_stale_error_paths`).
                        # El cliente lo usa como denominador de la barra de
                        # progreso ("Procesando X/to_process"), junto al indice
                        # que viaja en cada evento FILE_STARTED.
                        "to_process": len(docs_to_process),
                        # Ya calculado por DocumentScanner.scan_folders() (ScanResult.
                        # scan_duration_seconds) -- se surface aqui en vez de quedar
                        # como una metrica muerta que solo se logueaba.
                        "discovery_duration_seconds": summary.discovery_duration_seconds,
                        # Antes (checkboxes + preflight `/folders/validate`) el cliente
                        # ya llegaba aquí con rutas limpias y el usuario veía cualquier
                        # aviso antes de escanear. Ahora las rutas vienen siempre de
                        # `ScannedFoldersStore` sin ese preflight, así que una carpeta
                        # guardada que ya no exista en disco se descarta en silencio si
                        # no se retransmite aquí — el cliente ya muestra cada evento tal
                        # cual en el cuadro de progreso.
                        "warnings": path_warnings,
                    },
                )

                entries: list[CacheEntry] = []
                ocr_candidates: list[DocumentMetadata] = []
                cache_checkpoint = _CacheCheckpoint(cache, opts.cache_save_every, opts.cache_save_seconds)
                budget = _DocumentBudget(opts.max_documents)

                try:
                    async for event in self._convert_documents(
                        docs_to_process,
                        output_dir,
                        new_set,
                        modified_set,
                        cached_entries,
                        summary,
                        entries,
                        ocr_candidates,
                        extract_images,
                        use_picture_description,
                        clean_paths,
                        cancel_token=cancel_token,
                        options=opts,
                        cache_checkpoint=cache_checkpoint,
                        budget=budget,
                    ):
                        yield event

                    if use_ocr:
                        self._collect_stale_ocr_candidates(cached_entries, docs_by_path, already_converting, ocr_candidates)
                        async for event in self._process_ocr(
                            ocr_candidates,
                            output_dir,
                            use_gpu,
                            entries,
                            cached_entries,
                            summary,
                            extract_images,
                            use_picture_description,
                            clean_paths,
                            cancel_token=cancel_token,
                            options=opts,
                            budget=budget,
                        ):
                            yield event
                    if summary.remaining:
                        summary.stopped_reason = "max_documents"
                        self.logger.info("Escaneo parado al llegar a max_documents=%s: quedan %s", opts.max_documents, summary.remaining)
                except OperationCancelledError:
                    # L-2: lo ya convertido se guarda (un escaneo posterior continúa desde ahí; los pendientes de OCR
                    # quedan con `ocr_pending`); el `finally` registra la ejecución como incompleta. L-10d: también los
                    # errores de lo procesado.
                    await cache.save_entries(entries)
                    await self._write_error_report(
                        error_log_path, scan_run_id, summary, entries, error_retries_capped_paths, cached_entries, unreadable_files
                    )
                    self.logger.info("Escaneo cancelado tras %s documentos convertidos", summary.converted)
                    yield ScanEvent(event=ScanEventType.CANCELLED, data=asdict(summary))
                    return
                except BaseException:
                    # L-10a: excepción, cierre del generador (`aclose`) o cancelación de la tarea: se guarda lo convertido
                    # antes de propagar, sin enmascarar el error original si el guardado también falla.
                    await self._save_entries_best_effort(cache, entries)
                    raise

                await cache.save_entries(entries)
                await self._write_error_report(
                    error_log_path, scan_run_id, summary, entries, error_retries_capped_paths, cached_entries, unreadable_files
                )

            summary.duration_seconds = time.monotonic() - start
            if history_log_path is not None:
                # Persistido ANTES de yieldear COMPLETED (no en el `finally`, más
                # abajo): el cliente (folder_selector.html.j2) cierra el WebSocket
                # en cuanto recibe "completed", así que si esta escritura quedara
                # para después de que el generador se reanude tras el yield,
                # competiría con esa desconexión -- comprobado en la práctica
                # (un test del WebSocket de escaneo de la web integrada era
                # intermitente con esta escritura en el `finally`). Aquí, en
                # cambio, ya es un hecho consumado antes de que el cliente pueda
                # reaccionar al evento.
                await self._persist_scan_run(
                    history_log_path,
                    ScanRunReport(
                        scan_run_id=scan_run_id,
                        started_at=started_at,
                        finished_at=datetime.now(UTC).isoformat(),
                        duration_seconds=summary.duration_seconds,
                        total_scanned=summary.scanned,
                        completed=True,
                        discovery_duration_seconds=summary.discovery_duration_seconds,
                        total_conversion_seconds=summary.total_conversion_seconds,
                    ),
                )
            completed_ok = True
            yield ScanEvent(event=ScanEventType.COMPLETED, data=asdict(summary))
        finally:
            # Solo cubre el camino de aborto (excepción antes de completar): el
            # camino de éxito ya persistió su `ScanRunReport` más arriba.
            if history_log_path is not None and not completed_ok:
                run_report = ScanRunReport(
                    scan_run_id=scan_run_id,
                    started_at=started_at,
                    finished_at=datetime.now(UTC).isoformat(),
                    duration_seconds=time.monotonic() - start,
                    total_scanned=summary.scanned,
                    completed=False,
                    discovery_duration_seconds=summary.discovery_duration_seconds,
                    total_conversion_seconds=summary.total_conversion_seconds,
                )
                await self._persist_scan_run(history_log_path, run_report)

    async def _save_entries_best_effort(self, cache: CacheManager, entries: list[CacheEntry]) -> None:
        """Guarda `entries` en el camino de aborto (L-10a); un fallo se registra y no sustituye al error original."""
        try:
            await cache.save_entries(entries)
        except Exception as exc:  # noqa: BLE001 - la excepción que se está propagando es la que importa
            self.logger.warning("No se pudo guardar la caché tras interrumpirse el escaneo: %s: %s", type(exc).__name__, exc)
        else:
            if entries:
                self.logger.info("Escaneo interrumpido: %s entradas guardadas en caché", len(entries))

    async def _write_error_report(
        self,
        error_log_path: Path | None,
        scan_run_id: str,
        summary: ScanSummary,
        entries: list[CacheEntry],
        capped_paths: set[str],
        cached_entries: dict[str, CacheEntry],
        unreadable_files: dict[str, str] | None = None,
    ) -> None:
        """Añade el `ScanErrorReport` de esta ejecución a `error_log_path`, si se indicó y hubo errores.

        Incluye los ficheros que no se pudieron leer al escanear (G11, `unreadable_files`).
        """
        if error_log_path is None:
            return
        error_entries = self._collect_error_entries(entries, capped_paths, cached_entries)
        if unreadable_files:
            error_entries = sorted(
                [
                    *error_entries,
                    *(ScanErrorEntry(file_path=path, error_message=error, error_retry_count=1) for path, error in unreadable_files.items()),
                ],
                key=lambda entry: entry.file_path,
            )
        if error_entries:
            report = ScanErrorReport(
                scan_run_id=scan_run_id,
                timestamp=datetime.now(UTC).isoformat(),
                total_scanned=summary.scanned,
                entries=error_entries,
            )
            await self._persist_error_report(error_log_path, report)

    @staticmethod
    def _output_collision_warnings(
        documents: Sequence[DocumentMetadata], output_dir: Path, scan_roots: Sequence[str], options: ScanOptions
    ) -> list[str]:
        """Avisos de documentos de distintas raíces que irían a la misma salida (G18).

        Solo con varias raíces y `root_name_in_output=False`: entonces `2024/x/a.pdf` y `2025/x/a.pdf` acaban en
        `x/a.md` y el último convertido sobrescribe al otro. Solo se avisa de lo que la opción resolvería (documentos
        de raíces distintas, no `a.pdf` y `a.docx` de la misma carpeta), hasta `_MAX_COLLISION_WARNINGS` avisos.
        """
        if len(scan_roots) < 2 or options.root_name_in_output:
            return []
        sources_by_output: dict[Path, list[tuple[str, Path]]] = {}
        for doc in documents:
            markdown_path, _json_path = resolve_output_paths(doc.full_path, output_dir, scan_roots)
            with_root, _json_path = resolve_output_paths(doc.full_path, output_dir, scan_roots, include_root_name=True)
            sources_by_output.setdefault(markdown_path, []).append((doc.full_path, with_root))
        collisions = [
            (markdown_path, sorted(path for path, _ in sources))
            for markdown_path, sources in sorted(sources_by_output.items())
            if len({with_root for _, with_root in sources}) > 1
        ]
        warnings = [
            f"Varios documentos van a la misma salida '{markdown_path}': {', '.join(paths)}. "
            "Activa `root_name_in_output` para separar las carpetas escaneadas."
            for markdown_path, paths in collisions[:_MAX_COLLISION_WARNINGS]
        ]
        if len(collisions) > _MAX_COLLISION_WARNINGS:
            warnings.append(f"… y {len(collisions) - _MAX_COLLISION_WARNINGS} salidas más compartidas entre carpetas escaneadas.")
        return warnings

    async def _persist_scan_run(self, history_log_path: Path, report: ScanRunReport) -> None:
        """Añade `report` al histórico de duración de ejecuciones (`append_scan_run`),
        sin propagar el fallo si la escritura falla (permiso denegado, disco lleno,
        ruta bloqueada...): es telemetría opcional (AUDIT_CODE, sesión de tiempos de
        escaneo) — no debe poder abortar un escaneo que ya terminó (con éxito o no)
        por un problema ajeno al pipeline en sí, ni enmascarar la excepción original
        del camino de aborto con un segundo fallo de la misma causa."""
        try:
            await append_scan_run(history_log_path, report)
        except OSError as exc:
            self.logger.warning("No se pudo persistir el histórico de escaneo en '%s': %s", history_log_path, exc)

    async def _resolve_scan_paths(self, paths: list[str], folders_json: Path) -> tuple[list[str], list[str]]:
        """Valida `paths`, persiste el resultado en `folders_json`, devuelve
        `(rutas limpias, avisos de validación)`.

        `folders_json` se relee más tarde (Fase D-2c,
        `§2.7.4`) para re-escanear el proyecto sin que el usuario tenga que volver a
        indicar las carpetas.
        """
        validation = FolderValidator().validate_folder_set(paths)
        for warning in validation.warnings:
            self.logger.warning(warning)
        await asyncio.to_thread(folders_json.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(
            folders_json.write_text,
            json.dumps({"paths": validation.clean_paths}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return validation.clean_paths, validation.warnings

    @staticmethod
    async def _delete_orphaned_outputs(
        orphaned_paths: set[str], output_dir: Path, scan_roots: Sequence[str] = (), *, include_root_name: bool = False
    ) -> None:
        """Borra el `.md`/`.json`/`img/<stem>/` de `orphaned_paths` bajo `output_dir`, si existen.

        Usado por "forzar rescan" (`force=True`): `orphaned_paths` son rutas que
        estaban en la caché anterior pero no en el escaneo actual (fichero
        renombrado, movido o eliminado desde la última pasada) — su salida
        antigua, calculada con el mismo algoritmo que `DocumentConverter` usa al
        generarla, quedaría huérfana si no se borra aquí. Incluye `img/<stem>/`
        (AUDIT_CODE): sin esto, la carpeta de imágenes de un documento borrado con
        `extract_images=True` quedaba huérfana para siempre.

        `scan_roots` debe ser el mismo `clean_paths` de esta ejecución (las
        carpetas raíz vigentes), para que `resolve_output_paths` recalcule la
        misma ruta relativa que usó `DocumentConverter` al generar la salida
        original (ver su docstring) — no la ruta absoluta completa del disco.
        """
        for path in orphaned_paths:
            markdown_path, json_path = resolve_output_paths(path, output_dir, scan_roots, include_root_name=include_root_name)
            for artifact in (markdown_path, json_path):
                if await asyncio.to_thread(artifact.exists):
                    await asyncio.to_thread(artifact.unlink)
            images_dir = resolve_images_dir(markdown_path)
            # Sin ignore_errors=True (AUDIT_CODE): un fallo real (permiso denegado,
            # fichero bloqueado) debe quedar registrado, no silenciado — coherente con
            # que el `.unlink()` de arriba tampoco traga errores. `images_dir` puede no
            # existir (documento nunca convertido con extract_images=True); eso es
            # normal y no se loguea como fallo.
            if await asyncio.to_thread(images_dir.exists):
                try:
                    await asyncio.to_thread(shutil.rmtree, images_dir)
                except OSError as exc:
                    logger.warning("No se pudo borrar '%s' (huérfana): %s", images_dir, exc)

    async def deduplicate_streaming(
        self,
        paths: list[str],
        duplicates_dir: Path,
        folders_json: Path,
        *,
        report_dir: Path | None = None,
        mode: DedupMode = "move",
        relative_to: Path | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
        io_retries: int = 0,
        io_retry_backoff_s: float = 1.0,
    ) -> AsyncIterator[DedupEvent]:
        """Busca y mueve duplicados en `paths`, emitiendo progreso (detalle en `_dedup_pipeline`).

        Args:
            relative_to: Si se indica, `duplicates_dir` replica la ruta relativa a esta carpeta en lugar de la absoluta
                (L-11a, ver `DeduplicationManager._move_to_duplicates`); lo que no cuelgue de ella queda en `failed_paths`.
            on_progress: Recibe un `ProgressEvent` por evento (L-2); un fallo del callback no para la operación.
            cancel_token: Si se cancela, para **entre grupos**: los grupos ya movidos quedan en el informe
                (`DEDUP_REPORT.json`) y el último evento es `CANCELLED` en lugar de `COMPLETED`.
            io_retries: Reintentos ante errores de E/S transitorios al listar, hashear y copiar (G11, 1.1.0; ver
                `ScanOptions.io_retries`). Un fichero que no se puede leer no entra en la búsqueda; uno que no se puede
                copiar queda en `failed_paths`.
            io_retry_backoff_s: Espera antes del primer reintento; se duplica en cada uno.
        """
        tracker = _ProgressTracker("deduplicate", on_progress, self.logger)
        async with contextlib.aclosing(
            self._dedup_pipeline(
                paths,
                duplicates_dir,
                folders_json,
                report_dir=report_dir,
                mode=mode,
                relative_to=relative_to,
                cancel_token=cancel_token,
                io_retries=io_retries,
                io_retry_backoff_s=io_retry_backoff_s,
            )
        ) as events:
            async for event in events:
                tracker.feed(event.event.value, event.data)
                yield event

    async def _dedup_pipeline(
        self,
        paths: list[str],
        duplicates_dir: Path,
        folders_json: Path,
        *,
        report_dir: Path | None = None,
        mode: DedupMode = "move",
        relative_to: Path | None = None,
        cancel_token: CancelToken | None = None,
        io_retries: int = 0,
        io_retry_backoff_s: float = 1.0,
    ) -> AsyncGenerator[DedupEvent]:
        """Busca y mueve duplicados en `paths`, a petición explícita del usuario,
        emitiendo progreso (mismo criterio que `run_streaming()` para Escanear:
        un método de orquestación por evento, sin una variante síncrona
        "resumen final" aparte -- los llamadores que solo necesitan el resumen
        (CLI, `main.py::_run_deduplicate`) consumen el generador y se quedan con
        el evento `COMPLETED`).

        Acción independiente del pipeline de `run`/`run_streaming` (ver su
        docstring): no convierte ni cachea nada, solo escanea para poder
        calcular hashes, detecta duplicados y los mueve. Reutiliza
        `_resolve_scan_paths()` para que `folders_json` quede escrito igual que
        tras un escaneo — así deduplicar de nuevo funciona aunque el
        usuario solo haya deduplicado y no haya llegado a escanear todavía.

        Llama a `DeduplicationManager.finalize_report()` siempre, incluso sin
        grupos (`groups` vacío): así cada ejecución de "Buscar duplicados" queda
        registrada en `DEDUP_HISTORY.jsonl` (histórico completo de cada vez que
        se pulsó el botón, no solo de las veces que se movió algo).

        `started_at` se captura aquí, antes del re-escaneo, no solo antes de
        mover ficheros: la duración mostrada en pantalla debe cubrir la
        operación completa que el usuario percibe al pulsar "Buscar
        duplicados" (escaneo + detección + movimiento), mismo criterio que
        `duration_seconds` en `ScanSummary`/`ScanRunReport` para Escanear.

        El bucle de grupos está envuelto en `try/finally` (AUDIT_CODE, sesión
        2026-09-03, mismo criterio que `run_streaming()` para el histórico de
        escaneo): si una excepción real (p. ej. `move_group()` falla al mover un
        fichero bloqueado) o una desconexión del cliente a mitad de la
        iteración interrumpen este generador, los grupos ya movidos con éxito
        hasta ese punto no deben perderse sin dejar rastro — el `finally`
        persiste igualmente un `DeduplicationReport` (best-effort, nunca
        enmascara la excepción original) con lo conseguido hasta el aborto.
        """
        started_at = datetime.now(UTC)
        duplicates_dir = Path(duplicates_dir)
        DeduplicationManager.check_duplicates_dir(duplicates_dir)
        dedup_manager = DeduplicationManager(io_retries=io_retries, io_retry_backoff_s=io_retry_backoff_s)
        groups: list[DuplicateGroup] = []
        exact_moved = 0
        version_resolved = 0
        failed_paths: list[str] = []
        completed_ok = False
        # Con los valores por defecto, la misma llamada que antes de L-6 (compatibilidad con quien sustituye move_group).
        group_kwargs: dict[str, Any] = {}
        if mode != "move":
            group_kwargs["mode"] = mode
        if relative_to is not None:
            group_kwargs["relative_to"] = relative_to
        try:
            yield DedupEvent(event=DedupEventType.STARTED, data={})

            clean_paths, warnings = await self._resolve_scan_paths(paths, folders_json)

            async with DocumentScanner(io_retries=io_retries, io_retry_backoff_s=io_retry_backoff_s) as scanner:
                scan_result = await scanner.scan_folders(clean_paths)

            groups = dedup_manager.find_duplicates(scan_result.documents)
            yield DedupEvent(event=DedupEventType.DUPLICATES_FOUND, data={"groups_found": len(groups), "warnings": warnings})

            if mode != "report_only":
                await asyncio.to_thread(duplicates_dir.mkdir, parents=True, exist_ok=True)

            total = len(groups)
            for index, group in enumerate(groups, start=1):
                if cancel_token is not None and cancel_token.cancelled:
                    # L-2: parada entre grupos; el `finally` persiste el informe con los grupos ya movidos.
                    self.logger.info("Deduplicación cancelada tras %s de %s grupos", index - 1, total)
                    yield DedupEvent(event=DedupEventType.CANCELLED, data={"index": index - 1, "total": total})
                    return
                yield DedupEvent(event=DedupEventType.GROUP_STARTED, data={"index": index, "total": total, "reason": group.reason.value})
                exact, version, group_failed = await dedup_manager.move_group(group, duplicates_dir, **group_kwargs)
                exact_moved += exact
                version_resolved += version
                failed_paths.extend(group_failed)
                yield DedupEvent(
                    event=DedupEventType.GROUP_RESOLVED,
                    data={"index": index, "total": total, "moved": exact + version, "failed": len(group_failed)},
                )

            report = await dedup_manager.finalize_report(
                groups,
                duplicates_dir,
                exact_moved,
                version_resolved,
                started_at=started_at,
                failed_paths=failed_paths,
                report_dir=report_dir,
                mode=mode,
            )
            completed_ok = True
            moved = report.total_exact_duplicates + report.total_version_conflicts
            duration_seconds = report.duration_seconds if report.duration_seconds is not None else 0.0
            yield DedupEvent(
                event=DedupEventType.COMPLETED,
                data={
                    "groups_found": total,
                    "moved": moved,
                    "duration_seconds": duration_seconds,
                    "warnings": warnings,
                    "failed_paths": report.failed_paths,
                },
            )
        finally:
            # Solo cubre el camino de aborto: el camino de éxito ya persistió su
            # DeduplicationReport más arriba. `duplicates_dir.mkdir` se repite
            # aquí (idempotente) por si el aborto ocurrió antes de la primera
            # llamada, más arriba en el try.
            if not completed_ok:
                try:
                    await asyncio.to_thread(duplicates_dir.mkdir, parents=True, exist_ok=True)
                    await dedup_manager.finalize_report(
                        groups,
                        duplicates_dir,
                        exact_moved,
                        version_resolved,
                        started_at=started_at,
                        failed_paths=failed_paths,
                        report_dir=report_dir,
                        mode=mode,
                    )
                except OSError as exc:
                    self.logger.warning("No se pudo persistir el histórico de deduplicación tras un aborto: %s", exc)

    async def _convert_documents(
        self,
        docs_to_process: list[DocumentMetadata],
        output_dir: Path,
        new_set: set[str],
        modified_set: set[str],
        cached_entries: dict[str, CacheEntry],
        summary: ScanSummary,
        entries: list[CacheEntry],
        ocr_candidates: list[DocumentMetadata],
        extract_images: bool = False,
        use_picture_description: bool = False,
        scan_roots: Sequence[str] = (),
        *,
        cancel_token: CancelToken | None = None,
        options: ScanOptions | None = None,
        cache_checkpoint: _CacheCheckpoint | None = None,
        budget: _DocumentBudget | None = None,
    ) -> AsyncIterator[ScanEvent]:
        """Convierte cada documento, yieldeando `FILE_STARTED` (antes de convertirlo)
        y `FILE_CONVERTED` (al terminar) por unidad.

        `docs_to_process` incluye tanto ficheros nuevos/modificados (`new_set`/
        `modified_set`) como reintentos de ficheros sin cambios cuya conversión
        anterior quedó en `ERROR` (`_collect_stale_error_paths`) — estos últimos
        conservan `status=UNCHANGED`, ya que su hash no varió. `cached_entries`
        se usa solo para leer el `error_retry_count` previo de cada documento
        (`_build_entry` lo incrementa en fallo / lo resetea en éxito).

        `FILE_STARTED` lleva `index` (1-based) y `total = len(docs_to_process)`,
        mismo total que ya viaja en el evento `SCANNED` (`to_process`) — así el
        cliente puede mostrar "Procesando X/Y: nombre" en vivo, en vez de solo
        poder inferir el fichero recién terminado a partir de `FILE_CONVERTED`.

        Muta `summary`/`entries`/`ocr_candidates` in-place (son del llamador) en vez
        de devolverlos: es la forma más simple de combinar "acumula resultados" con
        "yieldea progreso" sin duplicar la lógica en dos métodos (uno con `yield`,
        otro con `return`) — contrato interno de esta clase, no una API pública.

        `options` aporta lo añadido en 0.12.0 (carpeta de modelos, nombre de la raíz,
        `source_path` del JSON); `cache_checkpoint` guarda la caché por el camino (L-10a).
        Con `budget` agotado (G38) para antes del siguiente documento y suma lo que falta a
        `summary.remaining`.
        """
        options = options or ScanOptions()
        conversion_kwargs = _conversion_kwargs(options)
        total = len(docs_to_process)
        releaser = MemoryReleaser()  # G38: ver `utils.memory`
        async with DocumentConverter(artifacts_path=options.artifacts_path, allow_model_downloads=options.allow_model_downloads) as converter:
            for index, doc in enumerate(docs_to_process, start=1):
                checkpoint(cancel_token)  # L-2: parada entre documentos
                if budget is not None and budget.exhausted:
                    summary.remaining += total - index + 1
                    break
                yield ScanEvent(
                    event=ScanEventType.FILE_STARTED,
                    data={"path": doc.full_path, "index": index, "total": total},
                )
                result = await converter.convert_document(
                    doc,
                    output_dir,
                    use_ocr=False,
                    extract_images=extract_images,
                    use_picture_description=use_picture_description,
                    scan_roots=scan_roots,
                    **conversion_kwargs,
                )
                if budget is not None:
                    budget.consume()
                releaser.after_document()
                if doc.full_path in new_set:
                    status = DocumentStatus.NEW
                elif doc.full_path in modified_set:
                    status = DocumentStatus.MODIFIED
                else:
                    status = DocumentStatus.UNCHANGED
                if result.success:
                    summary.converted += 1
                else:
                    summary.conversion_errors += 1
                if result.ocr_required:
                    summary.ocr_required += 1
                    ocr_candidates.append(doc)
                summary.total_conversion_seconds += result.duration_seconds
                cached = cached_entries.get(doc.full_path)
                previous_retry_count = cached.error_retry_count if cached else 0
                entries.append(self._build_entry(doc, result, status, ocr_pending=result.ocr_required, previous_retry_count=previous_retry_count))
                if cache_checkpoint is not None:
                    await cache_checkpoint.maybe_save(entries)
                yield ScanEvent(
                    event=ScanEventType.FILE_CONVERTED,
                    data={
                        "path": doc.full_path,
                        "success": result.success,
                        "ocr_required": result.ocr_required,
                        "duration_seconds": result.duration_seconds,
                    },
                )
        # Los modelos de la primera pasada se sueltan antes de cargar los del OCR.
        release_memory()

    @staticmethod
    def _collect_stale_error_paths(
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

    @staticmethod
    def _collect_stale_ocr_candidates(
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

    @staticmethod
    async def _stream_ocr_batch(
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

    async def _process_ocr(
        self,
        ocr_candidates: list[DocumentMetadata],
        output_dir: Path,
        use_gpu: bool,
        entries: list[CacheEntry],
        cached_entries: dict[str, CacheEntry],
        summary: ScanSummary,
        extract_images: bool = False,
        use_picture_description: bool = False,
        scan_roots: Sequence[str] = (),
        *,
        cancel_token: CancelToken | None = None,
        options: ScanOptions | None = None,
        budget: _DocumentBudget | None = None,
    ) -> AsyncIterator[ScanEvent]:
        """Reprocesa `ocr_candidates` con OCR, yieldeando `OCR_STARTED`, un
        `OCR_FILE_STARTED`/`OCR_PROCESSED` por unidad, en ese orden relativo.

        `extract_images`/`use_picture_description`/`scan_roots` se propagan igual que en
        la primera pasada (`_convert_documents`): un documento que necesitó OCR no debe
        perder estas opciones solo por resolverse en esta segunda pasada -- `scan_roots`
        en particular debe coincidir para que ambas pasadas calculen la misma ruta de
        salida para un mismo documento (ver `DocumentConverter.resolve_output_paths`).

        Muta `entries`/`summary` in-place, mismo contrato que `_convert_documents`. Un
        `return` temprano en una función `async def` con `yield` es válido: simplemente
        termina el generador sin producir nada, no hace falta un generador vacío aparte.

        El progreso en vivo del batch (`OCR_FILE_STARTED`) lo produce `_stream_ocr_batch`
        -- ver su docstring para el porqué de la tarea+cola detrás.

        Cancelación y `budget` (G38, 1.1.0): el lote para entre documentos y devuelve lo ya
        procesado, que se registra en `entries` antes de lanzar `OperationCancelledError` (el
        llamador lo guarda en la caché); lo que falta sigue `OCR_PENDING`. Con `budget`
        agotado lo que falta se suma a `summary.remaining`.
        """
        if not ocr_candidates:
            return
        if budget is not None and budget.exhausted:
            summary.remaining += len(ocr_candidates)
            return
        checkpoint(cancel_token)
        total = len(ocr_candidates)
        yield ScanEvent(event=ScanEventType.OCR_STARTED, data={"to_process": total})

        ocr_results: list[ConversionResult] = []
        # `aclosing` (no un `async for` a secas): si este generador se cierra a mitad
        # de consumo (cliente WebSocket desconectado), garantiza que se llame a
        # `_stream_ocr_batch.aclose()` -- y por tanto su `finally` cancele la tarea de
        # OCR en curso -- en vez de dejarlo a merced del recolector de basura.
        async with contextlib.aclosing(
            self._stream_ocr_batch(
                ocr_candidates,
                output_dir,
                use_gpu,
                extract_images,
                use_picture_description,
                scan_roots,
                options=options,
                cancel_token=cancel_token,
                max_documents=budget.left if budget is not None else None,
            )
        ) as ocr_stream:
            async for item in ocr_stream:
                if isinstance(item, ScanEvent):
                    yield item
                else:
                    ocr_results = item

        if budget is not None:
            budget.consume(len(ocr_results))
        if not (cancel_token is not None and cancel_token.cancelled):
            summary.remaining += total - len(ocr_results)
        summary.ocr_processed = sum(1 for result in ocr_results if result.success)
        entries_by_path = {entry.file_path: entry for entry in entries}
        # Con parada a mitad (G38), `ocr_results` es un prefijo de `ocr_candidates`: el resto sigue OCR_PENDING.
        for doc, result in zip(ocr_candidates[: len(ocr_results)], ocr_results, strict=True):
            previous = entries_by_path.get(doc.full_path)
            status = previous.status if previous else DocumentStatus.UNCHANGED
            if previous is not None:
                previous_retry_count = previous.error_retry_count
            else:
                cached = cached_entries.get(doc.full_path)
                previous_retry_count = cached.error_retry_count if cached else 0
            new_entry = self._build_entry(doc, result, status, ocr_pending=False, previous_retry_count=previous_retry_count)
            entries_by_path[doc.full_path] = new_entry
            summary.total_conversion_seconds += result.duration_seconds
            yield ScanEvent(
                event=ScanEventType.OCR_PROCESSED,
                data={"path": doc.full_path, "success": result.success, "duration_seconds": result.duration_seconds},
            )
        entries[:] = list(entries_by_path.values())
        # L-2: el lote corre en un hilo y paró antes del siguiente documento; lo procesado ya está en `entries`.
        checkpoint(cancel_token)

    async def _refresh_file_metadata(
        self,
        cache: CacheManager,
        cached_entries: dict[str, CacheEntry],
        docs_by_path: dict[str, DocumentMetadata],
        unchanged_paths: list[str],
    ) -> None:
        """Actualiza en la caché los metadatos de fichero de lo que no se reconvierte (1.5.0).

        Sin esto, una entrada de una versión anterior, o un cambio de permisos o propietario sin cambio de contenido,
        no llegaría a la caché hasta que el documento cambiase. Un fallo al guardar (p. ej. base bloqueada) no para el
        escaneo: el siguiente lo vuelve a intentar.
        """
        stale: list[CacheEntry] = []
        for path in unchanged_paths:
            doc, entry = docs_by_path[path], cached_entries[path]
            update = {name: getattr(doc, name) for name in _FILE_METADATA_FIELDS}
            if any(getattr(entry, name) != value for name, value in update.items()):
                cached_entries[path] = entry.model_copy(update=update)
                stale.append(cached_entries[path])
        if not stale:
            return
        try:
            await cache.save_entries(stale)
        except Exception as exc:  # noqa: BLE001 - es un refresco; la conversión no depende de él
            self.logger.warning("No se pudieron actualizar los metadatos de fichero en la caché: %s: %s", type(exc).__name__, exc)

    @staticmethod
    def _build_entry(
        doc: DocumentMetadata,
        result: ConversionResult,
        status: DocumentStatus,
        *,
        ocr_pending: bool,
        previous_retry_count: int = 0,
    ) -> CacheEntry:
        if not result.success:
            conversion_status = ConversionStatus.ERROR
            error_retry_count = previous_retry_count + 1
        else:
            error_retry_count = 0
            conversion_status = ConversionStatus.OCR_PENDING if ocr_pending else ConversionStatus.SUCCESS
        return CacheEntry(
            file_path=doc.full_path,
            sha256_hash=doc.sha256_hash,
            timestamp=doc.modified_time,
            size_bytes=doc.size_bytes,
            status=status,
            conversion_status=conversion_status,
            error_message=result.error,
            error_retry_count=error_retry_count,
            created_time=doc.created_time,
            mime_type=doc.mime_type,
            file_permissions=doc.file_permissions,
            owner_name=doc.owner_name,
        )

    @staticmethod
    def _collect_error_entries(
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

    async def _persist_error_report(self, error_log_path: Path, report: ScanErrorReport) -> None:
        """Añade `report` como una línea JSON a `error_log_path` (crea la carpeta
        contenedora si falta). Mismo patrón append-only que `DEDUP_HISTORY.jsonl`:
        una línea por ejecución, nunca se reescribe.

        No propaga el fallo si la escritura falla (permiso denegado, disco lleno,
        ruta bloqueada...): mismo criterio que `_persist_scan_run` (AUDIT_CODE,
        sesión de tiempos de escaneo) — es un histórico informativo, no debe poder
        abortar un escaneo que por lo demás terminó con éxito.
        """
        try:
            await asyncio.to_thread(error_log_path.parent.mkdir, parents=True, exist_ok=True)

            def _append() -> None:
                with error_log_path.open("a", encoding="utf-8") as handle:
                    handle.write(report.model_dump_json() + "\n")

            await asyncio.to_thread(_append)
        except OSError as exc:
            self.logger.warning("No se pudo persistir el histórico de errores de escaneo en '%s': %s", error_log_path, exc)


__all__ = ["DeduplicationSummary", "ScanCommand", "ScanSummary"]
