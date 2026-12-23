"""Documentos que irían a la misma salida (3.6.0): quién se la queda y quién queda en error.

La salida de un documento es una función de su nombre, así que `acta.pdf` y `acta.docx` de una misma carpeta van los dos a
`acta.md`: antes, el último en convertirse borraba al otro y los dos constaban como correctos.
"""

import json
import tempfile

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentMetadata, ScanOptions
from doc_organize.projects.layout import OutputPathResolver, relative_source_path

#: Máximo de avisos de salidas compartidas en el evento `SCANNED` (G18).
MAX_COLLISION_WARNINGS = 20

#: Estados de la caché en los que hay una salida escrita.
_WITH_OUTPUT = frozenset({ConversionStatus.SUCCESS, ConversionStatus.OCR_PENDING})


@dataclass(frozen=True)
class OutputCollisions:
    """Reparto de las salidas compartidas.

    Attributes:
        errors (dict[str, str]): Documentos que no se convierten porque su salida es de otro, con el mensaje.
        reconvert (set[str]): Documentos que se quedan una salida que no es suya (o no se sabe de quién): hay que
            convertirlos aunque no hayan cambiado.
        warnings (list[str]): Avisos para el evento `SCANNED`.
    """

    errors: dict[str, str] = field(default_factory=dict)
    reconvert: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


