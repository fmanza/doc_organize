"""Conversiones a medias, límites de entrada y escritura atómica (3.6.0). Docling simulado: sin modelos."""

import json
import math
import sqlite3
import time

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from docling.datamodel.base_models import InputFormat
from docling.document_converter import DocumentConverter as DoclingConverter
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.labels import DocItemLabel

import doc_organize.converter.converter as converter_module

from doc_organize import ScanCommand, ScanOptions
from doc_organize.cache import CacheManager
from doc_organize.context.conversion_document import parse_conversion_document
from doc_organize.converter import DocumentConverter, OCRScheduler
from doc_organize.converter.conversion_format import clean_error_message, conversion_outcome
from doc_organize.core.models import CacheEntry, ConversionResult, ConversionStatus, DocumentMetadata, DocumentStatus
from doc_organize.projects import ProjectLayout


def _error(message: str, page: int | None = None, category: str = "timeout") -> SimpleNamespace:
    return SimpleNamespace(error_message=message, page_no=page, category=SimpleNamespace(value=category))


def _docling_result(*, pages: list[int], total: int, status: str = "partial_success", errors: list[Any] | None = None) -> SimpleNamespace:
    document = DoclingDocument(name="informe")
    document.add_text(label=DocItemLabel.TEXT, text="Texto convertido")
    scores = {number: SimpleNamespace(parse_score=1.0 if number in pages else math.nan, ocr_score=math.nan) for number in range(1, total + 1)}
    return SimpleNamespace(
        document=document,
        status=SimpleNamespace(value=status),
        errors=errors or [],
        pages=[SimpleNamespace(page_no=number) for number in pages],
        confidence=SimpleNamespace(pages=scores, parse_score=1.0, ocr_score=math.nan),
        input=SimpleNamespace(format=InputFormat.PDF, page_count=total),
    )


def _metadata(path: Path) -> DocumentMetadata:
    return DocumentMetadata(
        full_path=str(path),
        display_name=path.name,
        extension=path.suffix[1:],
        size_bytes=path.stat().st_size,
        modified_time=0.0,
        sha256_hash="0" * 64,
    )


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    path = tmp_path.resolve() / "origen" / "informe.pdf"
    path.parent.mkdir()
    path.write_bytes(b"%PDF-1.4 simulado")
    return path


def _simulate(monkeypatch: pytest.MonkeyPatch, result: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def convert(self: DoclingConverter, source: str, **kwargs: Any) -> Any:
        calls.append(kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(DoclingConverter, "convert", convert)
    return calls


# --- Conversión parcial --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_partial_conversion_is_reported_with_the_missing_pages(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    errors = [_error("document timeout exceeded", page) for page in (4, 5, 6, 10)]
    _simulate(monkeypatch, _docling_result(pages=[1, 2, 3, 7, 8, 9], total=10, errors=errors))

    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(pdf), tmp_path / "out")

    assert (result.success, result.partial, result.error) == (True, True, None)
    assert result.partial_reason == "Faltan 4 de 10 páginas (4-6, 10): se agotó el tiempo máximo"
    assert result.ocr_required is False  # las páginas sin convertir no dicen si tienen texto
    payload = json.loads(Path(result.json_path or "").read_text(encoding="utf-8"))
    conversion = payload["conversion"]
    assert conversion["status"] == "partial_success" and conversion["format_version"] == 2
    assert conversion["errors"][0] == {"page": 4, "category": "timeout", "message": "document timeout exceeded"}
    assert conversion["pages"]["unknown"] == [4, 5, 6, 10] and conversion["pages"]["without_text"] == []
    parsed = parse_conversion_document(payload)
    assert parsed is not None and parsed.conversion is not None
    assert parsed.conversion.status == "partial_success" and len(parsed.conversion.errors) == 4


@pytest.mark.asyncio
async def test_complete_conversion_is_not_partial(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    _simulate(monkeypatch, _docling_result(pages=[1, 2], total=2, status="success"))

    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(pdf), tmp_path / "out")

    assert (result.success, result.partial, result.partial_reason) == (True, False, None)
    conversion = json.loads(Path(result.json_path or "").read_text(encoding="utf-8"))["conversion"]
    assert (conversion["status"], conversion["errors"]) == ("success", [])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("errors", "expected"),
    [([_error("document timeout exceeded", 1)], "tiempo máximo"), ([_error("modelo roto", 1, "inference_failure")], "modelo roto")],
)
async def test_partial_without_any_page_is_an_error(
    monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path, errors: list[Any], expected: str
) -> None:
    _simulate(monkeypatch, _docling_result(pages=[], total=3, errors=errors))

    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(pdf), tmp_path / "out", timeout_s=5)

    assert (result.success, result.partial) == (False, False)
    assert result.error is not None and expected in result.error
    assert not (tmp_path / "out").exists()


