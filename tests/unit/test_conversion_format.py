"""Formato 2 del `.json` de conversión (2.17.0, L-23…L-26).

Sin modelos de Docling: documentos de Docling construidos en la prueba, DOCX y XLSX generados en la prueba (pipeline
simple de Docling, sin modelos) y una conversión PDF simulada con una imagen y su descripción. Las conversiones PDF
reales (nativo, escaneado y mixto) están en `tests/integration/test_conversion_format_pdf.py`.
"""

import hashlib
import json
import math
import re

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from docling.datamodel.base_models import InputFormat
from docling_core.types.doc import DescriptionMetaField, PictureMeta
from docling_core.types.doc.document import DoclingDocument, TableCell, TableData
from docling_core.types.doc.labels import DocItemLabel

from doc_organize.context.conversion_document import parse_conversion_document
from doc_organize.converter import DocumentConverter
from doc_organize.converter.conversion_format import (
    FORMAT_VERSION,
    GENERATED_DESCRIPTION_LABEL,
    TABLE_PART_MAX_CHARS,
    confidence_block,
    document_title,
    mark_descriptions_for_markdown,
    marked_description,
    page_inventory,
    posix_image_links,
    split_markdown_table,
)
from doc_organize.core.models import DocumentMetadata

_MD_TABLE_SEPARATOR = re.compile(r"^\|[-\s:|]+\|$")


def _table(document: DoclingDocument, rows: list[list[str]]) -> None:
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
    document.add_table(data=TableData(num_rows=len(rows), num_cols=len(rows[0]), table_cells=cells))


def _document(*, rows: int = 3, description: str | None = "A bar chart with three bars.") -> DoclingDocument:
    document = DoclingDocument(name="informe")
    document.add_title("Informe anual")
    document.add_heading("1. Presupuesto", level=1)
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Resumen del presupuesto.")
    _table(document, [["Partida", "Importe"]] + [[f"Partida {i}", f"{i},50 EUR"] for i in range(rows)])
    picture = document.add_picture()
    if description is not None:
        picture.meta = PictureMeta(description=DescriptionMetaField(text=description, created_by="HuggingFaceTB/SmolVLM-256M-Instruct"))
    document.add_text(label=DocItemLabel.PARAGRAPH, text="Fin del informe.")
    return document


async def _chunks(document: DoclingDocument, descriptions: bool = True) -> list[dict[str, Any]]:
    async with DocumentConverter() as converter:
        return converter._build_chunks(document, descriptions, "modelo-por-defecto")


def _md_tables(markdown: str) -> int:
    lines = markdown.splitlines()
    return sum(1 for index, line in enumerate(lines) if index > 0 and _MD_TABLE_SEPARATOR.match(line.strip()) and lines[index - 1].startswith("|"))


# --- Fragmentos (L-24, L-25) ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chunks_have_stable_unique_ids_and_docling_labels() -> None:
    chunks = await _chunks(_document())

    ids = [chunk["id"] for chunk in chunks]
    assert len(ids) == len(set(ids))
    assert ids == ["#/texts/2", "#/tables/0", "#/pictures/0", "#/texts/3"]
    assert [chunk["labels"] for chunk in chunks] == [["paragraph"], ["table"], ["picture"], ["paragraph"]]
    assert ids == [chunk["id"] for chunk in await _chunks(_document())]  # misma entrada, mismos ids


@pytest.mark.asyncio
async def test_table_chunk_is_markdown_with_header_and_ordinal() -> None:
    table = (await _chunks(_document()))[1]

    lines = table["text"].splitlines()
    assert lines[0] == "| Partida | Importe |"  # la cabecera de la primera columna no se pierde (G56)
    assert _MD_TABLE_SEPARATOR.match(lines[1])
    assert "| Partida 2 | 2,50 EUR |" in lines
    assert " = " not in table["text"]  # nada de tripletas
    assert table["table_ordinal"] == 1
    assert "table_part" not in table


@pytest.mark.asyncio
async def test_huge_table_is_split_repeating_the_header() -> None:
    chunks = await _chunks(_document(rows=400, description=None))
    parts = [chunk for chunk in chunks if "table" in chunk["labels"]]

    assert len(parts) > 1
    assert [part["id"] for part in parts] == [f"#/tables/0:{n}" for n in range(1, len(parts) + 1)]
    assert {part["table_parts"] for part in parts} == {len(parts)}
    assert [part["table_part"] for part in parts] == list(range(1, len(parts) + 1))
    assert all(part["text"].startswith("| Partida | Importe |\n") for part in parts)
    assert all(len(part["text"]) <= TABLE_PART_MAX_CHARS for part in parts)
    rows = [line for part in parts for line in part["text"].splitlines()[2:]]
    assert rows == [f"| Partida {i} | {i},50 EUR |" for i in range(400)]  # ni se pierden ni se repiten filas


