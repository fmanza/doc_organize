"""
Pasajes citables de un documento convertido (2.17.0, L-27, G62): la unidad que se busca y se cita, con su localizador.

Puro y sin E/S ni Docling: trabaja sobre un `ConversionDocument` ya leído. Aplica las reglas del §8.1 del chat
documental de doc_organize_web que dependen solo del documento, en este orden:

1. **Descripciones automáticas de imagen**: un pasaje `generated` por descripción, con su modelo, antes del texto del
   fragmento. Nunca dentro de un pasaje de texto: en los `.json` anteriores a 2.17.0, donde la descripción también
   está en `text`, se quita de ahí.
2. **Texto repetido**: un texto de más de `repeated_min_chars` caracteres que aparece `repeated_min_count` veces o más
   (marcas de agua, avisos, cabeceras no detectadas) da un solo pasaje `repeated`, en su primera aparición.
3. **Índices**: un fragmento con la etiqueta `document_index` de Docling es `index`. Sin etiquetas (`.json`
   anteriores), un fragmento con 3 o más entradas terminadas en número de página no decreciente (puntos guía,
   tabuladores o espacios) también.
4. **Tablas**: un fragmento de tabla (formato 2: en Markdown con su cabecera) es un pasaje `table` propio; si pasa de
   `max_chars`, se parte por filas repitiendo la cabecera.
5. **Ventanas**: los fragmentos de texto consecutivos de la misma sección se unen hasta `max_chars`; uno más largo se
   parte por párrafos.

La **sección** es la racha de fragmentos con la misma ruta de títulos (unida con « › »); sin títulos, «Inicio del
documento». No se refragmenta más allá de estas reglas, ni se inventan páginas: `page_numbers` es la posición en el
fichero (página del PDF, diapositiva u hoja), nunca el número impreso.

Los `.json` anteriores a 2.17.0 no traen `labels` ni `id`: sus tablas (en tripletas `fila, columna = valor`) salen como
texto y el localizador no lleva identificadores de fragmento. Lo que depende del índice de la web (normalización NFC,
redacción, truncado del documento, generaciones) no está aquí.
"""

import re

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final, Literal

from doc_organize.context.conversion_document import ConversionChunk, ConversionDocument

PassageKind = Literal["text", "table", "generated", "index", "repeated"]
"""Tipo de pasaje: los mismos valores que `SourceKind` de `doc_organize.ai.grounding` (salvo `aggregate`)."""

#: Tope de la ventana en caracteres: 768 tokens × 4 caracteres por token (doc_organize_web, `WINDOW_CHARS`).
DEFAULT_MAX_CHARS: Final = 768 * 4
#: Un texto repetido tiene más de estos caracteres (doc_organize_web, `REPEATED_MIN_CHARS`).
DEFAULT_REPEATED_MIN_CHARS: Final = 30
#: …y aparece al menos estas veces en el documento (doc_organize_web, `REPEATED_MIN_COUNT`).
DEFAULT_REPEATED_MIN_COUNT: Final = 5
#: Sección de los fragmentos sin títulos (portadas).
START_SECTION: Final = "Inicio del documento"
#: Separador de los títulos de una sección.
SECTION_SEPARATOR: Final = " › "

_SPACES: Final = re.compile(r"\s+")
_TOC_LINE: Final = re.compile(r"^\s*(?P<entry>\S.{2,}?)(?:\s*\.{3,}\s*|\t+\s*|\s{3,})(?P<page>\d{1,4})\s*$")
_TABLE_SEPARATOR: Final = re.compile(r"^\s*\|(\s*:?-+:?\s*\|)+\s*$")