def test_partial_with_every_page_reports_the_error() -> None:
    outcome = conversion_outcome(_docling_result(pages=[1, 2], total=2, errors=[_error("separadores sin leer", None, "unknown")]))

    assert (outcome.partial, outcome.missing_pages, outcome.nothing_converted) == (True, (), False)
    assert outcome.reason == "Docling anotó errores al convertir: separadores sin leer"


@pytest.mark.parametrize(
    "path", ["/srv/datos/a.pdf", "C:\\datos\\a.pdf", "\\\\nas.example.internal\\datos\\a.pdf", "'/srv/mis datos/a.pdf'", '"C:\\mis datos\\a.pdf"']
)
def test_error_messages_do_not_keep_paths(path: str) -> None:
    cleaned = clean_error_message(f"No se pudo abrir {path} (página 3)")

    assert "datos" not in cleaned and "a.pdf" not in cleaned
    assert cleaned.startswith("No se pudo abrir") and cleaned.endswith("(página 3)")


def test_error_messages_are_one_short_line() -> None:
    assert clean_error_message("uno\n  dos") == "uno dos"
    assert len(clean_error_message("x" * 1000)) == 300
    assert clean_error_message("processed 0/12 pages, y/o nada") == "processed 0/12 pages, y/o nada"


# --- Límites -------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_time_limit_is_applied_by_docling_only_to_pdf_and_images(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    _simulate(monkeypatch, _docling_result(pages=[1], total=1, status="success"))
    page = tmp_path / "nota.html"
    page.write_text("<p>hola</p>", encoding="utf-8")

    async with DocumentConverter() as converter:
        await converter.convert_document(_metadata(pdf), tmp_path / "out", timeout_s=30)
        await converter.convert_document(_metadata(page), tmp_path / "out", timeout_s=30)
        limits = {mode.document_timeout_s: options.document_timeout for mode, options in converter._pipeline_options.items()}

    assert limits == {30: 30, None: None}


@pytest.mark.asyncio
async def test_watchdog_stops_waiting_if_docling_ignores_its_limit(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    monkeypatch.setattr(converter_module, "_WATCHDOG_MARGIN_S", 0.05)
    monkeypatch.setattr(DoclingConverter, "convert", lambda self, source: time.sleep(0.5))

    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(pdf), tmp_path / "out", timeout_s=0.05)

    assert result.success is False and result.error is not None and "tiempo máximo" in result.error


@pytest.mark.asyncio
async def test_page_limit_reaches_docling_and_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    message = f"Conversion failed for: {pdf} with status: failure. Errors: Document has 12 pages, exceeding the max_num_pages limit of 5."
    calls = _simulate(monkeypatch, RuntimeError(message))

    async with DocumentConverter() as converter:
        result = await converter.convert_document(_metadata(pdf), tmp_path / "out", max_pages=5)
        await converter.convert_document(_metadata(pdf), tmp_path / "out")

    assert calls == [{"max_num_pages": 5}, {}]  # sin límite, la llamada de siempre
    assert result.error == "Supera el límite de entrada: el documento tiene 12 páginas y el máximo es 5"