def test_split_markdown_table_keeps_caption_first_and_notes_last() -> None:
    text = "Tabla 1. Gastos\n\n| A | B |\n| - | - |\n" + "\n".join(f"| fila {i} | {i} |" for i in range(50)) + "\n\nNota final"

    parts = split_markdown_table(text, max_chars=200)

    assert len(parts) > 2
    assert parts[0].startswith("Tabla 1. Gastos")
    assert parts[-1].endswith("Nota final")
    assert all("| A | B |\n| - | - |" in part for part in parts)
    assert split_markdown_table("texto sin tabla " * 50, max_chars=100) == ["texto sin tabla " * 50]


@pytest.mark.asyncio
async def test_picture_description_is_never_inside_text() -> None:
    """G57: la descripción va solo en `image_descriptions`/`image_description_details`, con su modelo."""
    chunks = await _chunks(_document())

    assert all("bar chart" not in chunk["text"] for chunk in chunks)
    picture = chunks[2]
    assert picture["text"] == ""  # la imagen sin pie conserva su fragmento, sin texto del documento
    assert picture["image_descriptions"] == ["A bar chart with three bars."]  # lista de cadenas, como en 2.16.0
    assert picture["image_description_details"] == [
        {"text": "A bar chart with three bars.", "model": "HuggingFaceTB/SmolVLM-256M-Instruct", "picture": "#/pictures/0"}
    ]


@pytest.mark.asyncio
async def test_legacy_picture_annotation_is_kept_out_of_text_with_default_model() -> None:
    """Docling antiguo (solo `annotations`): tampoco va en el texto; sin `provenance`, el modelo configurado."""
    from docling_core.types.doc.items.picture.picture import PictureDescriptionData

    document = _document(description=None)
    picture = document.pictures[0]
    picture.__dict__["annotations"].append(PictureDescriptionData(text="An old style description.", provenance=""))

    chunks = await _chunks(document)

    assert all("old style" not in chunk["text"] for chunk in chunks)
    assert chunks[2]["image_description_details"][0]["model"] == "modelo-por-defecto"


@pytest.mark.asyncio
async def test_meta_description_is_document_text_when_picture_description_was_not_applied(tmp_path: Path) -> None:
    """Sin descripción automática en esta conversión, `meta.description` es del documento (p. ej. el texto alternativo
    de una imagen de Excel en Docling reciente): se queda en el texto y el Markdown no la rotula como generada."""
    document = _document()

    chunks = await _chunks(document, descriptions=False)
    DocumentConverter._save_markdown(document, tmp_path / "a.md", None)

    assert all("image_descriptions" not in chunk and "image_description_details" not in chunk for chunk in chunks)
    assert any("A bar chart with three bars." in chunk["text"] for chunk in chunks)
    assert GENERATED_DESCRIPTION_LABEL not in (tmp_path / "a.md").read_text(encoding="utf-8")


# --- Markdown (G57, G59) ---------------------------------------------------------------------------------------------


def test_markdown_marks_descriptions_and_restores_the_document() -> None:
    document = _document()

    with mark_descriptions_for_markdown(document, None):
        markdown = document.export_to_markdown()

    assert f"> [{GENERATED_DESCRIPTION_LABEL} · HuggingFaceTB/SmolVLM-256M-Instruct] A bar chart with three bars." in markdown
    assert document.pictures[0].meta.description.text == "A bar chart with three bars."  # restaurado


def test_marked_description_quotes_every_line_and_omits_unknown_model() -> None:
    assert marked_description("Line one\nLine two", None) == f"> [{GENERATED_DESCRIPTION_LABEL}] Line one\n> Line two"


def test_posix_image_links_only_touches_image_destinations_under_img() -> None:
    markdown = "![Image](img\\informe\\image_000000_abc.png)\n![Image](img%5Cinforme%5Cimage_000001.png)\nRuta C:\\no\\tocar"

    assert posix_image_links(markdown) == "![Image](img/informe/image_000000_abc.png)\n![Image](img/informe/image_000001.png)\nRuta C:\\no\\tocar"


# --- Bloque conversion (L-23) ----------------------------------------------------------------------------------------


def test_document_title_is_the_first_title_or_section_header() -> None:
    assert document_title(_document()) == "Informe anual"
    untitled = DoclingDocument(name="x")
    untitled.add_text(label=DocItemLabel.PARAGRAPH, text="Sin títulos.")
    assert document_title(untitled) is None


