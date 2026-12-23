"""
Formato del `.json` de conversión, versión 2 (2.17.0, L-23…L-26): fragmentos con identidad, tablas en Markdown,
descripciones automáticas de imagen separadas del texto y bloque `conversion` con la versión, las opciones, la calidad
y el inventario de páginas.

Módulo interno del conversor: depende de Docling. Lo que lee el `.json` sin Docling está en
`doc_organize.context.conversion_document` y `doc_organize.context.passages`.
"""

import copy
import hashlib
import math
import re

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from pathlib import Path
from typing import Any, Final, override

from docling.datamodel.base_models import InputFormat
from docling_core.transforms.chunker.hierarchical_chunker import ChunkingDocSerializer
from docling_core.transforms.serializer.base import BaseDocSerializer, BaseSerializerProvider, BaseTableSerializer, SerializationResult
from docling_core.transforms.serializer.common import create_ser_result
from docling_core.transforms.serializer.markdown import (
    MarkdownAnnotationSerializer,
    MarkdownDocSerializer,
    MarkdownParams,
    MarkdownPictureSerializer,
    MarkdownTableSerializer,
)
from docling_core.types.doc import ImageRef
from docling_core.types.doc.base import ImageRefMode
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.group import GroupItem
from docling_core.types.doc.items.node import DocItem
from docling_core.types.doc.items.picture.picture import PictureItem
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.text import SectionHeaderItem, TitleItem
from docling_core.types.doc.items.track import TrackItem

#: Versión del formato del `.json`. Ausente en los anteriores a 2.17.0 (formato 1). Cambia cuando cambia lo que
#: significa una clave o cómo se trocea, no cuando se añade una clave opcional.
FORMAT_VERSION = 2

#: Tope de caracteres de cada parte de una tabla partida (768 tokens × 4 caracteres, la ventana de pasajes de
#: doc_organize_web). Una tabla más larga se parte por filas repitiendo la cabecera.
TABLE_PART_MAX_CHARS = 768 * 4

#: Longitud máxima de `document_title` (la misma que usa la web para el título del Markdown).
DOCUMENT_TITLE_MAX_CHARS = 300

#: Marca de una imagen sin pie cuyo único contenido es la descripción automática: sin ella `HierarchicalChunker`
#: descarta el fragmento (texto vacío) y la descripción se perdería. Se quita del texto al construir el fragmento.
_PICTURE_MARK = ""

#: Separador de una tabla en Markdown (`|---|:--:|`), con o sin relleno.
_TABLE_SEPARATOR = re.compile(r"^\s*\|(\s*:?-+:?\s*\|)+\s*$")

#: Destino de una imagen referenciada con `\` (o `%5C`) bajo `img/`: lo que Docling escribía en Windows (G59).
_BACKSLASH_IMAGE_LINK = re.compile(r"(!\[[^\]]*\]\()(img(?:\\|%5C)[^)\s]*)(\))", re.IGNORECASE)

#: Rótulo de las descripciones automáticas en el Markdown.
GENERATED_DESCRIPTION_LABEL = "Descripción automática de imagen"

#: Marcador del comienzo de una página en el Markdown (G58, 3.3.0): una línea propia, entre líneas en blanco.
PAGE_MARKER_TEMPLATE: Final = "<!-- page: {} -->"


@dataclass(frozen=True)
class PictureDescription:
    """Descripción automática de una imagen: texto, modelo que la generó (si se sabe) y `self_ref` de la imagen."""

    text: str
    model: str | None
    picture_ref: str


def _is_description(annotation: object) -> bool:
    return getattr(annotation, "kind", None) == "description"


def picture_descriptions(item: PictureItem, default_model: str | None = None) -> list[PictureDescription]:
    """Descripciones automáticas de `item`: la de `meta.description` (Docling reciente) o, si no hay, las anotaciones
    `description` antiguas. `default_model` sustituye un `created_by`/`provenance` vacío."""
    meta = getattr(item, "meta", None)
    description = getattr(meta, "description", None) if meta is not None else None
    description_text: str | None = getattr(description, "text", None)
    if description_text:
        return [PictureDescription(description_text, getattr(description, "created_by", None) or default_model, item.self_ref)]
    found = []
    for annotation in item.__dict__.get("annotations", []):  # sin la propiedad obsoleta, que avisa
        annotation_text: str | None = getattr(annotation, "text", None)
        if _is_description(annotation) and annotation_text:
            found.append(PictureDescription(annotation_text, getattr(annotation, "provenance", None) or default_model, item.self_ref))
    return found


