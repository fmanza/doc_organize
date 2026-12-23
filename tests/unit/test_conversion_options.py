"""Opciones de conversión de 3.3.0: marcadores de página (G58) y escala de las imágenes extraídas (G60).

Sin modelos de Docling: documentos de docling-core construidos en la prueba, PowerPoint, Excel y Word generados en la
prueba (pipeline simple de Docling, sin modelos) y conversiones PDF simuladas.
"""

import json
import math
import re

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from docling.datamodel.base_models import InputFormat
from docling_core.types.doc import BoundingBox, DescriptionMetaField, ImageRef, PictureMeta, ProvenanceItem, Size
from docling_core.types.doc.base import ImageRefMode
from docling_core.types.doc.document import DoclingDocument, TableCell, TableData
from docling_core.types.doc.labels import CodeLanguageLabel, DocItemLabel, GroupLabel
from PIL import Image
from pydantic import ValidationError

import doc_organize.converter.converter as converter_module

from doc_organize import ScanOptions
from doc_organize.converter import DocumentConverter, OCRScheduler
from doc_organize.converter.conversion_format import (
    GENERATED_DESCRIPTION_LABEL,
    page_marked_markdown,
    page_marker,
    with_saved_pictures,
)
from doc_organize.core.models import MAX_IMAGES_SCALE, DocumentMetadata
from doc_organize.scan.scan_command import _conversion_kwargs

#: Línea de marcador según el contrato (`docs/functional/formato_conversion.md`).
_MARKER = re.compile(r"<!-- page: (\d+) -->")
_MODEL = "HuggingFaceTB/SmolVLM-256M-Instruct"


def _prov(page_no: int, box: tuple[float, float, float, float] = (10, 10, 190, 30)) -> ProvenanceItem:
    left, top, right, bottom = box
    return ProvenanceItem(page_no=page_no, bbox=BoundingBox(l=left, t=top, r=right, b=bottom), charspan=(0, 1))


def _markers(markdown: str) -> list[tuple[int, str]]:
    """Cada marcador con la primera línea del bloque que lo sigue; comprueba que es un párrafo propio."""
    lines = markdown.split("\n")
    found: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        match = _MARKER.fullmatch(line)
        if match is None:
            continue
        assert index == 0 or lines[index - 1] == "", f"sin línea en blanco antes del marcador {line!r}"
        assert lines[index + 1] == "", f"sin línea en blanco después del marcador {line!r}"
        found.append((int(match.group(1)), lines[index + 2]))
    return found


def _without_markers(markdown: str) -> str:
    return re.sub(r"<!-- page: \d+ -->\n\n", "", markdown)


def _table_data(rows: list[list[str]]) -> TableData:
    cells = [
        TableCell(
            text=value,
            start_row_offset_idx=r,
            end_row_offset_idx=r + 1,
            start_col_offset_idx=c,
            end_col_offset_idx=c + 1,
            column_header=r == 0,
        )
        for r, row in enumerate(rows)
        for c, value in enumerate(row)
    ]
    return TableData(num_rows=len(rows), num_cols=len(rows[0]), table_cells=cells)


def _paged_document() -> DoclingDocument:
    """Elementos en las páginas 1, 2, 3, 5 y 6 (la 4, vacía) y una lista que cruza de la 2 a la 3."""
    document = DoclingDocument(name="paginas")
    for page_no in range(1, 7):
        document.add_page(page_no=page_no, size=Size(width=200, height=300))
    document.add_title("Memoria", prov=_prov(1))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Primera página.", prov=_prov(1, (10, 40, 190, 60)))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Segunda página.", prov=_prov(2))
    items = document.add_list_group()
    document.add_list_item("Punto que empieza en la 2", parent=items, prov=_prov(2, (10, 250, 190, 290)))
    document.add_list_item("Punto que acaba en la 3", parent=items, prov=_prov(3))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Tercera página.", prov=_prov(3, (10, 40, 190, 60)))
    document.add_heading("Quinta página", level=1, prov=_prov(5))
    document.add_table(data=_table_data([["Partida", "Importe"], ["Luz", "30"]]), prov=_prov(6))
    return document


