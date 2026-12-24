"""Salidas que faltan o están dañadas de documentos sin cambios (4.3.0): cuáles hay que volver a convertir.

La caché solo sabe que el original no ha cambiado. Si alguien borra su `.md` o el disco se llena a mitad de una copia, el
documento constaba como convertido y nada lo rehacía salvo `force`, que lo reconvierte todo.
"""

import hashlib
import json
import os
import stat

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentMetadata, ScanOptions
from doc_organize.projects.layout import OutputPathResolver
from doc_organize.scan._output_collisions import owns_output
from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

_NAMES_IN_WARNING = 5
_JSON_TAIL_BYTES = 64


@dataclass(frozen=True)
class BrokenOutputs:
    """Resultado de la revisión.

    Attributes:
        reconvert (set[str]): Documentos que hay que convertir aunque no hayan cambiado.
        warnings (list[str]): Avisos para el evento `SCANNED`.
    """

    reconvert: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


def find_broken_outputs(
    unchanged: Iterable[str],
    docs_by_path: Mapping[str, DocumentMetadata],
    cached_entries: Mapping[str, CacheEntry],
    output_dir: Path,
    scan_roots: Sequence[str],
    options: ScanOptions,
) -> BrokenOutputs:
    """Documentos de `unchanged` que constan como convertidos y no tienen su `.md` y su `.json` en condiciones.

    No modifica nada. Ante la duda (un error al mirar que no sea «no existe»), la salida se da por buena.

    Args:
        unchanged: Documentos sin cambios y sin conversión ya prevista.
        docs_by_path: Los documentos de este escaneo.
        cached_entries: La caché.
        output_dir: Carpeta de las conversiones.
        scan_roots: Carpetas escaneadas.
        options: Opciones del escaneo.
    """
    # Un pendiente de OCR se reprocesa igual en un escaneo con OCR: aquí se convertiría dos veces.
    statuses = {ConversionStatus.SUCCESS} if options.use_ocr else {ConversionStatus.SUCCESS, ConversionStatus.OCR_PENDING}
    candidates = sorted(path for path in unchanged if path in cached_entries and cached_entries[path].conversion_status in statuses)
    if not candidates:
        return BrokenOutputs()
    if _is_missing_or_empty(output_dir):
        warning = (
            f"La carpeta de conversiones '{output_dir}' no existe o está vacía y la caché tiene {len(candidates)} documentos "
            "convertidos: no se rehacen, por si es una unidad desmontada. Si se borró a propósito, escanea con `force`."
        )
        return BrokenOutputs(warnings=[warning])

    resolve, *resolve_others = _resolvers(output_dir, scan_roots, options)
    reconvert: set[str] = set()
    need_ocr: list[str] = []
    for path in candidates:
        markdown, json_path = resolve(path)
        try:
            markdown_size, json_ok = _file_size(markdown), _is_whole_json(json_path)
            if json_ok and (markdown_size or (markdown_size == 0 and _was_written_empty(json_path))):
                continue
            if markdown_size is None and not json_ok and _is_under_another_name(path, resolve_others, scan_roots):
                continue
        except OSError as exc:
            logger.warning("No se pudo comprobar la salida de '%s': %s: %s", path, type(exc).__name__, exc)
            continue
        if not options.use_ocr and (markdown_size or json_ok) and _may_need_ocr(docs_by_path[path]):
            need_ocr.append(path)
        else:
            reconvert.add(path)

    warnings: list[str] = []
    if reconvert:
        warnings.append(f"Documentos sin cambios con la salida perdida o dañada, se convierten de nuevo: {_listed(sorted(reconvert))}.")
    if need_ocr:
        warnings.append(
            "Documentos con media salida perdida o dañada que no se rehacen en un escaneo sin OCR, porque se podría perder el "
            f"texto que ya tenían: {_listed(need_ocr)}. Escanea con OCR para rehacerlos."
        )
    return BrokenOutputs(reconvert, warnings)


def _resolvers(output_dir: Path, scan_roots: Sequence[str], options: ScanOptions) -> list[OutputPathResolver]:
    """La forma de nombrar las salidas de `options` y, detrás, las demás."""
    forms = [(options.root_name_in_output ^ root, options.extension_in_output ^ extension) for root in (False, True) for extension in (False, True)]
    return [OutputPathResolver(output_dir, scan_roots, include_root_name=root, include_extension=extension) for root, extension in forms]


def _is_under_another_name(path: str, resolvers: Iterable[OutputPathResolver], scan_roots: Sequence[str]) -> bool:
    """Si la conversión está, pero con el nombre de otras opciones: no se ha perdido, y cambiarlas ya exige `force`."""
    return any(owns_output(path, resolve(path)[1], scan_roots) for resolve in resolvers)


def _is_missing_or_empty(folder: Path) -> bool:
    try:
        with os.scandir(folder) as items:
            return next(items, None) is None
    except OSError:
        return True


def _file_size(path: Path) -> int | None:
    """Tamaño del fichero; `None` si no existe o no es un fichero normal."""
    try:
        info = os.stat(path)
    except FileNotFoundError, NotADirectoryError:
        return None
    return info.st_size if stat.S_ISREG(info.st_mode) else None


def _is_whole_json(path: Path) -> bool:
    """Si el `.json` existe y acaba como tiene que acabar un objeto. Detecta un fichero vacío, cortado o relleno de ceros sin
    leerlo entero; no, uno dañado por el medio."""
    size = _file_size(path)
    if not size:
        return False
    with path.open("rb") as file:
        file.seek(max(0, size - _JSON_TAIL_BYTES))
        return file.read().rstrip().endswith(b"}")


def _was_written_empty(json_path: Path) -> bool:
    """Si un `.md` vacío es lo que dejó la conversión (un documento sin texto). El `.json` guarda su huella desde 2.17.0; si no
    la tiene, se da por bueno."""
    try:
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    except ValueError:
        return False
    conversion = payload.get("conversion") if isinstance(payload, dict) else None
    sha256 = conversion.get("markdown_sha256") if isinstance(conversion, dict) else None
    return sha256 is None or sha256 == hashlib.sha256(b"").hexdigest()


def _may_need_ocr(doc: DocumentMetadata) -> bool:
    """Los únicos formatos con OCR (`DocumentConverter._needs_ocr`)."""
    return Path(doc.full_path).suffix.lower() == ".pdf" or (doc.mime_type or "").startswith("image/")


def _listed(paths: Sequence[str]) -> str:
    shown = ", ".join(f"'{path}'" for path in paths[:_NAMES_IN_WARNING])
    omitted = len(paths) - _NAMES_IN_WARNING
    return f"{len(paths)} ({shown}{f' y {omitted} más' if omitted > 0 else ''})"
