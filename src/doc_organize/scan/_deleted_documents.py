"""Documentos de la caché que ya no están en disco (3.7.0): cuáles se dan por borrados y cuándo no se puede saber.

Una unidad de red caída deja carpetas que existen, se leen sin error y están vacías: ante la duda, no se ha borrado nada.
"""

import os

from collections.abc import Collection, Sequence

from doc_organize.core.exceptions import InvalidPathError
from doc_organize.scan._support import _is_under_any


def _has_content(folder: str) -> bool:
    """Si `folder` se puede listar y tiene algo."""
    try:
        with os.scandir(folder) as entries:
            return any(True for _ in entries)
    except OSError:
        return False


def _is_gone(path: str) -> bool:
    """Si `path` no existe. Un error distinto (permisos, red) no lo demuestra."""
    try:
        os.lstat(path)
    except FileNotFoundError, NotADirectoryError:
        return True
    except OSError:
        return False
    return False


def _looks_unmounted(root: str, current_paths: Collection[str]) -> bool:
    """Si `root` no dio ningún documento en el recorrido, o ya no se puede leer: la unidad pudo caerse a mitad."""
    return not any(_is_under_any(path, [root]) for path in current_paths) or not _has_content(root)


def find_deleted(
    missing_paths: Collection[str], roots: Sequence[str], current_paths: Collection[str], *, allow_empty_roots: bool = False
) -> tuple[set[str], list[str]]:
    """Separa, de lo que falta en el recorrido, lo que de verdad se ha borrado.

    Un documento puede faltar sin haberse borrado: por ejemplo, un vídeo si esta vez no se incluye audio y vídeo. Por eso
    se comprueba cada uno.

    Args:
        missing_paths: Documentos de la caché que el recorrido no ha dado, sin los excluidos ni los que no se pudieron leer.
        roots: Carpetas escaneadas, resueltas. Lo que no cuelga de ninguna no se toca.
        current_paths: Documentos que sí ha dado el recorrido.
        allow_empty_roots: `ScanOptions.allow_empty_roots`.

    Returns:
        `(borrados, avisos)`: los avisos son de las carpetas de las que no se puede saber.
    """
    deleted: set[str] = set()
    warnings: list[str] = []
    for root in roots:
        missing = [path for path in missing_paths if _is_under_any(path, [root])]
        gone = {path for path in missing if _is_gone(path)}
        # Después de mirar los ficheros: si la unidad se cae mientras tanto, parecerían borrados.
        if gone and not allow_empty_roots and _looks_unmounted(root, current_paths):
            warnings.append(
                f"La carpeta '{root}' aparece sin documentos y la caché tiene {len(gone)} suyos: no se marcan como borrados, porque puede ser "
                "una unidad desmontada. Si la has vaciado a propósito, escanea con `allow_empty_roots`."
            )
            continue
        deleted |= gone
    return deleted, warnings


def refuse_unmounted_roots(roots: Sequence[str], current_paths: Collection[str], missing_paths: Collection[str]) -> None:
    """Para un escaneo con `force` si una carpeta parece desmontada (3.5.3): borraría sus conversiones.

    Args:
        roots: Carpetas escaneadas, resueltas.
        current_paths: Documentos que ha dado el recorrido.
        missing_paths: Documentos de la caché que no ha dado, sin los excluidos ni los que no se pudieron leer.

    Raises:
        InvalidPathError: Alguna está así; no se ha borrado nada.
    """
    for root in roots:
        lost = sum(1 for path in missing_paths if _is_under_any(path, [root]))
        if lost and _looks_unmounted(root, current_paths):
            raise InvalidPathError(
                f"La carpeta '{root}' aparece sin documentos y la caché tiene {lost} suyos: no se fuerza el escaneo, porque borraría "
                "sus conversiones. Comprueba que la unidad está montada; si la has vaciado a propósito, escanea con `allow_empty_roots`."
            )


__all__ = ["find_deleted", "refuse_unmounted_roots"]