class _NoDescriptionAnnotationSerializer(MarkdownAnnotationSerializer):
    """Anotaciones de un elemento con descripción automática (Docling antiguo, sin `meta`): ninguna va en `text` (G57).

    Las descripciones nunca se mezclan con el texto del documento. Un elemento sin descripción se serializa como en
    Docling. Límite: si una imagen tiene a la vez descripción y clasificación antiguas, la clasificación tampoco va
    en el texto (la librería no activa la clasificación de imágenes).
    """

    def serialize(self, *, item: DocItem, doc: DoclingDocument, **kwargs: Any) -> SerializationResult:
        if any(_is_description(annotation) for annotation in item.__dict__.get("annotations", [])):
            return create_ser_result(text="", span_source=item)
        return super().serialize(item=item, doc=doc, **kwargs)


class _ChunkPictureSerializer(MarkdownPictureSerializer):
    """Imagen en un fragmento: como Docling, pero una imagen sin pie con descripción no desaparece (lleva la marca)."""

    def serialize(self, *, item: PictureItem, doc_serializer: BaseDocSerializer, doc: DoclingDocument, **kwargs: Any) -> SerializationResult:
        result = super().serialize(item=item, doc_serializer=doc_serializer, doc=doc, **kwargs)
        if not result.text and picture_descriptions(item):
            return create_ser_result(text=_PICTURE_MARK, span_source=item)
        return result


class _TableChunkSerializer(ChunkingDocSerializer):
    """Serializador de los fragmentos del formato 2: tablas en Markdown con cabecera (G56)."""

    table_serializer: BaseTableSerializer = MarkdownTableSerializer()
    params: MarkdownParams = MarkdownParams(
        image_mode=ImageRefMode.PLACEHOLDER,
        image_placeholder="",
        escape_underscores=False,
        escape_html=False,
        compact_tables=True,
    )


class _ChunkSerializer(_TableChunkSerializer):
    """Como `_TableChunkSerializer`, y sin las descripciones automáticas de imagen en el texto (G57)."""

    picture_serializer: MarkdownPictureSerializer = _ChunkPictureSerializer()
    annotation_serializer: MarkdownAnnotationSerializer = _NoDescriptionAnnotationSerializer()
    params: MarkdownParams = _TableChunkSerializer.model_fields["params"].default.model_copy(update={"blocked_meta_names": {"description"}})


class ChunkSerializerProvider(BaseSerializerProvider):
    """`serializer_provider` de `HierarchicalChunker` para el formato 2.

    Con `separate_descriptions` (se aplicó la descripción automática de imágenes), las descripciones de imagen no van
    en el texto. Sin ella, `meta.description` no es de un modelo de esta conversión (Docling pone ahí, por ejemplo, el
    texto alternativo de una imagen de Excel, escrito por el autor) y se deja como texto del documento.
    """

    def __init__(self, *, separate_descriptions: bool = True) -> None:
        self.separate_descriptions = separate_descriptions

    def get_serializer(self, doc: DoclingDocument) -> BaseDocSerializer:
        return _ChunkSerializer(doc=doc) if self.separate_descriptions else _TableChunkSerializer(doc=doc)


def clean_chunk_text(text: str) -> str:
    """Quita la marca de imagen sin pie (`_PICTURE_MARK`) del texto de un fragmento."""
    if _PICTURE_MARK not in text:
        return text
    return "\n\n".join(part for part in (piece.strip() for piece in text.replace(_PICTURE_MARK, "\n\n").split("\n\n")) if part)


def unique_labels(items: list[DocItem]) -> list[str]:
    """Etiquetas de Docling (`paragraph`, `table`, `list_item`…) de `items`, sin repetir y en orden."""
    labels: list[str] = []
    for item in items:
        label = str(getattr(item.label, "value", item.label))
        if label not in labels:
            labels.append(label)
    return labels


def table_ordinals(document: DoclingDocument) -> dict[str, int]:
    """`self_ref` de cada tabla → su posición (desde 1) entre las tablas del Markdown del documento.

    Recorre el cuerpo en el mismo orden que el export a Markdown y cuenta solo las tablas con celdas (una tabla vacía
    no se escribe). Límite: una imagen con datos de gráfico (`PictureTabularChartData`) también escribe una tabla en
    el Markdown; la librería no activa esa extracción.
    """
    ordinals: dict[str, int] = {}
    for item, _level in document.iterate_items():
        if isinstance(item, TableItem) and item.data.num_rows > 0 and item.data.num_cols > 0:
            ordinals[item.self_ref] = len(ordinals) + 1
    return ordinals