def _scores(parse: float, ocr: float = math.nan) -> SimpleNamespace:
    return SimpleNamespace(
        parse_score=parse,
        layout_score=0.9,
        table_score=math.nan,
        ocr_score=ocr,
        mean_grade=SimpleNamespace(value="good"),
        low_grade="fair",
        mean_score=0.8,
        low_score=math.nan,
    )


def test_page_inventory_distinguishes_native_ocr_and_empty_pages() -> None:
    confidence = SimpleNamespace(pages={1: _scores(0.95), 2: _scores(math.nan, 0.88), 3: _scores(math.nan), 4: _scores(0.0, 0.7)})

    assert page_inventory(confidence, 5) == {"total": 5, "native_text": [1], "ocr": [2, 4], "without_text": [3], "unknown": [5]}


def test_page_inventory_and_confidence_accept_zero_based_pages_from_old_docling() -> None:
    confidence = SimpleNamespace(pages={0: _scores(0.95), 1: _scores(math.nan)}, **vars(_scores(0.9)))

    assert page_inventory(confidence, 2)["native_text"] == [1]
    block = confidence_block(confidence)
    assert list(block["pages"]) == ["1", "2"]
    assert block["table_score"] is None and block["low_score"] is None  # NaN → null
    assert block["mean_grade"] == "good" and block["low_grade"] == "fair"
    json.dumps(block, allow_nan=False)  # JSON válido, sin NaN


# --- Conversión completa sin modelos -----------------------------------------------------------------------------------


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


def _make_docx(path: Path) -> None:
    from docx import Document

    document = Document()
    document.add_heading("Presupuesto anual", level=1)
    document.add_paragraph("Resumen por partidas.")
    table = document.add_table(rows=1, cols=3)
    for cell, text in zip(table.rows[0].cells, ("Partida", "Importe", "Variación"), strict=True):
        cell.text = text
    for index in range(5):
        row = table.add_row().cells
        row[0].text, row[1].text, row[2].text = f"Partida {index}", f"{1000 + index},50 EUR", f"{index - 2} %"
    document.add_heading("Conclusiones", level=1)
    document.add_paragraph("El gasto se mantiene.")
    document.save(path)


def _make_xlsx(path: Path) -> None:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Ingresos"
    sheet.append(["Mes", "Importe"])
    for month in range(1, 4):
        sheet.append([f"Mes {month}", month * 100])
    other = workbook.create_sheet("Gastos")
    other.append(["Concepto", "Coste"])
    other.append(["Luz", 30])
    workbook.save(path)


def _without_time(payload: dict[str, Any]) -> dict[str, Any]:
    payload = json.loads(json.dumps(payload))
    payload["conversion"].pop("converted_at")
    return payload


#: Claves y tipos del `.json` de 2.16.0 que lee cualquier consumidor (la web 3.9.0 incluida): no cambian.
_V1_ROOT_TYPES = {
    "source_path": str,
    "title": str,
    "size_bytes": int,
    "sha256_hash": str,
    "modified_time": float,
    "ocr_required": bool,
    "chunks": list,
}


def _assert_readable_by_2_16_readers(payload: dict[str, Any]) -> None:
    for key, expected in _V1_ROOT_TYPES.items():
        assert isinstance(payload[key], expected), key
    for chunk in payload["chunks"]:
        assert isinstance(chunk["text"], str)
        assert all(isinstance(heading, str) for heading in chunk["headings"])
        assert all(isinstance(page, int) for page in chunk["page_numbers"])
        for key in ("captions", "image_descriptions"):
            assert all(isinstance(value, str) for value in chunk.get(key, []))  # la web 3.9.0 descarta lo que no es str
    assert isinstance(payload["conversion"]["format_version"], int)
    assert isinstance(payload["conversion"]["doc_organize"], str)


@pytest.mark.asyncio
async def test_docx_conversion_writes_format_2_deterministically(tmp_path: Path) -> None:
    source = tmp_path / "presupuesto.docx"
    _make_docx(source)

    async with DocumentConverter() as converter:
        first = await converter.convert_document(_metadata(source), tmp_path / "a")
        second = await converter.convert_document(_metadata(source), tmp_path / "b")

    assert first.success and second.success
    payload = json.loads(Path(first.json_path).read_text(encoding="utf-8"))
    assert _without_time(payload) == _without_time(json.loads(Path(second.json_path).read_text(encoding="utf-8")))
    _assert_readable_by_2_16_readers(payload)
    conversion = payload["conversion"]
    assert conversion["format_version"] == FORMAT_VERSION
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", conversion["converted_at"])
    assert conversion["document_title"] == "Presupuesto anual"
    assert payload["title"] == "presupuesto"  # el nombre del fichero, como antes
    assert conversion["markdown_sha256"] == hashlib.sha256(Path(first.markdown_path).read_bytes()).hexdigest()
    assert conversion["options"]["ocr"] == {"enabled": False, "engine": None, "automatic": False}
    assert conversion["confidence"] is None and conversion["pages"] is None  # no es PDF ni imagen
    assert str(tmp_path) not in json.dumps(conversion)  # sin rutas absolutas nuevas

    tables = [chunk for chunk in payload["chunks"] if "table" in chunk["labels"]]
    assert len(tables) == 1 and tables[0]["text"].startswith("| Partida | Importe | Variación |")
    markdown = Path(first.markdown_path).read_text(encoding="utf-8")
    assert _md_tables(markdown) == max(chunk["table_ordinal"] for chunk in tables)


