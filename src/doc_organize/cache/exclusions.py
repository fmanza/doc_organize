"""
Exclusiones de un escaneo aplicadas a la caché (3.2.0, G47): qué entradas cubren las rutas excluidas y los patrones.

Durante el recorrido lo decide `EntryFilter` (en `scanner/`), que es interno y que `cache/` no puede importar (los dos
paquetes están al mismo nivel). `CacheExclusions.covers` sigue exactamente el criterio de
`EntryFilter.covers_cached` (lo comprueba un test con la misma batería de casos), y `CacheManager` lo usa para filtrar y
borrar entradas sin leer la caché entera.
"""

import os
import re

from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import translate
from functools import cached_property
from pathlib import Path
from typing import Self

from doc_organize.core.models import MAX_IGNORE_PATTERN_LENGTH


def _resolve_exclusion(path: str | Path) -> Path:
    """Como `resolve_exclusion` del escaneo (G41): se resuelve la carpeta padre y se conserva el último tramo.

    Así una exclusión que es un enlace o una *junction* se compara con la entrada del enlace, no con su destino.
    """
    candidate = Path(path).expanduser()
    if not candidate.name:
        return candidate.resolve()
    return candidate.parent.resolve() / candidate.name


def _values[T](values: Iterable[T], name: str) -> list[T]:
    """`values` como lista; una cadena suelta es un error (iterarla daría sus caracteres)."""
    if isinstance(values, str | bytes):
        raise TypeError(f"{name} es una colección (lista, tupla…), no una cadena suelta")
    return list(values)


def _check_patterns(patterns: list[str]) -> list[str]:
    """Las mismas reglas que `ScanOptions.ignore_patterns`."""
    for pattern in patterns:
        if not pattern.strip():
            raise ValueError("ignore_patterns no admite patrones vacíos")
        if "/" in pattern or "\\" in pattern:
            raise ValueError(f"ignore_patterns son patrones de nombre, sin separadores: {pattern!r}")
        if len(pattern) > MAX_IGNORE_PATTERN_LENGTH:
            raise ValueError(f"ignore_patterns admite hasta {MAX_IGNORE_PATTERN_LENGTH} caracteres: {pattern!r}")
    return patterns