@pytest.mark.asyncio
async def test_size_limit_does_not_open_the_document(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    calls = _simulate(monkeypatch, _docling_result(pages=[1], total=1, status="success"))
    big = _metadata(pdf).model_copy(update={"size_bytes": 3 * 1_048_576 + 1})

    async with DocumentConverter() as converter:
        rejected = await converter.convert_document(big, tmp_path / "out", max_file_size_mb=3)
        accepted = await converter.convert_document(big, tmp_path / "out", max_file_size_mb=4)

    assert rejected.error == "Supera el límite de entrada: el documento ocupa 3.0 MB y el máximo es 3 MB"
    assert accepted.success is True and len(calls) == 1


async def _scan(layout: ProjectLayout, root: Path, **options: Any) -> Any:
    return await ScanCommand().run(
        [str(root)], layout.conversion_dir, layout.cache_db, layout.folders_json, options=ScanOptions(use_ocr=False, **options)
    )


@pytest.mark.asyncio
async def test_documents_over_the_limit_are_converted_after_raising_it(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    _simulate(monkeypatch, _docling_result(pages=[1], total=1, status="success"))
    pdf.write_bytes(b"%PDF-1.4" + b"0" * 1_100_000)

    for _ in range(5):  # más que MAX_AUTO_ERROR_RETRIES
        summary = await _scan(layout, pdf.parent, max_file_size_mb=1)
    assert (summary.conversion_errors, summary.error_retries_capped) == (1, 0)

    assert (await _scan(layout, pdf.parent, max_file_size_mb=2)).converted == 1


@pytest.mark.asyncio
async def test_scan_records_partial_conversions(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    _simulate(monkeypatch, _docling_result(pages=[1], total=3, errors=[_error("document timeout exceeded", 2)]))

    summary = await _scan(layout, pdf.parent)
    again = await _scan(layout, pdf.parent)

    assert (summary.converted, summary.partial) == (1, 1) and "a medias" in summary.render()
    assert (again.converted, again.partial) == (0, 0)  # no se reintenta sola
    async with CacheManager(layout.cache_db, read_only=True) as cache:
        (entry,) = await cache.load_cache_page(10, 0, partial=True)
        assert (entry.partial, entry.conversion_status) == (True, ConversionStatus.SUCCESS)
        assert (await cache.count_entries(partial=True), await cache.count_entries(partial=False)) == (1, 0)


# --- Opciones de OCR -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "kind", "backend", "batch"),
    [
        ({"use_ocr": True}, "auto", None, 4),
        ({"use_ocr": True, "use_gpu": True}, "easyocr", None, 4),
        ({"use_ocr": True, "ocr_engine": "rapidocr"}, "rapidocr", "onnxruntime", 4),
        ({"use_ocr": True, "use_gpu": True, "ocr_engine": "rapidocr", "ocr_backend": "torch"}, "rapidocr", "torch", 4),
        ({"use_ocr": True, "ocr_engine": "easyocr", "ocr_batch_size": 16}, "easyocr", None, 16),
        ({"use_ocr": True, "use_gpu": True, "ocr_engine": "auto"}, "auto", None, 4),
    ],
)
async def test_ocr_options_reach_docling(arguments: dict[str, Any], kind: str, backend: str | None, batch: int) -> None:
    async with DocumentConverter() as converter:
        docling = converter._get_docling(**arguments)

    options = docling.format_to_options[InputFormat.PDF].pipeline_options
    assert (options.ocr_options.kind, getattr(options.ocr_options, "backend", None), options.ocr_batch_size) == (kind, backend, batch)


@pytest.mark.parametrize("options", [{"ocr_backend": "torch"}, {"ocr_engine": "easyocr", "ocr_backend": "torch"}, {"ocr_batch_size": 0}])
def test_incompatible_ocr_options_are_rejected(options: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="ocr_"):
        ScanOptions(**options)


@pytest.mark.parametrize("options", [{"max_pages": 0}, {"max_file_size_mb": 0}])
def test_limits_must_be_positive(options: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        ScanOptions(**options)


@pytest.mark.asyncio
async def test_every_option_reaches_both_passes(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []

    async def convert(self: DocumentConverter, doc: DocumentMetadata, output_dir: Path, **kwargs: Any) -> ConversionResult:
        calls.append(kwargs)
        return ConversionResult(source_path=doc.full_path, success=True, ocr_required=len(calls) == 1)

    monkeypatch.setattr(DocumentConverter, "convert_document", convert)
    layout = ProjectLayout(tmp_path / "p")
    shared = {"max_pages": 9, "max_file_size_mb": 8}
    ocr = {"ocr_engine": "rapidocr", "ocr_backend": "torch", "ocr_batch_size": 2}
    options = ScanOptions(extension_in_output=True, **shared, **ocr)  # type: ignore[arg-type]
    await ScanCommand().run([str(pdf.parent)], layout.conversion_dir, layout.cache_db, layout.folders_json, options=options)

    first, second = calls
    assert {"include_extension": True, **shared}.items() <= first.items() and not ocr.keys() & first.keys()
    assert {"include_extension": True, **shared, **ocr}.items() <= second.items()


@pytest.mark.asyncio
async def test_scheduler_keeps_the_usual_call_by_default(monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []

    async def convert(self: DocumentConverter, doc: DocumentMetadata, output_dir: Path, **kwargs: Any) -> ConversionResult:
        seen.append(kwargs)
        return ConversionResult(source_path=doc.full_path, success=True)

    monkeypatch.setattr(DocumentConverter, "convert_document", convert)
    await OCRScheduler().process_with_ocr([_metadata(pdf)], tmp_path / "out")

    assert not {"include_extension", "max_pages", "max_file_size_mb", "ocr_engine", "ocr_backend", "ocr_batch_size"} & seen[0].keys()


# --- Escritura atómica ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("extract_images", [False, True])
@pytest.mark.parametrize("failing", [".md", ".json"])
async def test_interrupted_write_keeps_the_previous_file(
    monkeypatch: pytest.MonkeyPatch, pdf: Path, tmp_path: Path, extract_images: bool, failing: str
) -> None:
    _simulate(monkeypatch, _docling_result(pages=[1], total=1, status="success"))
    output = tmp_path / "out"
    async with DocumentConverter() as converter:
        await converter.convert_document(_metadata(pdf), output, extract_images=extract_images)
        before = (output / f"informe{failing}").read_bytes()
        replace = converter_module.write_text_atomic.__globals__["os"].replace

        def _cut(source: str, target: Path) -> None:
            if Path(target).suffix == failing:
                raise OSError("disco lleno")
            replace(source, target)

        monkeypatch.setattr("doc_organize.utils.atomic_write.os.replace", _cut)
        result = await converter.convert_document(_metadata(pdf), output, extract_images=extract_images)

    assert result.success is False
    assert (output / f"informe{failing}").read_bytes() == before
    assert sorted(path.name for path in output.iterdir() if path.is_file()) == ["informe.json", "informe.md"]


# --- Caché ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_from_3_5_is_migrated_and_read(tmp_path: Path) -> None:
    database = tmp_path / "cache.db"
    entry = CacheEntry(
        file_path="/d/a.pdf", sha256_hash="0" * 64, timestamp=1.0, status=DocumentStatus.NEW, conversion_status=ConversionStatus.SUCCESS
    )
    async with CacheManager(database) as cache:
        await cache.save_entries([entry])
    connection = sqlite3.connect(database)
    connection.execute("ALTER TABLE cache_entries DROP COLUMN partial")
    connection.commit()
    connection.close()

    async with CacheManager(database, read_only=True) as cache:
        assert (await cache.load_cache())["/d/a.pdf"].partial is None
        assert (await cache.count_entries(partial=True), await cache.count_entries(partial=False)) == (0, 1)
    async with CacheManager(database) as cache:
        await cache.save_entries([entry.model_copy(update={"partial": True})])
        assert (await cache.count_entries(partial=True), await cache.count_entries(partial=False)) == (1, 0)
