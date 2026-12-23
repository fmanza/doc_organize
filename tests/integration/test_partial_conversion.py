"""Límites con Docling real (3.6.0): un PDF que no da tiempo a convertir entero se guarda a medias y no deja hilos."""

import asyncio
import json
import os
import threading

from pathlib import Path

import pytest

from doc_organize.converter import DocumentConverter
from doc_organize.core.models import DocumentMetadata

pytestmark = [
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.skipif(os.environ.get("DOC_ORGANIZE_INTEGRATION") != "1", reason="Docling real: DOC_ORGANIZE_INTEGRATION=1"),
]

PAGES = 60


@pytest.fixture(scope="module")
def pdf(tmp_path_factory: pytest.TempPathFactory) -> DocumentMetadata:
    from PIL import Image, ImageDraw

    images = []
    for number in range(1, PAGES + 1):
        image = Image.new("RGB", (1240, 1754), "white")
        for line in range(20):
            ImageDraw.Draw(image).text((100, 100 + 70 * line), f"Página {number} línea {line}", fill="black", font_size=30)
        images.append(image)
    path = tmp_path_factory.mktemp("pdf") / "escaneado.pdf"
    images[0].save(path, save_all=True, append_images=images[1:])
    return DocumentMetadata(
        full_path=str(path), display_name=path.name, extension="pdf", size_bytes=path.stat().st_size, modified_time=0.0, sha256_hash="0" * 64
    )


@pytest.mark.asyncio
async def test_time_limit_keeps_the_converted_pages(pdf: DocumentMetadata, tmp_path: Path) -> None:
    async with DocumentConverter() as converter:
        result = await converter.convert_document(pdf, tmp_path, timeout_s=15)
        await asyncio.sleep(3)  # lo que tarde en parar el último lote
        working = [thread.name for thread in threading.enumerate() if thread.name.startswith(("PageProducer", "Stage-"))]

    assert result.success and result.partial, result.error
    assert result.partial_reason is not None and f"de {PAGES} páginas" in result.partial_reason and "tiempo" in result.partial_reason
    pages = json.loads(Path(result.json_path or "").read_text(encoding="utf-8"))["conversion"]["pages"]
    assert 0 < len(pages["unknown"]) < PAGES
    assert working == []


@pytest.mark.asyncio
async def test_page_limit_rejects_the_document(pdf: DocumentMetadata, tmp_path: Path) -> None:
    async with DocumentConverter() as converter:
        result = await converter.convert_document(pdf, tmp_path, max_pages=PAGES - 1)

    assert result.error == f"Supera el límite de entrada: el documento tiene {PAGES} páginas y el máximo es {PAGES - 1}"
    assert list(tmp_path.iterdir()) == []