@dataclass(frozen=True)
class CacheExclusions:
    """Rutas excluidas y patrones de nombre de un escaneo, para aplicarlos a las entradas de la caché (3.2.0, G47).

    Una entrada queda **cubierta** si su ruta es una de las excluidas o cuelga de una, o si algún tramo de la ruta por
    debajo de la carpeta escaneada que la contiene encaja con un patrón. Es el criterio de las exclusiones de
    `ScanOptions` (`exclude_paths` e `ignore_patterns`) en el recorrido: las rutas se comparan con `os.path.normcase` y
    los patrones son `fnmatch` sobre el nombre en minúsculas, igual en cualquier sistema.

    Créalas con `build`, que resuelve y valida como el escaneo. Los campos ya van normalizados: construirlas a mano
    sirve para rutas que ya son absolutas y resueltas (las de la caché lo son).

    Attributes:
        roots (tuple[str, ...]): Carpetas escaneadas, resueltas. Solo hacen falta para los patrones: se aplican a los
            tramos por debajo de la primera de ellas, en este orden, que contiene la ruta.
        paths (tuple[str, ...]): Rutas excluidas (carpeta o fichero), resueltas como en el escaneo.
        patterns (tuple[str, ...]): Patrones `fnmatch` de nombre, en minúsculas (`*.tmp`, `borrador*`).

    Example:
        >>> exclusions = CacheExclusions(roots=("/datos",), paths=("/datos/borradores",), patterns=("*.tmp",))
        >>> exclusions.covers("/datos/borradores/acta.pdf"), exclusions.covers("/datos/2024/copia.TMP")
        (True, True)
        >>> exclusions.covers("/datos/2024/acta.pdf"), exclusions.covers("/datos/borradores-2024/acta.pdf")
        (False, False)
    """

    roots: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()

    @classmethod
    def build(
        cls,
        *,
        roots: Iterable[str | Path] = (),
        exclude_paths: Iterable[str | Path] = (),
        ignore_patterns: Iterable[str] = (),
    ) -> Self:
        """Exclusiones a partir de lo mismo que recibe el escaneo: carpetas, `exclude_paths` e `ignore_patterns`.

        Las carpetas se resuelven (`expanduser` y `resolve`, como hace el escaneo con las que recorre). Cada ruta
        excluida se resuelve como en el recorrido: la carpeta padre resuelta y el último tramo tal cual. Los patrones
        pasan a minúsculas. Se quitan los repetidos, conservando el orden.

        Args:
            roots: Carpetas escaneadas. Sin ellas, los patrones no cubren nada.
            exclude_paths: Rutas excluidas (`ScanOptions.exclude_paths`).
            ignore_patterns: Patrones de nombre (`ScanOptions.ignore_patterns`).

        Returns:
            Las exclusiones, listas para `covers` y para los métodos de `CacheManager`.

        Raises:
            ValueError: Una ruta vacía, o un patrón vacío, con separadores o de más de `MAX_IGNORE_PATTERN_LENGTH`
                caracteres (las reglas de `ScanOptions`).
            TypeError: Alguno de los argumentos es una cadena suelta en vez de una colección.

        Example:
            >>> exclusions = CacheExclusions.build(ignore_patterns=["*.TMP", "~$*"])
            >>> exclusions.patterns, exclusions.empty
            (('*.tmp', '~$*'), False)
        """
        paths = _values(exclude_paths, "exclude_paths")
        if any(not str(path).strip() for path in paths):
            raise ValueError("exclude_paths no admite rutas vacías")
        patterns = _check_patterns(_values(ignore_patterns, "ignore_patterns"))
        return cls(
            roots=tuple(dict.fromkeys(str(Path(root).expanduser().resolve()) for root in _values(roots, "roots"))),
            paths=tuple(dict.fromkeys(os.path.normcase(str(_resolve_exclusion(path))) for path in paths)),
            patterns=tuple(dict.fromkeys(pattern.lower() for pattern in patterns)),
        )

    @property
    def empty(self) -> bool:
        """Si no hay ninguna ruta excluida ni ningún patrón: entonces no cubre nada."""
        return not self.paths and not self.patterns

    @cached_property
    def _path_keys(self) -> tuple[frozenset[str], frozenset[str], int]:
        """Las rutas excluidas como claves exactas y, sin separador final, como carpetas de lo que cuelga de ellas; y la
        longitud de la más corta de estas."""
        keys = frozenset(os.path.normcase(path) for path in self.paths)
        parents = frozenset(key.rstrip(os.sep) for key in keys)
        return keys, parents, min((len(parent) for parent in parents), default=0)

    def _excluded_path(self, key: str) -> bool:
        """Si `key` es una ruta excluida o cuelga de una: una consulta por carpeta antecesora, haya las rutas que haya."""
        exact, parents, shortest = self._path_keys
        if not exact:
            return False
        if key in exact:
            return True
        index = key.find(os.sep, shortest)  # ninguna carpeta excluida es más corta: sus antecesoras no hace falta mirarlas
        while index != -1:
            if key[:index] in parents:  # `key` empieza por `carpeta + os.sep`
                return True
            index = key.find(os.sep, index + 1)
        return False

    @cached_property
    def _root_prefixes(self) -> tuple[str, ...]:
        return tuple(os.path.normcase(root).rstrip(os.sep) + os.sep for root in self.roots)

    @cached_property
    def _regex(self) -> re.Pattern[str] | None:
        # Una sola expresión para todos los patrones, como `EntryFilter`: una comparación por tramo.
        return re.compile("|".join(translate(pattern.lower()) for pattern in self.patterns)) if self.patterns else None

    def covers(self, file_path: str) -> bool:
        """Si la entrada de la caché con esta ruta (absoluta y resuelta, como las guarda el escaneo) queda excluida.

        Args:
            file_path: Ruta de la entrada (`CacheEntry.file_path`).

        Returns:
            `True` si es una ruta excluida o cuelga de una, o si un tramo por debajo de su carpeta escaneada encaja con
            un patrón.
        """
        key = os.path.normcase(file_path)
        if self._excluded_path(key):
            return True
        regex = self._regex
        if regex is None:
            return False
        for prefix in self._root_prefixes:
            if key.startswith(prefix):
                return any(regex.match(part.lower()) for part in key[len(prefix) :].split(os.sep) if part)
        return False


__all__ = ["CacheExclusions"]
