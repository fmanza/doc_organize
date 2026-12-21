"""Secuencia de eventos de `ScanCommand.run_streaming` (red de seguridad para dividir `_run_pipeline`).

Conversión falsa (sin Docling): fija qué eventos salen, en qué orden y con qué recuentos en `SCANNED` y `COMPLETED`
para documentos nuevos, modificados, sin cambios, en error (con reintento), con `force` y con cancelación.
"""

from pathlib import Path
from typing import Any

import pytest

from doc_organize import ScanCommand, ScanOptions
from doc_organize.converter import DocumentConverter
from doc_organize.core.models import ConversionResult, DocumentMetadata, ScanEvent, ScanEventType
from doc_organize.core.progress import CancelToken

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"

E = ScanEventType


@pytest.fixture
def converted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Convierte todo con éxito salvo `roto.pdf`, que siempre falla."""
    names: list[str] = []

    async def _convert(self: DocumentConverter, doc: DocumentMetadata, output_dir: Path, **_: Any) -> ConversionResult:
        name = Path(doc.full_path).name
        names.append(name)
        if name == "roto.pdf":
            return ConversionResult(source_path=doc.full_path, success=False, error="fallo simulado")
        return ConversionResult(source_path=doc.full_path, success=True)

    monkeypatch.setattr(DocumentConverter, "convert_document", _convert)
    return names


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path.resolve() / "origen"
    folder.mkdir()
    for name in ("a.pdf", "b.pdf", "roto.pdf"):
        (folder / name).write_bytes(PDF + name.encode())
    return folder


async def _scan(tmp_path: Path, source: Path, *, force: bool = False, cancel_token: CancelToken | None = None) -> list[ScanEvent]:
    events: list[ScanEvent] = []
    async for event in ScanCommand().run_streaming(
        paths=[str(source)],
        output_dir=tmp_path / "salida",
        cache_db=tmp_path / "cache.db",
        folders_json=tmp_path / "folders.json",
        options=ScanOptions(use_ocr=False, use_gpu=False, force=force),
        cancel_token=cancel_token,
    ):
        events.append(event)
        if cancel_token is not None and event.event == E.FILE_CONVERTED:
            cancel_token.cancel()
    return events


def _types(events: list[ScanEvent]) -> list[ScanEventType]:
    return [event.event for event in events]


def _scanned(events: list[ScanEvent]) -> dict[str, Any]:
    data = events[1].data
    return {key: data[key] for key in ("scanned", "new", "modified", "unchanged", "to_process")}


@pytest.mark.asyncio
async def test_first_scan_converts_everything_in_order(tmp_path: Path, source: Path, converted: list[str]) -> None:
    events = await _scan(tmp_path, source)

    assert _types(events) == [E.STARTED, E.SCANNED, *[E.FILE_STARTED, E.FILE_CONVERTED] * 3, E.COMPLETED]
    assert _scanned(events) == {"scanned": 3, "new": 3, "modified": 0, "unchanged": 0, "to_process": 3}
    assert events[1].data["warnings"] == []
    assert [event.data["index"] for event in events if event.event == E.FILE_STARTED] == [1, 2, 3]
    assert sorted(converted) == ["a.pdf", "b.pdf", "roto.pdf"]
    summary = events[-1].data
    assert (summary["converted"], summary["conversion_errors"], summary["error_retries"]) == (2, 1, 0)


@pytest.mark.asyncio
async def test_rescan_converts_new_modified_and_retries_errors(tmp_path: Path, source: Path, converted: list[str]) -> None:
    await _scan(tmp_path, source)
    converted.clear()
    (source / "a.pdf").write_bytes(PDF + b"cambiado")
    (source / "c.pdf").write_bytes(PDF + b"c")

    events = await _scan(tmp_path, source)

    assert _types(events) == [E.STARTED, E.SCANNED, *[E.FILE_STARTED, E.FILE_CONVERTED] * 3, E.COMPLETED]
    assert _scanned(events) == {"scanned": 4, "new": 1, "modified": 1, "unchanged": 2, "to_process": 3}
    assert sorted(converted) == ["a.pdf", "c.pdf", "roto.pdf"]  # b.pdf no cambió; roto.pdf se reintenta
    assert events[-1].data["error_retries"] == 1


@pytest.mark.asyncio
async def test_rescan_without_changes_converts_only_the_error(tmp_path: Path, source: Path, converted: list[str]) -> None:
    await _scan(tmp_path, source)
    converted.clear()

    events = await _scan(tmp_path, source)

    assert _types(events) == [E.STARTED, E.SCANNED, E.FILE_STARTED, E.FILE_CONVERTED, E.COMPLETED]
    assert _scanned(events) == {"scanned": 3, "new": 0, "modified": 0, "unchanged": 3, "to_process": 1}
    assert converted == ["roto.pdf"]


@pytest.mark.asyncio
async def test_force_treats_everything_as_new_and_forgets_deleted_files(tmp_path: Path, source: Path, converted: list[str]) -> None:
    await _scan(tmp_path, source)
    converted.clear()
    (source / "b.pdf").unlink()

    events = await _scan(tmp_path, source, force=True)

    assert _types(events) == [E.STARTED, E.SCANNED, *[E.FILE_STARTED, E.FILE_CONVERTED] * 2, E.COMPLETED]
    assert _scanned(events) == {"scanned": 2, "new": 2, "modified": 0, "unchanged": 0, "to_process": 2}
    assert sorted(converted) == ["a.pdf", "roto.pdf"]


@pytest.mark.asyncio
async def test_cancel_stops_after_current_document_and_keeps_it(tmp_path: Path, source: Path, converted: list[str]) -> None:
    events = await _scan(tmp_path, source, cancel_token=CancelToken())

    assert _types(events) == [E.STARTED, E.SCANNED, E.FILE_STARTED, E.FILE_CONVERTED, E.CANCELLED]
    assert len(converted) == 1
    # El orden de conversión no está fijado: si el cancelado fue `roto.pdf`, se guardó como error y se reintenta.
    first = converted.pop()
    expected = 3 if first == "roto.pdf" else 2

    resumed = await _scan(tmp_path, source)

    assert _scanned(resumed)["to_process"] == expected  # lo convertido antes de cancelar quedó en la caché
    assert len(converted) == expected
    assert (first in converted) == (first == "roto.pdf")