def sheet_name(item: DocItem, document: DoclingDocument) -> str | None:
    """Nombre de la hoja de cálculo que contiene `item`: grupo `sheet` (Docling reciente) o `sheet: <nombre>`."""
    parent = item.parent
    while parent is not None:
        node = parent.resolve(document)
        if isinstance(node, GroupItem):
            if str(getattr(node.label, "value", node.label)) == "sheet":
                return node.name or None
            if node.name.startswith("sheet: "):
                return node.name.removeprefix("sheet: ") or None
        parent = node.parent
    return None


def split_markdown_table(text: str, max_chars: int = TABLE_PART_MAX_CHARS) -> list[str]:
    """Parte el texto de un fragmento de tabla por filas repitiendo la cabecera; `[text]` si cabe o no es una tabla.

    El texto es el que acaba de generar `MarkdownTableSerializer` desde la estructura de la tabla (pie, cabecera,
    separador, filas y notas): solo se reparten sus filas, no se interpreta Markdown ajeno. El pie va en la primera
    parte y las notas en la última.
    """
    if len(text) <= max_chars:
        return [text]
    lines = text.split("\n")
    separator = next((index for index, line in enumerate(lines) if _TABLE_SEPARATOR.match(line)), None)
    if separator is None or separator == 0 or not lines[separator - 1].lstrip().startswith("|"):
        return [text]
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
    if len(groups) == 1:
        return [text]
    parts = []
    for index, group in enumerate(groups):
        part = header + group
        if index == 0:
            part = prefix + part
        if index == len(groups) - 1:
            part = part + suffix
        parts.append("\n".join(part).strip("\n"))
    return parts


def document_title(document: DoclingDocument) -> str | None:
    """Primer título o encabezado de sección del documento, en orden de lectura; `None` si no hay (L-23).

    Es el que muestra el Markdown en su primer `#`. Distinto del `title` del `.json`, que es el nombre del fichero.
    """
    for item, _level in document.iterate_items():
        if isinstance(item, TitleItem | SectionHeaderItem) and item.text.strip():
            return " ".join(item.text.split())[:DOCUMENT_TITLE_MAX_CHARS]
    return None


@contextmanager
def mark_descriptions_for_markdown(document: DoclingDocument, default_model: str | None) -> Iterator[None]:
    """Mientras dura, las descripciones automáticas de `document` llevan el rótulo de descripción automática.

    Cambia el texto en el propio documento (sin copiarlo, que con imágenes es caro) y lo restaura al salir, también si
    falla la escritura.
    """
    changed: list[tuple[Any, str]] = []
    try:
        for item, _level in document.iterate_items(traverse_pictures=True):
            if not isinstance(item, PictureItem):
                continue
            meta = getattr(item, "meta", None)
            targets = [meta.description] if meta is not None and getattr(meta, "description", None) is not None else []
            targets += [annotation for annotation in item.__dict__.get("annotations", []) if _is_description(annotation)]
            for target in targets:
                original = target.text
                if not original:
                    continue
                model = getattr(target, "created_by", None) or getattr(target, "provenance", None) or default_model
                changed.append((target, original))
                target.text = marked_description(original, model)
        yield
    finally:
        for target, original in changed:
            target.text = original


def marked_description(text: str, model: str | None) -> str:
    """Descripción automática como cita de Markdown con su rótulo y modelo: `> [Descripción automática de imagen · m] …`."""
    label = f"{GENERATED_DESCRIPTION_LABEL} · {model}" if model else GENERATED_DESCRIPTION_LABEL
    lines = [line.strip() for line in text.strip().splitlines()] or [""]
    lines[0] = f"[{label}] {lines[0]}".rstrip()
    return "\n".join(f"> {line}".rstrip() for line in lines)


def posix_image_links(markdown: str) -> str:
    """Referencias de imagen `img\\…` (o `img%5C…`) del Markdown con `/` (G59). Solo toca destinos bajo `img/`."""
    return _BACKSLASH_IMAGE_LINK.sub(
        lambda match: match.group(1) + re.sub(r"\\|%5C", "/", match.group(2), flags=re.IGNORECASE) + match.group(3), markdown
    )