def _rich_document() -> DoclingDocument:
    """Encabezados, lista, tabla, figura con pie, código y fórmula, en dos páginas y sin imágenes."""
    document = DoclingDocument(name="rico")
    document.add_page(page_no=1, size=Size(width=200, height=300))
    document.add_page(page_no=2, size=Size(width=200, height=300))
    document.add_title("Informe_anual", prov=_prov(1))
    document.add_heading("1. Presupuesto", level=1, prov=_prov(1))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Texto con <etiqueta> & guion_bajo.", prov=_prov(1))
    items = document.add_list_group()
    document.add_list_item("Uno", parent=items, prov=_prov(1))
    document.add_list_item("Dos", parent=items, prov=_prov(1))
    document.add_table(data=_table_data([["Partida", "Importe"], ["Agua", "12"]]), prov=_prov(2))
    caption = document.add_text(label=DocItemLabel.CAPTION, text="Figura 1. Gráfico", prov=_prov(2))
    document.add_picture(caption=caption, prov=_prov(2))
    document.add_code("print('hola')", code_language=CodeLanguageLabel.PYTHON, prov=_prov(2))
    document.add_formula("E = mc^2", prov=_prov(2))
    return document


def _image(color: tuple[int, int, int], size: tuple[int, int] = (40, 30)) -> Image.Image:
    image = Image.new("RGB", size, color)
    image.putpixel((1, 1), (255 - color[0], 0, 0))  # que dos imágenes del mismo color no sean idénticas por accidente
    return image


def _pictures_document(*, description: str | None = None) -> DoclingDocument:
    """Figuras con imagen propia, sin imagen y recortada de la página (sin `ImageRef`), en dos páginas."""
    document = DoclingDocument(name="figuras")
    page_image = Image.new("RGB", (400, 600), (240, 240, 240))
    page_image.paste((200, 30, 30), (20, 20, 120, 100))
    document.add_page(page_no=1, size=Size(width=200, height=300), image=ImageRef.from_pil(page_image, dpi=144))
    document.add_page(page_no=2, size=Size(width=200, height=300))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Antes de las figuras.", prov=_prov(1))
    first = document.add_picture(image=ImageRef.from_pil(_image((10, 120, 200)), dpi=72), prov=_prov(1, (10, 40, 50, 70)))
    if description is not None:
        first.meta = PictureMeta(description=DescriptionMetaField(text=description, created_by=_MODEL))
    document.add_picture(prov=_prov(1, (10, 10, 60, 50)))  # sin ImageRef: se recorta de la imagen de la página
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Segunda página.", prov=_prov(2))
    document.add_picture(prov=_prov(2, (10, 40, 50, 70)))  # sin imagen ni página con imagen: el contador avanza
    document.add_picture(image=ImageRef.from_pil(_image((30, 160, 40)), dpi=72), prov=_prov(2, (10, 80, 50, 110)))
    return document


def _files(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(folder.iterdir())}


# --- G58: posición y número de los marcadores ----------------------------------------------------------------------


def test_page_marker_format() -> None:
    assert page_marker(12) == "<!-- page: 12 -->"


def test_markers_number_each_page_before_its_first_block() -> None:
    markdown = page_marked_markdown(_paged_document())

    assert _markers(markdown) == [
        (1, "# Memoria"),
        (2, "Segunda página."),
        (3, "Tercera página."),  # la lista cruza de la 2 a la 3 y no se parte; la 3 se marca en el bloque siguiente
        (5, "## Quinta página"),  # la 4 está vacía: sin marcador, y la siguiente lleva su número
        (6, "| Partida   |   Importe |"),
    ]
    assert markdown.index("Punto que acaba en la 3") < markdown.index("<!-- page: 3 -->")


def test_markers_precede_each_slide_group() -> None:
    """Un grupo `chapter` por diapositiva, como hace Docling con PowerPoint (D7)."""
    document = DoclingDocument(name="diapositivas")
    for slide in range(1, 4):
        document.add_page(page_no=slide, size=Size(width=720, height=540))
        group = document.add_group(label=GroupLabel.CHAPTER, name=f"slide-{slide}")
        document.add_heading(f"Diapositiva {slide}", level=1, parent=group, prov=_prov(slide))
        document.add_text(label=DocItemLabel.PARAGRAPH, text=f"Contenido {slide}", parent=group, prov=_prov(slide, (10, 40, 190, 60)))

    markdown = page_marked_markdown(document)

    assert _markers(markdown) == [(1, "## Diapositiva 1"), (2, "## Diapositiva 2"), (3, "## Diapositiva 3")]
    assert not markdown.rstrip().endswith("-->")


