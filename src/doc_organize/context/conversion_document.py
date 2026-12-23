"""
El `.json` de conversión de un documento, completo (2.0.0, G2): título, fragmentos con su ruta de títulos y la huella
del original.

`read_conversion_json` (1.x) devuelve solo el texto unido y el título: es lo que necesitan las reglas. El extracto que se
envía a la IA (`build_document_excerpt`) necesita además los títulos de sección de cada fragmento (`headings`, que el
conversor guarda y hasta 1.7 se descartaban).

Desde 2.17.0 (formato 2, L-23/L-24) se leen también la identidad y el tipo de cada fragmento, sus páginas, pies, tablas
y descripciones automáticas de imagen, y el bloque `conversion`. Los `.json` anteriores se siguen leyendo: lo que no
traen queda en `None` o vacío, nunca se inventa.
"""

import asyncio
import json

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

_EMPTY: Mapping[str, Any] = MappingProxyType({})


@dataclass(frozen=True)
class ImageDescription:
    """Descripción automática de una imagen (no es texto del documento, G57).

    Attributes:
        text (str): Lo que generó el modelo.
        model (str | None): Modelo que la generó, si se sabe (los `.json` anteriores a 2.17.0 no lo dicen).
        picture (str | None): `self_ref` de la imagen en el documento de Docling, si se sabe.
    """

    text: str
    model: str | None = None
    picture: str | None = None


@dataclass(frozen=True)
class ConversionChunk:
    """Un fragmento del documento: su texto y la ruta de títulos de sección en la que está.

    Desde 2.17.0 lleva también lo que da el formato 2 (en un `.json` anterior, `None` o vacío).

    Attributes:
        text (str): Texto del fragmento. Las tablas, en Markdown con su cabecera (formato 2); nunca descripciones
            automáticas (formato 2).
        headings (tuple[str, ...]): Ruta de títulos de sección.
        id (str | None): Identificador estable dentro de la conversión (el `self_ref` de Docling de su primer
            elemento; `<ref>:<n>` en las partes de una tabla partida).
        labels (tuple[str, ...]): Etiquetas de Docling de sus elementos (`text`, `paragraph`, `table`, `list_item`,
            `picture`, `formula`, `caption`, `document_index`…).
        page_numbers (tuple[int, ...]): Posición en el fichero (página del PDF, diapositiva u hoja), desde 1.
        captions (tuple[str, ...]): Pies de tabla o figura.
        image_descriptions (tuple[ImageDescription, ...]): Descripciones automáticas de sus imágenes.
        table_ordinal (int | None): Si es una tabla, su posición (desde 1) entre las tablas del Markdown del documento.
        sheet (str | None): Nombre de la hoja de cálculo, si es una tabla de una hoja.

    Example:
        >>> chunk = ConversionChunk("| Año | Total |\\n| - | - |\\n| 2024 | 7 |", ("Resumen",), id="#/tables/0", labels=("table",))
        >>> chunk.is_table
        True
    """

    text: str
    headings: tuple[str, ...] = ()
    id: str | None = None
    labels: tuple[str, ...] = ()
    page_numbers: tuple[int, ...] = ()
    captions: tuple[str, ...] = ()
    image_descriptions: tuple[ImageDescription, ...] = ()
    table_ordinal: int | None = None
    sheet: str | None = None

    @property
    def is_table(self) -> bool:
        """Si el fragmento es una tabla (etiqueta `table` o posición de tabla)."""
        return "table" in self.labels or self.table_ordinal is not None


@dataclass(frozen=True)
class PageInventory:
    """Páginas de un PDF o imagen según la conversión (L-23, G53): con texto nativo, con OCR y sin texto.

    Attributes:
        total (int): Páginas del fichero.
        native_text (tuple[int, ...]): Con capa de texto.
        ocr (tuple[int, ...]): Con texto obtenido por OCR.
        without_text (tuple[int, ...]): Sin capa de texto ni texto de OCR.
        unknown (tuple[int, ...]): Sin notas de calidad en la conversión (no se procesaron).
    """

    total: int
    native_text: tuple[int, ...] = ()
    ocr: tuple[int, ...] = ()
    without_text: tuple[int, ...] = ()
    unknown: tuple[int, ...] = ()

    @property
    def complete(self) -> bool:
        """Si todas las páginas tienen texto (nativo u OCR)."""
        return len(self.native_text) + len(self.ocr) == self.total and not self.without_text and not self.unknown


