"""
Marcas de versión en el nombre de un fichero (4.0.0): el reconocedor común del contexto y de la deduplicación.

Hay dos lecturas, porque no sirven para lo mismo:

- `parse_version`: solo un número **explícito** (`v1.2`, `rev 3`, `ed. 2`). La usa `context.versions`, donde las versiones
  antiguas pueden quedar fuera del contexto.
- `read_version_name`: además, las palabras `final`, `borrador` y `draft`, y las copias que deja el explorador de ficheros
  (`- copia`, `(1)`). La usa `dedup`, que solo compara ficheros de la misma carpeta.

Vive aquí para que `dedup` y `context` puedan usarlo sin importarse entre sí.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from pathlib import PurePosixPath

from doc_organize.utils.folding import fold

#: Marcador de versión: la palabra (`v`, `ver`, `version`, `versión`, `rev`, `revision`, `revisión`, `ed`, `edicion`,
#: `edición`), pegada al número o con un punto y/o un espacio (`v1.2`, `ver 3`, `ed. 2`; no `ED_2`), seguida del
#: número (`1`, `1.2`, `1.2.3`), y separada del resto del nombre por un separador o el principio/fin del nombre.
_MARKER = re.compile(
    r"(?:^|(?<=[\s_\-.()\[\]]))"
    r"(?P<word>v|ver|version|versi[oó]n|rev|revision|revisi[oó]n|ed|edicion|edici[oó]n)"
    r"\.?\s?(?P<number>\d+(?:[.,]\d+){0,3})"
    r"(?=$|[\s_\-()\[\]]|\.(?!\d))",
    re.IGNORECASE,
)
_YEAR = range(1900, 2101)

#: Al final del nombre: `- copia`, `_copia` y `(1)`. Con más de dos cifras no es una copia (`(2024)` es un año).
_COPY = re.compile(r"(?:[\s_\-]+copia|\s*\((?P<number>\d{1,2})\))$", re.IGNORECASE)
#: Al final del nombre, siempre detrás de un separador: `semifinal` no lleva marca.
_STATE = re.compile(r"[\s_\-.(\[]+(?:final|borrador|draft)[)\]]?$", re.IGNORECASE)
_SEPARATORS = " \t_-."


@dataclass(frozen=True)
class VersionName:
    """Lo que dice el nombre de un fichero sobre su versión.

    Attributes:
        base (str): El nombre sin extensión ni marcas, en minúsculas. No se tocan acentos, símbolos ni separadores: dos
            ficheros con la misma base solo se diferencian en la marca.
        numbers (tuple[int, ...] | None): La versión como números, comparable entre ficheros (`v1.2` y `v1.2.0` dan lo
            mismo); `None` si no lleva un número explícito.
        marked (bool): Lleva alguna marca (número, palabra o copia).
        numbered_copy (bool): Lleva `(1)`, `(2)`... Por sí solo no basta: `foto (1)` y `foto (2)` pueden ser dos fotos.

    Example:
        >>> read_version_name("Manual_v2_final.docx")
        VersionName(base='manual', numbers=(2,), marked=True, numbered_copy=False)
    """

    base: str
    numbers: tuple[int, ...] | None = None
    marked: bool = False
    numbered_copy: bool = False


def parse_version(file_name: str) -> tuple[str, tuple[int, ...], str] | None:
    """El nombre sin el marcador de versión (normalizado), la versión como números y como texto; `None` si el nombre no
    lleva un marcador explícito (o lleva más de uno, o el número parece un año).

    Example:
        >>> parse_version("Manual_Calidad_v1.2.docx")
        ('manual calidad', (1, 2), '1.2')
        >>> parse_version("ISO_9001_v2015.pdf") is None, parse_version("Acta_2023.docx") is None
        (True, True)
    """
    stem = PurePosixPath(file_name.replace("\\", "/")).stem
    found = _find_marker(stem)
    if found is None:
        return None
    match, numbers, text = found
    base = fold(stem[: match.start()] + " " + stem[match.end() :])
    if not base:
        return None
    return base, numbers, text


def read_version_name(file_name: str) -> VersionName:
    """Las marcas de versión, de estado y de copia de `file_name`.

    Args:
        file_name: Nombre del fichero con su extensión (sin carpeta).

    Returns:
        El nombre sin marcas y lo que decían. Un nombre que solo es una marca (`final.docx`) se deja como está.

    Example:
        >>> read_version_name("informe - copia (2).docx")
        VersionName(base='informe', numbers=None, marked=True, numbered_copy=True)
        >>> read_version_name("Acta (2024).docx").marked
        False
    """
    original = PurePosixPath(file_name).stem
    stem = original
    numbered_copy = False
    while (copy := _COPY.search(stem)) is not None and copy.start() > 0:
        numbered_copy = numbered_copy or copy.group("number") is not None
        stem = stem[: copy.start()]
    numbers = None
    found = _find_marker(stem)
    if found is not None:
        match, parsed, _ = found
        rest = _without(stem, match)
        if rest:
            stem, numbers = rest, comparable_version(parsed)
    while (state := _STATE.search(stem)) is not None and state.start() > 0:
        stem = stem[: state.start()]
    marked = stem != original
    base = stem.rstrip(_SEPARATORS) if marked else stem
    if not base:
        return VersionName(base=original.casefold())
    return VersionName(base=base.casefold(), numbers=numbers, marked=marked, numbered_copy=numbered_copy)


def comparable_version(numbers: tuple[int, ...]) -> tuple[int, ...]:
    """`(1, 2)` y `(1, 2, 0)` son la misma versión.

    Example:
        >>> comparable_version((1, 2, 0))
        (1, 2)
    """
    trimmed = list(numbers)
    while len(trimmed) > 1 and trimmed[-1] == 0:
        trimmed.pop()
    return tuple(trimmed)


def _find_marker(stem: str) -> tuple[re.Match[str], tuple[int, ...], str] | None:
    """El único marcador numérico de `stem`; `None` si no hay, si hay más de uno o si el número parece un año."""
    matches = list(_MARKER.finditer(stem))
    if len(matches) != 1:
        return None
    text = matches[0].group("number").replace(",", ".")
    numbers = tuple(int(part) for part in text.split("."))
    if len(numbers) == 1 and numbers[0] in _YEAR:
        return None
    return matches[0], numbers, text


def _without(stem: str, match: re.Match[str]) -> str:
    """`stem` sin el marcador ni los paréntesis que lo rodean. En medio del nombre queda el separador de delante:
    `manual_v2_calidad` da `manual_calidad`."""
    before, after = stem[: match.start()], stem[match.end() :]
    if before[-1:] in ("(", "[") and after[:1] in (")", "]"):
        before, after = before[:-1], after[1:]
    head, tail = before.rstrip(_SEPARATORS), after.lstrip(_SEPARATORS)
    if not head or not tail:
        return head or tail
    return head + before[len(head) :] + tail


__all__ = ["VersionName", "comparable_version", "parse_version", "read_version_name"]