def test_document_without_pages_has_no_markers() -> None:
    document = _rich_document()
    for item, _level in document.iterate_items():
        item.prov = []  # type: ignore[attr-defined]

    assert page_marked_markdown(document) == document.export_to_markdown()


def test_markers_never_go_backwards() -> None:
    document = DoclingDocument(name="desorden")
    for page_no in (1, 2):
        document.add_page(page_no=page_no, size=Size(width=200, height=300))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="En la 2.", prov=_prov(2))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="En la 1, tras la 2 en el orden de lectura.", prov=_prov(1))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Otra vez en la 2.", prov=_prov(2))

    assert _markers(page_marked_markdown(document)) == [(2, "En la 2.")]


# --- G58: equivalencia con Docling y suplantación ------------------------------------------------------------------


def test_without_markers_it_is_export_to_markdown() -> None:
    """Vigila que los valores por defecto de `MarkdownParams` sigan siendo los de `export_to_markdown()` (D9)."""
    document = _rich_document()

    markdown = page_marked_markdown(document)

    assert [page for page, _ in _markers(markdown)] == [1, 2]
    assert _without_markers(markdown) == document.export_to_markdown()


def test_saved_pictures_match_save_as_markdown(tmp_path: Path) -> None:
    """Mismos nombres y bytes en `img/<stem>/` y el mismo Markdown, sin los marcadores, que `save_as_markdown` (D10)."""
    document = _pictures_document()
    ours, docling = tmp_path / "nuestro", tmp_path / "docling"
    ours.mkdir()
    docling.mkdir()

    referenced = with_saved_pictures(document, ours, Path("img") / "figuras")
    markdown = page_marked_markdown(referenced, image_mode=ImageRefMode.REFERENCED)
    document.save_as_markdown(docling / "figuras.md", artifacts_dir=Path("img") / "figuras", image_mode=ImageRefMode.REFERENCED)

    assert len(_files(ours / "img" / "figuras")) == 3
    assert _files(ours / "img" / "figuras") == _files(docling / "img" / "figuras")
    assert _without_markers(markdown) == (docling / "figuras.md").read_text(encoding="utf-8")
    assert [page for page, _ in _markers(markdown)] == [1, 2]
    assert str(document.pictures[0].image.uri).startswith("data:")  # el original no cambia: las rutas van en la copia
    assert document.pictures[1].image is None
    assert referenced.pictures[1].image is not None
    assert referenced.pictures[1].image.dpi == 144  # 2 px por punto de la página, como Docling


def test_marker_inside_document_text_is_escaped() -> None:
    """Un documento no puede colar un marcador: Docling escapa `<!--` fuera de los bloques de código (D11)."""
    document = DoclingDocument(name="suplantacion")
    document.add_page(page_no=1, size=Size(width=200, height=300))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="<!-- page: 9 -->", prov=_prov(1))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Texto\n<!-- page: 8 -->", prov=_prov(1))

    markdown = page_marked_markdown(document)

    assert [page for page, _ in _markers(markdown)] == [1]
    assert "&lt;!-- page: 9 --&gt;" in markdown


def test_marker_in_picture_description_is_not_a_marker_line() -> None:
    document = _pictures_document(description="Texto\n<!-- page: 7 -->")

    with converter_module.mark_descriptions_for_markdown(document, _MODEL):
        markdown = page_marked_markdown(document)

    assert [page for page, _ in _markers(markdown)] == [1, 2]
    assert f"> [{GENERATED_DESCRIPTION_LABEL} · {_MODEL}] Texto" in markdown


# --- G58 y G60 en la conversión ------------------------------------------------------------------------------------


def _metadata(path: Path) -> DocumentMetadata:
    stat = path.stat()
    return DocumentMetadata(
        full_path=str(path),
        display_name=path.name,
        extension=path.suffix.lstrip(".").lower(),
        size_bytes=stat.st_size,
        modified_time=stat.st_mtime,
        sha256_hash="a" * 64,
    )