@dataclass(frozen=True)
class ConversionInfo:
    """Bloque `conversion` del `.json` (formato 2, L-23): cómo y con qué se convirtió el documento.

    Attributes:
        format_version (int | None): Versión del formato del `.json` (2 en 2.17.0).
        doc_organize (str | None): Versión de doc_organize que lo escribió.
        docling (str | None): Versión de Docling.
        converted_at (str | None): Fecha y hora de la conversión, UTC ISO 8601.
        markdown_sha256 (str | None): Huella del Markdown hermano tal como se escribió.
        pages (PageInventory | None): Inventario de páginas (solo PDF e imágenes).
        options (Mapping[str, Any]): Opciones efectivas (`ocr`, `picture_description`, `extract_images`,
            `table_mode` y, desde 3.3.0, `page_markers` e `images_scale`), de solo lectura.
        confidence (Mapping[str, Any] | None): Notas de calidad de Docling (global y `pages`), de solo lectura;
            `None` fuera de PDF e imágenes.
        status (str | None): `"success"` o `"partial_success"` si faltan páginas o hubo errores (3.6.0; `None` antes).
        errors (tuple[str, ...]): Los errores que anotó Docling (3.6.0), sin rutas.
    """

    format_version: int | None = None
    doc_organize: str | None = None
    docling: str | None = None
    converted_at: str | None = None
    markdown_sha256: str | None = None
    pages: PageInventory | None = None
    options: Mapping[str, Any] = field(default=_EMPTY)
    confidence: Mapping[str, Any] | None = None
    status: str | None = None
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConversionDocument:
    """Lo que el conversor dejó en el `.json` de un documento.

    Attributes:
        title (str | None): Título del documento, si lo dio el conversor (el nombre del fichero; ver
            `document_title`).
        chunks (tuple[ConversionChunk, ...]): Fragmentos en el orden del documento.
        source_sha256 (str | None): Huella del original al convertirlo (`sha256_hash`), si está.
        document_title (str | None): Título que da el propio documento (su primer título o encabezado), formato 2.
        conversion (ConversionInfo | None): Bloque `conversion`, si el `.json` es del formato 2 o posterior.
    """

    title: str | None
    chunks: tuple[ConversionChunk, ...]
    source_sha256: str | None = None
    document_title: str | None = None
    conversion: ConversionInfo | None = None

    @property
    def text(self) -> str:
        """El texto de todos los fragmentos unido por espacios (lo mismo que `read_conversion_json`)."""
        return " ".join(chunk.text for chunk in self.chunks)

    @property
    def format_version(self) -> int | None:
        """Versión del formato del `.json`; `None` en los anteriores a 2.17.0 (formato 1)."""
        return self.conversion.format_version if self.conversion is not None else None


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _strings(value: Any) -> tuple[str, ...]:
    return tuple(str(item) for item in value if item) if isinstance(value, list) else ()