def page_marker(page_no: int) -> str:
    """Marcador del comienzo de una página en el Markdown (G58): `<!-- page: N -->`.

    Example:
        >>> page_marker(3)
        '<!-- page: 3 -->'
    """
    return PAGE_MARKER_TEMPLATE.format(page_no)


def _first_page(part: SerializationResult) -> int | None:
    """La menor página de los elementos de `part`, o `None` si ninguno tiene página."""
    pages = [prov.page_no for item in part.get_unique_doc_items() for prov in getattr(item, "prov", None) or ()]
    return min(pages) if pages else None


class _PageMarkedMarkdownSerializer(MarkdownDocSerializer):
    """`MarkdownDocSerializer` que pone `<!-- page: N -->` delante de la primera parte de cada página (G58).

    Una parte es un elemento de primer nivel del cuerpo (un párrafo, una lista, una tabla, una diapositiva…). Va un
    marcador delante de la primera parte con página y delante de cada parte cuya primera página sea mayor que la del
    último marcador. Una parte que cruza de página no se parte, y las partes sin página no cambian nada. Sin
    marcadores, el texto es el de `MarkdownDocSerializer`.
    """

    @override
    def serialize_doc(self, *, parts: list[SerializationResult], **kwargs: Any) -> SerializationResult:
        marked: list[SerializationResult] = []
        last_page = 0
        for part in parts:
            page = _first_page(part) if part.text else None
            if page is not None and page > last_page:
                marked.append(create_ser_result(text=page_marker(page)))
                last_page = page
            marked.append(part)
        return super().serialize_doc(parts=marked, **kwargs)


def page_marked_markdown(document: DoclingDocument, *, image_mode: ImageRefMode = ImageRefMode.PLACEHOLDER) -> str:
    """El Markdown de `document` con un `<!-- page: N -->` al comienzo de cada página (G58).

    Sin los marcadores, es el texto de `export_to_markdown(image_mode=image_mode)`: los demás parámetros son los de
    Docling por defecto. Un documento sin páginas (Word, HTML, Markdown) sale sin marcadores.
    """
    return _PageMarkedMarkdownSerializer(doc=document, params=MarkdownParams(image_mode=image_mode)).serialize().text


def with_saved_pictures(document: DoclingDocument, base_dir: Path, relative_dir: Path) -> DoclingDocument:
    """Copia de `document` con cada figura guardada en `base_dir / relative_dir` y referenciada como `relative_dir/…`.

    Reproduce con API pública lo que hace `save_as_markdown(..., image_mode=REFERENCED)` de docling-core (D10): los
    mismos nombres (`image_{n:06}_{sha256}.png`, con un contador que avanza en cada figura, tenga imagen o no), los
    mismos bytes y, a una figura sin `ImageRef`, uno con el dpi calculado de su tamaño. `document` no cambia.
    """
    copied = copy.deepcopy(document)
    images_dir = base_dir / relative_dir
    images_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for item, _level in copied.iterate_items(with_groups=False):
        if not isinstance(item, PictureItem | TrackItem):
            continue
        image = item.get_image(doc=document)
        if image is not None:
            name = f"image_{count:06}_{hashlib.sha256(image.tobytes(), usedforsecurity=False).hexdigest()}.png"
            buffer = BytesIO()
            # Lo que hace docling-core al guardar (`_normalize_image_for_png`): Pillow 13 dejó de recortar a 16 bits.
            (image.convert("I;16") if image.mode == "I" else image).save(buffer, format="PNG")
            (images_dir / name).write_bytes(buffer.getvalue())
            if item.image is None:
                item.image = ImageRef.from_pil(image=image, dpi=round(72 * image.size[0] / item.prov[0].bbox.width))
            item.image.uri = relative_dir / name
        count += 1
    return copied


def _score(value: Any) -> float | None:
    """Nota de Docling como número redondeado (6 decimales, para que dos conversiones iguales den el mismo JSON);
    `None` si es NaN o no es un número (JSON no admite NaN)."""
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return None if math.isnan(number) or math.isinf(number) else round(number, 6)


def _grade(value: object) -> str | None:
    grade = getattr(value, "value", value)
    return grade if isinstance(grade, str) and grade else None


