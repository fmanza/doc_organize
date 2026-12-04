"""Regresion: un PDF mixto (paginas nativas + escaneadas) debe ir a la pasada con OCR.

Docling agrega `confidence.parse_score` con `np.nanquantile` sobre `confidence.pages` y descarta las
paginas `NaN`, asi que un PDF mixto tiene un global numerico. `_needs_ocr` debe mirar tambien cada pagina.
Sin Docling real: resultados simulados con la forma de `ConversionResult`/`ConfidenceReport`.
"""

import math

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from docling.datamodel.base_models import ConfidenceReport, InputFormat, PageConfidenceScores

from doc_organize import ScanCommand, ScanOptions
from doc_organize.cache import CacheManager
from doc_organize.converter import DocumentConverter
from doc_organize.core.models import ConversionResult, ConversionStatus, DocumentMetadata, ScanEventType
from doc_organize.projects import ProjectLayout

NAN = math.nan
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _docling_result(page_scores: dict[int, float], global_score: float, fmt: InputFormat = InputFormat.PDF) -> Any:
    confidence = ConfidenceReport(parse_score=global_score)
    for page_no, score in page_scores.items():
        confidence.pages[page_no] = PageConfidenceScores(parse_score=score)
    return SimpleNamespace(input=SimpleNamespace(format=fmt), confidence=confidence)


@pytest.mark.parametrize(
    ("page_scores", "global_score", "expected"),
    [
        ({1: 0.9, 2: NAN}, 0.9, True),  # mixto: el global de Docling descarta la pagina NaN
        ({1: 0.9, 2: 0.8}, 0.81, False),
        ({1: NAN, 2: NAN}, NAN, True),
        ({}, NAN, True),
    ],
    ids=["mixto", "todas-nativas", "todas-escaneadas", "sin-paginas"],
)
@pytest.mark.parametrize("fmt", [InputFormat.PDF, InputFormat.IMAGE])
def test_needs_ocr_checks_every_page(page_scores: dict[int, float], global_score: float, expected: bool, fmt: InputFormat) -> None:
    assert DocumentConverter._needs_ocr(_docling_result(page_scores, global_score, fmt)) is expected


@pytest.mark.parametrize("fmt", [InputFormat.DOCX, InputFormat.XLSX, InputFormat.HTML])
def test_needs_ocr_ignores_simple_pipeline_formats(fmt: InputFormat) -> None:
    """G39: fuera de PDF/imagen, `NaN` (global o por pagina) no implica OCR."""
    assert DocumentConverter._needs_ocr(_docling_result({1: NAN}, NAN, fmt)) is False


@pytest.mark.asyncio
async def test_scan_sends_mixed_pdf_to_ocr_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, bool]] = []

    async def _convert(self: DocumentConverter, doc: DocumentMetadata, output_dir: Path, **kwargs: Any) -> ConversionResult:
        use_ocr = bool(kwargs.get("use_ocr", False))
        name = Path(doc.full_path).name
        calls.append((name, use_ocr))
        if use_ocr:
            return ConversionResult(source_path=doc.full_path, success=True, ocr_required=False)
        scores = {1: 0.9, 2: NAN} if name.startswith("mixto") else {1: 0.9, 2: 0.85}
        docling_result = _docling_result(scores, 0.9)
        return ConversionResult(source_path=doc.full_path, success=True, ocr_required=DocumentConverter._needs_ocr(docling_result))

    monkeypatch.setattr(DocumentConverter, "convert_document", _convert)
    source = tmp_path.resolve() / "origen"
    source.mkdir()
    for name in ("mixto.pdf", "nativo.pdf"):
        (source / name).write_bytes(PDF + name.encode())
    layout = ProjectLayout(tmp_path / "p")

    events = [
        event
        async for event in ScanCommand().run_streaming(
            paths=[str(source)],
            output_dir=layout.conversion_dir,
            cache_db=layout.cache_db,
            folders_json=layout.folders_json,
            options=ScanOptions(use_ocr=True),
        )
    ]

    ocr_started = [Path(event.data["path"]).name for event in events if event.event is ScanEventType.OCR_FILE_STARTED]
    assert ocr_started == ["mixto.pdf"]
    assert [name for name, use_ocr in calls if use_ocr] == ["mixto.pdf"]
    summary = events[-1].data
    assert (summary["ocr_required"], summary["ocr_processed"]) == (1, 1)
    async with CacheManager(layout.cache_db) as cache:
        statuses = {entry.conversion_status for entry in (await cache.load_cache()).values()}
    assert statuses == {ConversionStatus.SUCCESS}