def _pages(value: Any) -> tuple[int, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(sorted({item for item in value if isinstance(item, int) and not isinstance(item, bool) and item > 0}))


def _image_descriptions(chunk: Mapping[str, Any]) -> tuple[ImageDescription, ...]:
    """Las del formato 2 (`image_description_details`, con modelo) o, si no están, las cadenas de `image_descriptions`."""
    details = chunk.get("image_description_details")
    if isinstance(details, list) and details:
        found = [
            ImageDescription(text=detail["text"], model=_str_or_none(detail.get("model")), picture=_str_or_none(detail.get("picture")))
            for detail in details
            if isinstance(detail, dict) and isinstance(detail.get("text"), str) and detail["text"]
        ]
        if found:
            return tuple(found)
    return tuple(ImageDescription(text=text) for text in _strings(chunk.get("image_descriptions")))


def chunk_text(raw: Mapping[str, Any]) -> str:
    """El texto de un fragmento del `.json` (vacío si falta o es nulo)."""
    text = raw.get("text")
    return "" if text is None else str(text)


def _chunk(raw: Mapping[str, Any]) -> ConversionChunk:
    return ConversionChunk(
        text=chunk_text(raw),
        headings=_strings(raw.get("headings")),
        id=_str_or_none(raw.get("id")),
        labels=_strings(raw.get("labels")),
        page_numbers=_pages(raw.get("page_numbers")),
        captions=_strings(raw.get("captions")),
        image_descriptions=_image_descriptions(raw),
        table_ordinal=_int_or_none(raw.get("table_ordinal")),
        sheet=_str_or_none(raw.get("sheet")),
    )


def _inventory(raw: Any) -> PageInventory | None:
    if not isinstance(raw, dict) or _int_or_none(raw.get("total")) is None:
        return None
    return PageInventory(
        total=int(raw["total"]),
        native_text=_pages(raw.get("native_text")),
        ocr=_pages(raw.get("ocr")),
        without_text=_pages(raw.get("without_text")),
        unknown=_pages(raw.get("unknown")),
    )


def _conversion(raw: Any) -> ConversionInfo | None:
    if not isinstance(raw, dict):
        return None
    options = raw.get("options")
    confidence = raw.get("confidence")
    return ConversionInfo(
        format_version=_int_or_none(raw.get("format_version")),
        doc_organize=_str_or_none(raw.get("doc_organize")),
        docling=_str_or_none(raw.get("docling")),
        converted_at=_str_or_none(raw.get("converted_at")),
        markdown_sha256=_str_or_none(raw.get("markdown_sha256")),
        pages=_inventory(raw.get("pages")),
        options=MappingProxyType(dict(options)) if isinstance(options, dict) else _EMPTY,
        confidence=MappingProxyType(dict(confidence)) if isinstance(confidence, dict) else None,
        status=_str_or_none(raw.get("status")),
        errors=tuple(str(error["message"]) for error in raw.get("errors") or [] if isinstance(error, dict) and isinstance(error.get("message"), str))
        if isinstance(raw.get("errors"), list)
        else (),
    )


def parse_conversion_document(payload: Any) -> ConversionDocument | None:
    """`ConversionDocument` a partir del JSON ya leído; `None` si no es un objeto o su `chunks` no es una lista.

    Lee el formato 2 (2.17.0) y los anteriores: lo que un `.json` no trae queda en `None` o vacío.

    Example:
        >>> document = parse_conversion_document({"title": "Plan", "chunks": [{"text": "Hola", "headings": ["1. Objeto"]}, "suelto"]})
        >>> document.text, document.chunks[0].headings, document.format_version
        ('Hola suelto', ('1. Objeto',), None)
    """
    if not isinstance(payload, dict) or not isinstance(raw_chunks := payload.get("chunks", []), list):
        return None
    chunks = []
    for chunk in raw_chunks:
        if isinstance(chunk, dict):
            chunks.append(_chunk(chunk))
        elif chunk is not None:
            chunks.append(ConversionChunk(text=str(chunk)))
    title = payload.get("title")
    sha = payload.get("sha256_hash")
    conversion = _conversion(payload.get("conversion"))
    raw_conversion = payload.get("conversion")
    document_title = _str_or_none(raw_conversion.get("document_title")) if isinstance(raw_conversion, dict) else None
    return ConversionDocument(
        title=title if isinstance(title, str) else None,
        chunks=tuple(chunks),
        source_sha256=sha if isinstance(sha, str) else None,
        document_title=document_title,
        conversion=conversion,
    )


async def read_conversion_document(json_path: str) -> ConversionDocument | None:
    """Lee el `.json` de conversión de `json_path`; `None` si no existe, no se puede leer o está dañado: no es UTF-8 o
    JSON válido, no es un objeto o su `chunks` no es una lista (4.1.0)."""
    document = None
    try:
        raw = await asyncio.to_thread(Path(json_path).read_text, encoding="utf-8")
        document = parse_conversion_document(json.loads(raw))
    except OSError:
        logger.warning("No se pudo leer el .json de conversión: %s", json_path)
        return None
    except ValueError, RecursionError:  # JSON o UTF-8 no válidos
        pass
    if document is None:
        logger.warning("El .json de conversión no es válido: %s", json_path)
    return document


__all__ = [
    "ConversionChunk",
    "ConversionDocument",
    "ConversionInfo",
    "ImageDescription",
    "PageInventory",
    "parse_conversion_document",
    "read_conversion_document",
]
