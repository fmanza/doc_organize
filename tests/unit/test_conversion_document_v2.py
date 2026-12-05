"""Lectura del `.json` de conversión en el formato 2 y en los anteriores, y `count_pages` (2.17.0, L-23/L-24)."""

import threading

from pathlib import Path
from typing import Any

import pypdfium2

from doc_organize.context.conversion_document import ConversionChunk, ImageDescription, PageInventory, parse_conversion_document
from doc_organize.context.document_properties import count_pages

#: `.json` tal como lo escribía 2.16.0 (formato 1): descripciones también dentro de `text`, tablas en tripletas.
V1 = {
    "source_path": "Informes/a.pdf",
    "title": "a",
    "size_bytes": 10,
    "sha256_hash": "abc",
    "modified_time": 1.0,
    "ocr_required": False,
    "chunks": [
        {"text": "Portada", "headings": [], "page_numbers": [1]},
        {
            "text": "Figura 1 A bar chart.",
            "headings": ["1. Datos"],
            "page_numbers": [2],
            "captions": ["Figura 1"],
            "image_descriptions": ["A bar chart."],
        },
        {"text": "Partida 0, Importe = 5.", "headings": ["1. Datos"], "page_numbers": [2]},
    ],
}

V2_CHUNK: dict[str, Any] = {
    "text": "| Mes | Importe |\n| - | - |\n| Enero | 100 |",
    "headings": [],
    "page_numbers": [1],
    "id": "#/tables/0",
    "labels": ["table"],
    "table_ordinal": 1,
    "sheet": "Ingresos",
    "image_descriptions": ["A chart."],
    "image_description_details": [{"text": "A chart.", "model": "SmolVLM", "picture": "#/pictures/0"}],
}

V2 = {
    **V1,
    "conversion": {
        "format_version": 2,
        "doc_organize": "2.17.0",
        "docling": "2.145.0",
        "converted_at": "2026-12-05T10:00:00Z",
        "document_title": "Informe anual",
        "markdown_sha256": "f" * 64,
        "options": {"ocr": {"enabled": True, "engine": "rapidocr", "automatic": True}},
        "confidence": {"mean_grade": "good", "pages": {"1": {"parse_score": None}}},
        "pages": {"total": 3, "native_text": [1], "ocr": [2], "without_text": [3], "unknown": []},
    },
    "chunks": [V2_CHUNK],
}


def test_format_1_json_is_read_without_inventing_anything() -> None:
    document = parse_conversion_document(V1)

    assert document is not None
    assert document.format_version is None and document.conversion is None and document.document_title is None
    portada, figura, tabla = document.chunks
    assert portada == ConversionChunk("Portada", page_numbers=(1,))
    assert figura.captions == ("Figura 1",) and figura.image_descriptions == (ImageDescription("A bar chart."),)
    assert figura.id is None and figura.labels == () and not tabla.is_table
    assert document.text == "Portada Figura 1 A bar chart. Partida 0, Importe = 5."  # como en 2.16.0


def test_format_2_json_exposes_identity_tables_descriptions_and_conversion_block() -> None:
    document = parse_conversion_document(V2)

    assert document is not None and document.conversion is not None
    chunk = document.chunks[0]
    assert (chunk.id, chunk.labels, chunk.table_ordinal, chunk.sheet, chunk.is_table) == ("#/tables/0", ("table",), 1, "Ingresos", True)
    assert chunk.image_descriptions == (ImageDescription("A chart.", "SmolVLM", "#/pictures/0"),)
    assert document.format_version == 2 and document.document_title == "Informe anual"
    info = document.conversion
    assert (info.doc_organize, info.docling, info.converted_at, info.markdown_sha256) == ("2.17.0", "2.145.0", "2026-12-05T10:00:00Z", "f" * 64)
    assert info.pages == PageInventory(total=3, native_text=(1,), ocr=(2,), without_text=(3,))
    assert info.pages.complete is False
    assert info.options["ocr"]["automatic"] is True
    assert info.confidence is not None and info.confidence["mean_grade"] == "good"


def test_malformed_values_become_none_or_empty() -> None:
    payload = {
        "title": "x",
        "conversion": {"format_version": True, "pages": {"total": "3"}, "options": "no"},
        "chunks": [
            {
                "text": "a",
                "headings": "no es lista",
                "page_numbers": [0, -1, True, 2, 2],
                "id": 7,
                "table_ordinal": "1",
                "image_description_details": [{"model": "m"}],
            }
        ],
    }

    document = parse_conversion_document(payload)

    assert document is not None and document.conversion is not None
    assert document.conversion.format_version is None and document.conversion.pages is None and dict(document.conversion.options) == {}
    assert document.chunks[0] == ConversionChunk("a", page_numbers=(2,))


def _pdf(path: Path, pages: int) -> Path:
    pdf = pypdfium2.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(595, 842)
    pdf.save(path)
    pdf.close()
    return path


def test_count_pages_counts_pdf_pages_and_never_raises(tmp_path: Path) -> None:
    damaged = tmp_path / "danado.pdf"
    damaged.write_bytes(b"%PDF-1.4\nbasura")
    text = tmp_path / "nota.txt"
    text.write_text("hola", encoding="utf-8")

    assert count_pages(_pdf(tmp_path / "tres.pdf", 3)) == 3
    assert count_pages(str(tmp_path / "tres.pdf")) == 3
    assert count_pages(damaged) is None
    assert count_pages(text) is None
    assert count_pages(tmp_path / "no-existe.pdf") is None
    assert count_pages(tmp_path) is None


def test_count_pages_waits_for_the_pdfium_lock_shared_with_docling(tmp_path: Path) -> None:
    """G67: mientras Docling tiene el cerrojo de PDFium, `count_pages` espera (nunca dos llamadas a PDFium a la vez)."""
    from docling.utils.locks import pypdfium2_lock

    path = _pdf(tmp_path / "dos.pdf", 2)
    result: list[int | None] = []
    worker = threading.Thread(target=lambda: result.append(count_pages(path)))
    with pypdfium2_lock:
        worker.start()
        worker.join(0.3)
        assert worker.is_alive() and result == []
    worker.join(10)
    assert result == [2]