@dataclass(frozen=True)
class PassageLocator:
    """Dónde está un pasaje en su documento (§8.1).

    Attributes:
        section (str): Título de la sección (ruta de títulos unida con « › ») o «Inicio del documento».
        ordinal (int): Posición del pasaje en el documento, desde 1.
        page_numbers (tuple[int, ...]): Posición en el fichero (página, diapositiva u hoja), si se conoce.
        chunk_ids (tuple[str, ...]): `id` de los fragmentos de los que sale (vacío en `.json` anteriores a 2.17.0).
        table_ordinal (int | None): En un pasaje de tabla, posición de la tabla en el Markdown del documento.
        sheet (str | None): En un pasaje de tabla de una hoja de cálculo, el nombre de la hoja.
    """

    section: str
    ordinal: int
    page_numbers: tuple[int, ...] = ()
    chunk_ids: tuple[str, ...] = ()
    table_ordinal: int | None = None
    sheet: str | None = None


@dataclass(frozen=True)
class Passage:
    """Unidad que se busca y se cita, con su tipo y su localizador.

    Attributes:
        kind (PassageKind): `text`, `table`, `generated`, `index` o `repeated`.
        text (str): Texto literal del pasaje (de los fragmentos del `.json`, sin normalizar).
        locator (PassageLocator): Sección, ordinal, páginas e identificadores de origen.
        model (str | None): En un pasaje `generated`, el modelo que generó la descripción, si se sabe.

    Example:
        >>> from doc_organize.context.conversion_document import ConversionChunk, ConversionDocument
        >>> document = ConversionDocument(title="a", chunks=(ConversionChunk("Hola.", ("Intro",), id="#/texts/1"),))
        >>> passage = next(iter_passages(document))
        >>> passage.kind, passage.locator.section, passage.locator.chunk_ids
        ('text', 'Intro', ('#/texts/1',))
    """

    kind: PassageKind
    text: str
    locator: PassageLocator
    model: str | None = None

    @property
    def section(self) -> str:
        """Atajo de `locator.section`."""
        return self.locator.section


@dataclass
class _Piece:
    kind: PassageKind
    section: str
    text: str
    pages: tuple[int, ...]
    ids: tuple[str, ...]
    table_ordinal: int | None = None
    sheet: str | None = None
    model: str | None = None
    #: Pieza unitaria (tabla, generada, índice, repetida): no se une con sus vecinas.
    atomic: bool = False


def section_of(headings: tuple[str, ...]) -> str:
    """Sección de un fragmento: sus títulos unidos con « › », o «Inicio del documento» si no tiene."""
    return SECTION_SEPARATOR.join(heading.strip() for heading in headings if heading.strip()) or START_SECTION