def _scores(scores: object) -> dict[str, Any]:
    return {
        "mean_grade": _grade(getattr(scores, "mean_grade", None)),
        "low_grade": _grade(getattr(scores, "low_grade", None)),
        "mean_score": _score(getattr(scores, "mean_score", None)),
        "low_score": _score(getattr(scores, "low_score", None)),
        "parse_score": _score(getattr(scores, "parse_score", None)),
        "layout_score": _score(getattr(scores, "layout_score", None)),
        "table_score": _score(getattr(scores, "table_score", None)),
        "ocr_score": _score(getattr(scores, "ocr_score", None)),
    }


def _page_offset(pages: dict[int, object]) -> int:
    """Docling numera las páginas de `confidence.pages` desde 1 en las versiones recientes y desde 0 en las antiguas."""
    return 1 if 0 in pages else 0


def confidence_block(confidence: object) -> dict[str, Any]:
    """`confidence` de Docling (nota global y por página, con la página contada desde 1); NaN → `None`."""
    pages: dict[int, object] = dict(getattr(confidence, "pages", {}) or {})
    offset = _page_offset(pages)
    block = _scores(confidence)
    block["pages"] = {str(number + offset): _scores(scores) for number, scores in sorted(pages.items())}
    return block


def page_inventory(confidence: object, total: int, missing: Sequence[int] = ()) -> dict[str, Any]:
    """Páginas con texto nativo, con OCR y sin texto según las notas por página de la conversión (L-23, G53).

    - `native_text`: la página tiene capa de texto (`parse_score` es un número mayor que 0).
    - `ocr`: el texto lo dio el OCR (`ocr_score` es un número y la capa de texto falta o Docling la dio por rota,
      `parse_score` 0).
    - `without_text`: ni capa de texto ni texto de OCR.
    - `unknown`: páginas del fichero sin notas en la conversión o que no se llegaron a convertir (`missing`, 3.6.0).

    `parse_score` mide la capa de texto del PDF, haya o no OCR, así que basta la conversión que escribe el `.json` (la
    del pase con OCR cuando lo hubo). Límites: una capa de texto invisible o basura cuenta como nativa; una página con
    texto nativo y además texto de OCR en sus imágenes cuenta como nativa.
    """
    pages: dict[int, object] = dict(getattr(confidence, "pages", {}) or {})
    offset = _page_offset(pages)
    by_number = {number + offset: scores for number, scores in pages.items()}
    inventory: dict[str, list[int]] = {"native_text": [], "ocr": [], "without_text": [], "unknown": []}
    for number in range(1, max(total, max(by_number, default=0)) + 1):
        scores = by_number.get(number)
        if scores is None or number in missing:
            inventory["unknown"].append(number)
            continue
        parse = _score(getattr(scores, "parse_score", None))
        ocr = _score(getattr(scores, "ocr_score", None))
        if ocr is not None and not parse:
            inventory["ocr"].append(number)
        elif parse:
            inventory["native_text"].append(number)
        else:
            inventory["without_text"].append(number)
    return {"total": max(total, max(by_number, default=0)), **inventory}


def package_version(name: str) -> str | None:
    """Versión instalada de `name`, o `None` si no se encuentra."""
    try:
        return version(name)
    except PackageNotFoundError:
        return None


#: Topes de lo que se guarda de los errores de Docling (3.6.0).
_MAX_CONVERSION_ERRORS = 20
_ERROR_MESSAGE_MAX_CHARS = 300

#: Rutas absolutas en un mensaje de error: entre comillas (con espacios) o sueltas; de Windows, de red o POSIX.
_QUOTED_PATH = re.compile(r"""(['"])(?:[A-Za-z]:[\\/]|\\\\|/)[^'"\n]*\1""")
_BARE_PATH = re.compile(r"""(?<![\w.:/\\<])(?:[A-Za-z]:[\\/]|\\\\[^\s\\]+\\|/(?=[^\s/]+/))[^\s'",;)]*""")


@dataclass(frozen=True)
class PageError:
    """Un error que Docling anotó al convertir (3.6.0), sin rutas del servidor."""

    message: str
    page: int | None = None
    category: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"page": self.page, "category": self.category, "message": self.message}


