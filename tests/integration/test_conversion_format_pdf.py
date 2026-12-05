"""Integración: formato 2 del `.json` con Docling real sobre PDF sintéticos nativo, escaneado y mixto (2.17.0, L-23).

PDF generados en la propia prueba (sin documentos reales). Fuera del CI: requiere `DOC_ORGANIZE_INTEGRATION=1` y los
modelos de Docling (layout, tablas y OCR).
"""

import json
import os

from pathlib import Path
from typing import Any

import pytest

from doc_organize.context.conversion_document import parse_conversion_document
from doc_organize.context.document_properties import count_pages
from doc_organize.converter import DocumentConverter
from doc_organize.core.models import DocumentMetadata
from tests.integration.test_mixed_pdf_ocr import _make_mixed_pdf

pytestmark = [
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.skipif(os.environ.get("DOC_ORGANIZE_INTEGRATION") != "1", reason="Docling real: DOC_ORGANIZE_INTEGRATION=1"),
]


def _make_scanned_pdf(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    pages = []
    for number in (1, 2):
        image = Image.new("RGB", (1240, 1754), "white")
        draw = ImageDraw.Draw(image)
        try:
            font = ImageFont.truetype("arial.ttf", 48)
        except OSError:
            font = ImageFont.load_default()
        draw.text((80, 300), f"Pagina escaneada {number} sin capa de texto", fill="black", font=font)
        pages.append(image)
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=150)


def _make_native_pdf(path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from matplotlib.backends.backend_pdf import PdfPages

    with PdfPages(path) as pdf:
        for number in (1, 2):
            figure = plt.figure(figsize=(8.27, 11.69))
            figure.text(0.1, 0.7, f"Pagina nativa {number} con capa de texto.", fontsize=14)
            pdf.savefig(figure)
            plt.close(figure)


def _metadata(path: Path) -> DocumentMetadata:
    stat = path.stat()
    return DocumentMetadata(
        full_path=str(path), display_name=path.name, extension="pdf", size_bytes=stat.st_size, modified_time=stat.st_mtime, sha256_hash="b" * 64
    )


async def _convert(path: Path, out: Path, *, use_ocr: bool) -> dict[str, Any]:
    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(path), out, use_ocr=use_ocr, ocr_trigger="ocr_required" if use_ocr else "requested")
    assert result.success, result.error
    payload: dict[str, Any] = json.loads(Path(result.json_path).read_text(encoding="utf-8"))
    return payload


@pytest.mark.asyncio
async def test_native_pdf_pages_have_native_text(tmp_path: Path) -> None:
    source = tmp_path / "nativo.pdf"
    _make_native_pdf(source)

    payload = await _convert(source, tmp_path / "out", use_ocr=False)

    assert payload["conversion"]["pages"] == {"total": 2, "native_text": [1, 2], "ocr": [], "without_text": [], "unknown": []}
    assert payload["conversion"]["confidence"]["parse_score"] is not None
    assert count_pages(source) == 2
    json.dumps(payload, allow_nan=False)


@pytest.mark.asyncio
async def test_scanned_pdf_without_and_with_ocr(tmp_path: Path) -> None:
    source = tmp_path / "escaneado.pdf"
    _make_scanned_pdf(source)

    without = await _convert(source, tmp_path / "sin", use_ocr=False)
    with_ocr = await _convert(source, tmp_path / "con", use_ocr=True)

    assert without["conversion"]["pages"]["without_text"] == [1, 2]
    assert without["conversion"]["options"]["ocr"]["enabled"] is False
    assert with_ocr["conversion"]["pages"]["ocr"] == [1, 2]
    assert with_ocr["conversion"]["options"]["ocr"] == {**with_ocr["conversion"]["options"]["ocr"], "enabled": True, "automatic": True}
    document = parse_conversion_document(with_ocr)
    assert document is not None and document.conversion is not None and document.conversion.pages is not None
    assert document.conversion.pages.complete


@pytest.mark.asyncio
async def test_mixed_pdf_inventory_tells_native_from_ocr_pages(tmp_path: Path) -> None:
    source = tmp_path / "mixto.pdf"
    _make_mixed_pdf(source)

    without = await _convert(source, tmp_path / "sin", use_ocr=False)
    with_ocr = await _convert(source, tmp_path / "con", use_ocr=True)

    assert (without["conversion"]["pages"]["native_text"], without["conversion"]["pages"]["without_text"]) == ([1], [2])
    assert (with_ocr["conversion"]["pages"]["native_text"], with_ocr["conversion"]["pages"]["ocr"]) == ([1], [2])
    assert all(chunk["id"] and chunk["labels"] for chunk in with_ocr["chunks"])