def _scores(parse: float) -> SimpleNamespace:
    return SimpleNamespace(
        parse_score=parse,
        layout_score=0.9,
        table_score=math.nan,
        ocr_score=math.nan,
        mean_grade=SimpleNamespace(value="good"),
        low_grade="fair",
        mean_score=0.8,
        low_score=math.nan,
    )


def _simulate_pdf(monkeypatch: pytest.MonkeyPatch, document: DoclingDocument) -> None:
    confidence = SimpleNamespace(pages={1: _scores(0.97), 2: _scores(0.97)}, **vars(_scores(0.97)))
    fake = SimpleNamespace(document=document, confidence=confidence, input=SimpleNamespace(format=InputFormat.PDF, page_count=2))

    async def run_docling(self: DocumentConverter, *args: Any) -> Any:
        return fake

    monkeypatch.setattr(DocumentConverter, "_run_docling", run_docling)


async def _convert(source: Path, **kwargs: Any) -> tuple[str, dict[str, Any], Any]:
    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(source), source.parent / "out", **kwargs)
    assert result.success, result.error
    payload = json.loads(Path(result.json_path).read_text(encoding="utf-8"))
    return Path(result.markdown_path).read_text(encoding="utf-8"), payload["conversion"]["options"], result


@pytest.mark.asyncio
async def test_pdf_with_markers_images_and_descriptions(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "figuras.pdf"
    source.write_bytes(b"%PDF-1.4 simulado")
    document = _pictures_document(description="A bar chart.")
    _simulate_pdf(monkeypatch, document)

    markdown, options, result = await _convert(source, use_picture_description=True, extract_images=True, page_markers=True, images_scale=2.0)

    assert [page for page, _ in _markers(markdown)] == [1, 2]
    assert f"> [{GENERATED_DESCRIPTION_LABEL} · {_MODEL}] A bar chart." in markdown
    assert len(re.findall(r"!\[Image\]\(img/figuras/image_\d{6}_[0-9a-f]{64}\.png\)", markdown)) == 3
    assert "\\" not in markdown  # referencias con `/` también en Windows (G59)
    assert len(list(Path(result.images_dir).iterdir())) == 3
    assert document.pictures[0].meta.description.text == "A bar chart."  # rótulo retirado del original
    assert (options["page_markers"], options["images_scale"], options["extract_images"]) == (True, 2.0, True)


@pytest.mark.asyncio
@pytest.mark.parametrize("extract_images", [False, True])
async def test_markers_off_keeps_docling_markdown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extract_images: bool) -> None:
    """Sin la opción, el Markdown es el de `export_to_markdown`/`save_as_markdown`, sin pasar por lo nuevo."""

    def _unused(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("sin page_markers no se usa")

    monkeypatch.setattr(converter_module, "page_marked_markdown", _unused)
    monkeypatch.setattr(converter_module, "with_saved_pictures", _unused)
    source = tmp_path / "figuras.pdf"
    source.write_bytes(b"%PDF-1.4 simulado")
    document = _pictures_document()
    _simulate_pdf(monkeypatch, document)

    markdown, options, _result = await _convert(source, extract_images=extract_images)

    expected = document.export_to_markdown() if not extract_images else None
    assert _MARKER.search(markdown) is None
    assert expected is None or markdown == expected
    assert (options["page_markers"], options["images_scale"]) == (False, 1.0 if extract_images else None)


@pytest.mark.asyncio
async def test_pptx_and_xlsx_get_one_marker_per_slide_and_sheet(tmp_path: Path) -> None:
    import openpyxl

    from pptx import Presentation

    presentation = Presentation()
    for slide_no in range(1, 4):
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = f"Diapositiva {slide_no}"
        slide.placeholders[1].text = f"Contenido {slide_no}"
    presentation.save(tmp_path / "charla.pptx")
    workbook = openpyxl.Workbook()
    workbook.active.title = "Ingresos"
    workbook.active.append(["Mes", "Importe"])
    workbook.create_sheet("Gastos").append(["Concepto", "Coste"])
    workbook.save(tmp_path / "cuentas.xlsx")

    slides, slide_options, _ = await _convert(tmp_path / "charla.pptx", page_markers=True)
    sheets, _sheet_options, _ = await _convert(tmp_path / "cuentas.xlsx", page_markers=True)

    assert _markers(slides) == [(1, "# Diapositiva 1"), (2, "# Diapositiva 2"), (3, "# Diapositiva 3")]
    assert [page for page, _ in _markers(sheets)] == [1, 2]
    assert slide_options["page_markers"] is True
    assert slide_options["images_scale"] is None


@pytest.mark.asyncio
async def test_docx_with_markers_is_unchanged(tmp_path: Path) -> None:
    """Docling no conoce las páginas de un Word (D8): la opción se registra, pero no hay marcadores."""
    from docx import Document

    word = Document()
    word.add_heading("Acta", level=1)
    word.add_paragraph("Primera parte.")
    word.add_page_break()
    word.add_paragraph("Segunda parte.")
    word.save(tmp_path / "acta.docx")

    plain, plain_options, _ = await _convert(tmp_path / "acta.docx")
    marked, marked_options, _ = await _convert(tmp_path / "acta.docx", page_markers=True, extract_images=True, images_scale=2.0)

    assert marked == plain
    assert (plain_options["page_markers"], marked_options["page_markers"]) == (False, True)
    assert marked_options["images_scale"] is None  # no es PDF ni imagen


# --- G60: escala de las imágenes -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_images_scale_reaches_pipeline_only_with_extract_images() -> None:
    async with DocumentConverter() as converter:
        default = converter._get_docling(False, extract_images=True)
        scaled = converter._get_docling(False, extract_images=True, images_scale=2.0)
        plain = converter._get_docling(False)
        ignored = converter._get_docling(False, images_scale=2.0)
        options = converter._pipeline_options

    assert scaled is not default
    assert ignored is plain  # sin extract_images, la escala no separa modos
    assert options[converter_module._Mode(extract_images=True, images_scale=2.0)].images_scale == 2.0
    assert options[converter_module._Mode(extract_images=True)].images_scale == 1.0
    assert options[converter_module._Mode()].images_scale == 1.0
    assert scaled.format_to_options[InputFormat.IMAGE].pipeline_options.images_scale == 2.0
    assert len(options) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("scale", [0, -1.0, math.nan, math.inf, MAX_IMAGES_SCALE + 0.5])
async def test_convert_document_rejects_invalid_images_scale(tmp_path: Path, scale: float) -> None:
    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF")

    async with DocumentConverter() as converter:
        with pytest.raises(ValueError, match="images_scale"):
            await converter.convert_document(_metadata(source), tmp_path / "out", extract_images=True, images_scale=scale)


def test_scan_options_validate_the_new_fields() -> None:
    assert (ScanOptions().page_markers, ScanOptions().images_scale) == (False, 1.0)
    assert ScanOptions(images_scale=MAX_IMAGES_SCALE).images_scale == MAX_IMAGES_SCALE
    for scale in (0, -1.0, math.nan, math.inf, MAX_IMAGES_SCALE + 0.5):
        with pytest.raises(ValidationError):
            ScanOptions(images_scale=scale)


def test_conversion_kwargs_only_carry_non_default_values() -> None:
    assert _conversion_kwargs(ScanOptions()) == {}
    assert _conversion_kwargs(ScanOptions(page_markers=True)) == {"page_markers": True}
    assert _conversion_kwargs(ScanOptions(images_scale=2.0)) == {}  # sin extract_images no tiene efecto
    assert _conversion_kwargs(ScanOptions(extract_images=True, images_scale=1.0)) == {}
    assert _conversion_kwargs(ScanOptions(extract_images=True, images_scale=2.0)) == {"images_scale": 2.0}


@pytest.mark.asyncio
async def test_ocr_scheduler_passes_options_only_when_set(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []

    async def convert(self: DocumentConverter, doc: DocumentMetadata, output_dir: Path, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return SimpleNamespace(success=True)

    monkeypatch.setattr(DocumentConverter, "convert_document", convert)
    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF")
    await OCRScheduler().process_with_ocr([_metadata(source)], tmp_path / "out")
    await OCRScheduler().process_with_ocr([_metadata(source)], tmp_path / "out", extract_images=True, page_markers=True, images_scale=2.0)

    assert "page_markers" not in seen[0]
    assert "images_scale" not in seen[0]
    assert (seen[1]["page_markers"], seen[1]["images_scale"]) == (True, 2.0)