@pytest.mark.asyncio
async def test_xlsx_conversion_names_each_sheet(tmp_path: Path) -> None:
    source = tmp_path / "hojas.xlsx"
    _make_xlsx(source)

    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(source), tmp_path / "out")

    payload = json.loads(Path(result.json_path).read_text(encoding="utf-8"))
    tables = [chunk for chunk in payload["chunks"] if "table" in chunk["labels"]]
    assert [(table["sheet"], table["page_numbers"], table["table_ordinal"]) for table in tables] == [("Ingresos", [1], 1), ("Gastos", [2], 2)]
    assert tables[0]["text"].splitlines()[0] == "| Mes | Importe |"
    assert _md_tables(Path(result.markdown_path).read_text(encoding="utf-8")) == 2


@pytest.mark.asyncio
async def test_simulated_pdf_with_described_image(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Conversión PDF simulada (sin modelos): imagen con descripción, notas de calidad y segundo pase automático de OCR."""
    source = tmp_path / "informe.pdf"
    source.write_bytes(b"%PDF-1.4 simulado")
    document = _document()
    for item in document.texts:
        item.prov = []
    confidence = SimpleNamespace(pages={1: _scores(math.nan, 0.9), 2: _scores(0.97)}, **vars(_scores(0.97, 0.9)))
    fake = SimpleNamespace(document=document, confidence=confidence, input=SimpleNamespace(format=InputFormat.PDF, page_count=2))

    async def run_docling(self: DocumentConverter, *args: Any) -> Any:
        return fake

    monkeypatch.setattr(DocumentConverter, "_run_docling", run_docling)
    async with DocumentConverter() as converter:
        result = await converter.convert_document(
            _metadata(source), tmp_path / "out", use_ocr=True, use_picture_description=True, ocr_trigger="ocr_required"
        )

    assert result.success, result.error
    payload = json.loads(Path(result.json_path).read_text(encoding="utf-8"))
    conversion = payload["conversion"]
    assert conversion["options"]["ocr"]["enabled"] is True and conversion["options"]["ocr"]["automatic"] is True
    assert conversion["options"]["ocr"]["engine"]
    assert conversion["options"]["picture_description"] == {"enabled": True, "model": "HuggingFaceTB/SmolVLM-256M-Instruct"}
    assert conversion["options"]["table_mode"] == "accurate"
    assert conversion["pages"] == {"total": 2, "native_text": [2], "ocr": [1], "without_text": [], "unknown": []}
    assert conversion["confidence"]["pages"]["1"]["parse_score"] is None
    markdown = Path(result.markdown_path).read_text(encoding="utf-8")
    assert f"> [{GENERATED_DESCRIPTION_LABEL} · HuggingFaceTB/SmolVLM-256M-Instruct] A bar chart with three bars." in markdown
    assert document.pictures[0].meta.description.text == "A bar chart with three bars."
    parsed = parse_conversion_document(payload)
    assert parsed is not None and parsed.conversion is not None and parsed.conversion.pages is not None
    assert parsed.conversion.pages.ocr == (1,) and parsed.conversion.pages.complete is True
    picture = next(chunk for chunk in parsed.chunks if "picture" in chunk.labels)
    assert picture.image_descriptions[0].model == "HuggingFaceTB/SmolVLM-256M-Instruct"
    assert "bar chart" not in parsed.text


@pytest.mark.asyncio
async def test_ocr_scheduler_marks_the_automatic_pass(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from doc_organize.converter import OCRScheduler

    seen: list[Any] = []

    async def convert(self: DocumentConverter, doc: DocumentMetadata, output_dir: Path, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return SimpleNamespace(success=True)

    monkeypatch.setattr(DocumentConverter, "convert_document", convert)
    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF")
    await OCRScheduler().process_with_ocr([_metadata(source)], tmp_path / "out")

    assert seen[0]["ocr_trigger"] == "ocr_required" and seen[0]["use_ocr"] is True
    assert "timeout_s" not in seen[0]  # como antes: solo si se indica
