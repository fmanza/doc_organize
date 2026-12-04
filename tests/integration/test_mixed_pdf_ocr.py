"""Integracion: un PDF mixto sintetico (pagina con capa de texto + pagina solo imagen) pide OCR.

Docling real y PDF generado en la propia prueba (sin documentos reales). Fuera del CI: requiere
`DOC_ORGANIZE_INTEGRATION=1`.
"""

import os

from pathlib import Path

import pytest

from doc_organize.converter import DocumentConverter
from doc_organize.core.models import DocumentMetadata

pytestmark = [
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.skipif(os.environ.get("DOC_ORGANIZE_INTEGRATION") != "1", reason="Docling real: DOC_ORGANIZE_INTEGRATION=1"),
]

_NATIVE_TEXT = "Pagina nativa con capa de texto de doc_organize."
_SCANNED_TEXT = "Pagina escaneada sin capa de texto"


def _make_mixed_pdf(path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    from matplotlib.backends.backend_pdf import PdfPages
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1240, 1754), color="white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default()
    draw.text((80, 300), _SCANNED_TEXT, fill="black", font=font)

    with PdfPages(path) as pdf:
        native = plt.figure(figsize=(8.27, 11.69))
        native.text(0.1, 0.7, _NATIVE_TEXT, fontsize=14)
        pdf.savefig(native)
        plt.close(native)
        scanned = plt.figure(figsize=(8.27, 11.69), dpi=150)
        scanned.figimage(np.asarray(image), resize=True)
        pdf.savefig(scanned)
        plt.close(scanned)


@pytest.mark.asyncio
async def test_mixed_pdf_requires_ocr(tmp_path: Path) -> None:
    source = tmp_path / "mixto.pdf"
    _make_mixed_pdf(source)
    stat = source.stat()
    doc = DocumentMetadata(
        full_path=str(source),
        display_name=source.name,
        extension="pdf",
        size_bytes=stat.st_size,
        modified_time=stat.st_mtime,
        sha256_hash="hash-irrelevante",
    )

    async with DocumentConverter() as converter:
        result = await converter.convert_document(doc, tmp_path / "Conversión", use_ocr=False)

    assert result.success is True
    assert result.ocr_required is True