def is_case_sensitive(folder: Path) -> bool:
    """Si `folder` distingue mayúsculas: se prueba en la propia carpeta, porque en Linux puede ser un recurso de red que
    no las distingue. Si no se puede probar, se supone que no (lo que no pierde ningún documento)."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".caso-", suffix=".tmp") as probe:
            path = Path(probe.name)
            return not path.with_name(path.name.upper()).exists()
    except OSError:
        return False


def output_key(path: Path, *, case_sensitive: bool = False) -> str:
    """Clave para comparar dos salidas."""
    return str(path) if case_sensitive else str(path).casefold()


def written_source(json_path: Path) -> tuple[str, str] | None:
    """`(source_path, sha256_hash)` del documento cuya conversión está en `json_path`; `None` si no se puede saber."""
    try:
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    source = payload.get("source_path") if isinstance(payload, dict) else None
    return (source, str(payload.get("sha256_hash") or "")) if isinstance(source, str) and source else None


def _owners(json_path: Path, candidates: Iterable[str], hashes: Mapping[str, str], scan_roots: Sequence[str]) -> list[str]:
    """Los `candidates` que pueden ser el origen de `json_path`: por su ruta y, si hay varios, por su huella."""
    written = written_source(json_path)
    if written is None:
        return []
    source, sha256 = written
    matching = [path for path in candidates if source in (path, relative_source_path(path, scan_roots))]
    return [path for path in matching if hashes.get(path) == sha256] or matching


def owns_output(path: str, json_path: Path, scan_roots: Sequence[str]) -> bool:
    """Si la conversión que hay en `json_path` es la de `path`."""
    return bool(_owners(json_path, [path], {}, scan_roots))


def find_output_collisions(
    documents: Sequence[DocumentMetadata],
    cached_entries: Mapping[str, CacheEntry],
    output_dir: Path,
    scan_roots: Sequence[str],
    options: ScanOptions,
    *,
    preserved: Collection[str] = (),
    case_sensitive: Callable[[Path], bool] = is_case_sensitive,
) -> OutputCollisions:
    """Reparte las salidas a las que van varios documentos, sin escribir nada.

    Se queda la salida quien ya la tiene. Si nadie la tiene, el que menos veces ha fallado y, con empate, el primero por
    ruta: así un fichero dañado no bloquea para siempre al otro. El resto no se convierte.

    Args:
        documents: Los documentos de este escaneo.
        cached_entries: La caché anterior. Las entradas de ficheros que ya no están también cuentan: su salida puede
            seguir en el sitio de otro documento.
        output_dir: Carpeta de las conversiones.
        scan_roots: Carpetas escaneadas.
        options: Opciones del escaneo (las que cambian el nombre de la salida).
        preserved: Documentos de la caché que no se han recorrido pero cuya conversión se conserva (excluidos, o en
            carpetas que no se pudieron leer): nadie puede quitarles la salida.
        case_sensitive: Prueba si una carpeta distingue mayúsculas; solo se usa si dos salidas difieren solo en eso.
    """
    current = {doc.full_path: doc for doc in documents}
    resolve = _resolver(output_dir, scan_roots, options)
    groups: dict[str, dict[str, tuple[Path, Path]]] = {}
    for path in {**current, **dict.fromkeys(cached_entries)}:
        outputs = resolve(path)
        groups.setdefault(output_key(outputs[0]), {})[path] = outputs
    shared = {key: group for key, group in groups.items() if len(group) > 1 and any(path in current for path in group)}
    if any(len({str(markdown) for markdown, _ in group.values()}) > 1 for group in shared.values()) and case_sensitive(output_dir):
        exact: dict[str, dict[str, tuple[Path, Path]]] = {}
        for group in shared.values():
            for path, outputs in group.items():
                exact.setdefault(output_key(outputs[0], case_sensitive=True), {})[path] = outputs
        shared = {key: group for key, group in exact.items() if len(group) > 1 and any(path in current for path in group)}

    collisions = OutputCollisions()
    hashes = {path: entry.sha256_hash for path, entry in cached_entries.items()} | {path: doc.sha256_hash for path, doc in current.items()}
    for _key, group in sorted(shared.items()):
        contenders = sorted(path for path in group if path in current)
        with_output = [path for path in group if path in cached_entries and cached_entries[path].conversion_status in _WITH_OUTPUT]
        # Con una sola conversión hecha no hace falta leer el JSON: es el caso normal desde el segundo escaneo.
        owners = with_output if len(with_output) == 1 else _owners(next(iter(group.values()))[1], sorted(group), hashes, scan_roots)
        kept = next((path for path in sorted(group) if path in preserved and path in (owners or with_output)), None)
        if kept is not None:
            winner = kept
        else:
            candidates = [path for path in owners if path in current and not _failures(cached_entries.get(path))] or contenders
            winner = min(candidates, key=lambda path: (_failures(cached_entries.get(path)), path))
            if winner in with_output and winner not in owners:
                collisions.reconvert.add(winner)
        losers = [path for path in contenders if path != winner]
        if not losers:
            continue
        hint = _hint(winner, losers, output_dir, scan_roots, options)
        winner_name = relative_source_path(winner, scan_roots)
        for path in losers:
            collisions.errors[path] = f"No se convierte porque iría a la misma salida que '{winner_name}'. {hint}"
        collisions.warnings.append(
            f"Varios documentos van a la misma salida '{group[winner][0]}': {', '.join(sorted([winner, *losers]))}. Solo se convierte '{winner}'. {hint}"
        )
    omitted = len(collisions.warnings) - MAX_COLLISION_WARNINGS
    if omitted > 0:
        collisions.warnings[MAX_COLLISION_WARNINGS:] = [f"… y {omitted} salidas más compartidas entre documentos."]
    return collisions


def delete_outputs(
    orphaned_paths: Collection[str],
    renamed_paths: Collection[str],
    output_dir: Path,
    scan_roots: Sequence[str],
    options: ScanOptions,
    kept_paths: Iterable[str],
    remove: Callable[[Path, Path], None],
) -> None:
    """Borra las salidas que un escaneo con `force` deja sin dueño, sin tocar las de los documentos que siguen.

    Args:
        orphaned_paths: Documentos que ya no están: se borra su salida.
        renamed_paths: Documentos de la caché cuya salida puede tener el nombre de la otra forma de
            `extension_in_output` (se cambió la opción): se borra si la escribió ese mismo documento.
        output_dir: Carpeta de las conversiones.
        scan_roots: Carpetas escaneadas.
        options: Opciones del escaneo.
        kept_paths: Documentos que siguen: su salida no se borra aunque la comparta uno que ya no está.
        remove: Borra un `.md`, su `.json` y sus imágenes.
    """
    resolve = _resolver(output_dir, scan_roots, options)
    resolve_other = _resolver(output_dir, scan_roots, options.model_copy(update={"extension_in_output": not options.extension_in_output}))
    protected = {output_key(resolve(path)[0]) for path in kept_paths}
    for path in sorted(orphaned_paths):
        markdown_path, json_path = resolve(path)
        if output_key(markdown_path) not in protected:
            remove(markdown_path, json_path)
    for path in sorted(renamed_paths):
        markdown_path, json_path = resolve_other(path)
        if output_key(markdown_path) not in protected and json_path.is_file() and owns_output(path, json_path, scan_roots):
            remove(markdown_path, json_path)


def _resolver(output_dir: Path, scan_roots: Sequence[str], options: ScanOptions) -> OutputPathResolver:
    return OutputPathResolver(output_dir, scan_roots, include_root_name=options.root_name_in_output, include_extension=options.extension_in_output)


def _failures(entry: CacheEntry | None) -> int:
    return entry.error_retry_count if entry is not None and entry.conversion_status is ConversionStatus.ERROR else 0


def _hint(winner: str, losers: Sequence[str], output_dir: Path, scan_roots: Sequence[str], options: ScanOptions) -> str:
    """Cómo separar esas salidas: la opción que lo consigue o, si ninguna, cambiar un nombre."""
    paths = [winner, *losers]
    for change, advice in (
        ({"extension_in_output": True}, "Activa `extension_in_output` para que cada uno conserve su extensión en la salida."),
        ({"root_name_in_output": True}, "Activa `root_name_in_output` para separar las carpetas escaneadas."),
        (
            {"extension_in_output": True, "root_name_in_output": True},
            "Activa `extension_in_output` y `root_name_in_output` para separarlos.",
        ),
    ):
        resolve = _resolver(output_dir, scan_roots, options.model_copy(update=change))
        if len({output_key(resolve(path)[0]) for path in paths}) == len(paths):
            return advice
    return "Cambia el nombre de uno de ellos."