def _squash(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def _looks_like_index(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    pages = [int(match.group("page")) for line in lines if (match := _TOC_LINE.match(line))]
    return len(pages) >= 3 and len(pages) >= 0.6 * len(lines) and pages == sorted(pages)


def _is_index(chunk: ConversionChunk, text: str) -> bool:
    if "document_index" in chunk.labels:
        return True
    return not chunk.labels and _looks_like_index(text)


def split_paragraphs(text: str, max_chars: int) -> list[str]:
    """`text` partido por párrafos (y, si un párrafo no cabe, por palabras) en trozos de hasta `max_chars`."""
    parts: list[str] = []
    current = ""
    for raw in re.split(r"\n+", text):
        paragraph = raw.strip()
        if not paragraph:
            continue
        while len(paragraph) > max_chars:
            cut = paragraph.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            if current:
                parts.append(current)
                current = ""
            parts.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if current and len(current) + len(paragraph) + 2 > max_chars:
            parts.append(current)
            current = ""
        current = f"{current}\n\n{paragraph}" if current else paragraph
    if current:
        parts.append(current)
    return parts


def split_table_rows(text: str, max_chars: int) -> list[str]:
    """Tabla en Markdown partida por filas repitiendo la cabecera; `[text]` si cabe o no tiene separador de cabecera.

    El texto anterior a la tabla (su pie) va en la primera parte y el posterior (notas) en la última.
    """
    if len(text) <= max_chars:
        return [text]
    lines = text.split("\n")
    separator = next((index for index, line in enumerate(lines) if _TABLE_SEPARATOR.match(line)), None)
    if separator is None or separator == 0:
        return split_paragraphs(text, max_chars)
    start = separator - 1
    while start > 0 and lines[start - 1].lstrip().startswith("|"):
        start -= 1
    end = separator + 1
    while end < len(lines) and lines[end].lstrip().startswith("|"):
        end += 1
    prefix, header, rows, suffix = lines[:start], lines[start : separator + 1], lines[separator + 1 : end], lines[end:]
    header_size = sum(len(line) + 1 for line in header)
    groups: list[list[str]] = []
    current: list[str] = []
    size = header_size
    for row in rows:
        if current and size + len(row) + 1 > max_chars:
            groups.append(current)
            current, size = [], header_size
        current.append(row)
        size += len(row) + 1
    groups.append(current)
    parts = []
    for index, group in enumerate(groups):
        part = header + group
        if index == 0:
            part = prefix + part
        if index == len(groups) - 1:
            part = part + suffix
        parts.append("\n".join(part).strip("\n"))
    return parts


def _pieces(document: ConversionDocument, repeated_min_chars: int, repeated_min_count: int) -> list[_Piece]:
    """Reglas 1–4, en el orden del documento."""
    cleaned: list[tuple[ConversionChunk, str, list[_Piece]]] = []
    for chunk in document.chunks:
        section = section_of(chunk.headings)
        ids = (chunk.id,) if chunk.id else ()
        text = chunk.text
        generated = []
        for description in chunk.image_descriptions:
            if not description.text.strip():
                continue
            text = text.replace(description.text, " ") if description.text in text else text  # `.json` anteriores
            generated.append(_Piece("generated", section, description.text, chunk.page_numbers, ids, model=description.model, atomic=True))
        text = text.strip() if text != chunk.text else text
        cleaned.append((chunk, text, generated))

    counts = Counter(key for _, text, _ in cleaned if len(key := _squash(text)) > repeated_min_chars)
    repeated = {key for key, count in counts.items() if count >= repeated_min_count}
    seen_repeated: set[str] = set()
    pieces: list[_Piece] = []
    for chunk, text, generated in cleaned:
        pieces.extend(generated)
        if not text.strip():
            continue
        section = section_of(chunk.headings)
        ids = (chunk.id,) if chunk.id else ()
        key = _squash(text)
        if key in repeated:
            if key not in seen_repeated:
                seen_repeated.add(key)
                pieces.append(_Piece("repeated", section, text, chunk.page_numbers, ids, atomic=True))
            continue
        if _is_index(chunk, text):
            pieces.append(_Piece("index", section, text, chunk.page_numbers, ids, atomic=True))
        elif chunk.is_table:
            pieces.append(_Piece("table", section, text, chunk.page_numbers, ids, table_ordinal=chunk.table_ordinal, sheet=chunk.sheet, atomic=True))
        else:
            pieces.append(_Piece("text", section, text, chunk.page_numbers, ids))
    return pieces


def _windows(pieces: list[_Piece], max_chars: int) -> Iterator[_Piece]:
    """Regla 5 (y partición de las tablas largas): une el texto consecutivo de una sección hasta `max_chars`."""
    pending: _Piece | None = None
    for piece in pieces:
        if piece.atomic:
            if pending is not None:
                yield pending
                pending = None
            if piece.kind == "table":
                for part in split_table_rows(piece.text, max_chars):
                    yield _Piece("table", piece.section, part, piece.pages, piece.ids, piece.table_ordinal, piece.sheet, atomic=True)
            elif len(piece.text) > max_chars:
                for part in split_paragraphs(piece.text, max_chars):
                    yield _Piece(piece.kind, piece.section, part, piece.pages, piece.ids, model=piece.model, atomic=True)
            else:
                yield piece
            continue
        for part in split_paragraphs(piece.text, max_chars) if len(piece.text) > max_chars else [piece.text]:
            if pending is not None and pending.section == piece.section and len(pending.text) + len(part) + 2 <= max_chars:
                pending.text = f"{pending.text}\n\n{part}"
                pending.pages = tuple(sorted(set(pending.pages) | set(piece.pages)))
                pending.ids = pending.ids + tuple(chunk_id for chunk_id in piece.ids if chunk_id not in pending.ids)
                continue
            if pending is not None:
                yield pending
            pending = _Piece("text", piece.section, part, piece.pages, piece.ids)
    if pending is not None:
        yield pending


def iter_passages(
    document: ConversionDocument,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    repeated_min_chars: int = DEFAULT_REPEATED_MIN_CHARS,
    repeated_min_count: int = DEFAULT_REPEATED_MIN_COUNT,
) -> Iterator[Passage]:
    """Pasajes de `document` en orden, con su tipo y su localizador (§8.1 del chat documental de doc_organize_web).

    Determinista: el mismo documento y los mismos parámetros dan los mismos pasajes. Es un iterador: quien llama
    puede parar cuando quiera (por ejemplo, al llegar a su tope de texto por documento).

    Args:
        document: El `.json` de conversión leído (`parse_conversion_document`/`read_conversion_document`).
        max_chars: Tope de caracteres de un pasaje (por defecto 768 tokens × 4, el de la web). Las tablas se parten
            por filas y el texto por párrafos para no pasarlo, salvo una fila o una palabra que ya lo pase.
        repeated_min_chars: Un texto repetido tiene más de estos caracteres (por defecto 30).
        repeated_min_count: …y aparece al menos estas veces (por defecto 5).

    Raises:
        ValueError: `max_chars`, `repeated_min_chars` o `repeated_min_count` no son positivos.

    Example:
        >>> from doc_organize.context.conversion_document import ConversionChunk, ConversionDocument, ImageDescription
        >>> document = ConversionDocument(title="informe", chunks=(
        ...     ConversionChunk("Portada", id="#/texts/0"),
        ...     ConversionChunk("Datos del año.", ("1. Resumen",), id="#/texts/2", labels=("text",)),
        ...     ConversionChunk("", ("1. Resumen",), id="#/pictures/0", labels=("picture",),
        ...                     image_descriptions=(ImageDescription("A bar chart.", "SmolVLM"),)),
        ...     ConversionChunk("| Año | Total |\\n| - | - |\\n| 2024 | 7 |", ("1. Resumen",), id="#/tables/0",
        ...                     labels=("table",), page_numbers=(2,), table_ordinal=1),
        ... ))
        >>> [(p.kind, p.section, p.locator.ordinal) for p in iter_passages(document)]
        [('text', 'Inicio del documento', 1), ('text', '1. Resumen', 2), ('generated', '1. Resumen', 3), ('table', '1. Resumen', 4)]
    """
    if max_chars <= 0 or repeated_min_chars <= 0 or repeated_min_count <= 0:
        raise ValueError("max_chars, repeated_min_chars y repeated_min_count deben ser positivos")
    for ordinal, piece in enumerate(_windows(_pieces(document, repeated_min_chars, repeated_min_count), max_chars), start=1):
        yield Passage(
            kind=piece.kind,
            text=piece.text,
            locator=PassageLocator(
                section=piece.section,
                ordinal=ordinal,
                page_numbers=piece.pages,
                chunk_ids=piece.ids,
                table_ordinal=piece.table_ordinal,
                sheet=piece.sheet,
            ),
            model=piece.model,
        )


__all__ = [
    "DEFAULT_MAX_CHARS",
    "DEFAULT_REPEATED_MIN_CHARS",
    "DEFAULT_REPEATED_MIN_COUNT",
    "START_SECTION",
    "Passage",
    "PassageKind",
    "PassageLocator",
    "iter_passages",
    "section_of",
]