@dataclass(frozen=True)
class ConversionOutcome:
    """Cómo terminó una conversión de Docling (3.6.0).

    Attributes:
        partial (bool): Docling devolvió `partial_success`: hay documento, pero incompleto o con errores.
        reason (str | None): Qué falta y por qué, en una línea.
        missing_pages (tuple[int, ...]): Páginas que no se convirtieron (solo PDF e imágenes).
        timed_out (bool): Se agotó el tiempo de Docling.
        nothing_converted (bool): No se convirtió ninguna página.
        errors (tuple[PageError, ...]): Los primeros errores que anotó.
    """

    partial: bool = False
    reason: str | None = None
    missing_pages: tuple[int, ...] = ()
    timed_out: bool = False
    nothing_converted: bool = False
    errors: tuple[PageError, ...] = ()


def clean_error_message(message: str) -> str:
    """Mensaje de Docling en una línea, sin rutas absolutas y recortado: acaba en el `.json` y en la caché.

    Example:
        >>> clean_error_message("No se pudo leer '/srv/datos/mi carpeta/a.pdf' (página 3)")
        "No se pudo leer '…' (página 3)"
        >>> clean_error_message("fallo en C:\\\\datos\\\\a.pdf: vacío")
        'fallo en … vacío'
    """
    text = _BARE_PATH.sub("…", _QUOTED_PATH.sub(r"\1…\1", " ".join(message.split())))
    return text if len(text) <= _ERROR_MESSAGE_MAX_CHARS else text[: _ERROR_MESSAGE_MAX_CHARS - 1] + "…"


def page_ranges(pages: Sequence[int]) -> str:
    """Páginas en tramos, para un mensaje.

    Example:
        >>> page_ranges([1, 2, 3, 7, 9, 10])
        '1-3, 7, 9-10'
    """
    ranges: list[list[int]] = []
    for page in sorted(set(pages)):
        if ranges and page == ranges[-1][1] + 1:
            ranges[-1][1] = page
        else:
            ranges.append([page, page])
    return ", ".join(str(first) if first == last else f"{first}-{last}" for first, last in ranges)


def conversion_outcome(docling_result: Any) -> ConversionOutcome:
    """Lee `status` y `errors` del resultado de Docling (3.6.0): si quedó a medias, qué páginas faltan y por qué."""
    status = getattr(docling_result, "status", None)
    if getattr(status, "value", status) != "partial_success":
        return ConversionOutcome()
    raw_errors = list(getattr(docling_result, "errors", None) or [])
    errors = tuple(
        PageError(
            message=clean_error_message(str(getattr(error, "error_message", "") or "")),
            page=getattr(error, "page_no", None),
            category=getattr(getattr(error, "category", None), "value", None),
        )
        for error in raw_errors
    )
    timed_out = any(error.category == "timeout" for error in errors)
    total = int(getattr(docling_result.input, "page_count", 0) or 0)
    missing: tuple[int, ...] = ()
    if docling_result.input.format in (InputFormat.PDF, InputFormat.IMAGE) and total:
        converted = {page.page_no for page in docling_result.pages}
        missing = tuple(number for number in range(1, total + 1) if number not in converted)
    cause = "se agotó el tiempo máximo" if timed_out else next((error.message for error in errors if error.message), "Docling no dio la causa")
    if missing:
        reason = clean_error_message(f"Faltan {len(missing)} de {total} páginas ({page_ranges(missing)}): {cause}")
    else:
        reason = clean_error_message(f"Docling anotó errores al convertir: {cause}")
    return ConversionOutcome(
        partial=True,
        reason=reason,
        missing_pages=missing,
        timed_out=timed_out,
        nothing_converted=bool(missing) and len(missing) == total,
        errors=errors[:_MAX_CONVERSION_ERRORS],
    )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now_iso() -> str:
    """Fecha y hora actuales en UTC, ISO 8601 con `Z` (`converted_at`)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


__all__ = [
    "FORMAT_VERSION",
    "GENERATED_DESCRIPTION_LABEL",
    "TABLE_PART_MAX_CHARS",
    "ChunkSerializerProvider",
    "ConversionOutcome",
    "PageError",
    "PictureDescription",
    "clean_chunk_text",
    "clean_error_message",
    "confidence_block",
    "conversion_outcome",
    "document_title",
    "mark_descriptions_for_markdown",
    "marked_description",
    "package_version",
    "page_inventory",
    "page_ranges",
    "picture_descriptions",
    "posix_image_links",
    "sha256_hex",
    "sheet_name",
    "split_markdown_table",
    "table_ordinals",
    "unique_labels",
    "utc_now_iso",
]
