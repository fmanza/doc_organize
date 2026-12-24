"""`ScanOptions.repair_outputs` (4.3.0): rehacer solo lo que ha perdido su salida.

La conversión es la real de Docling con HTML, que no usa modelos; la de PDF va simulada.
"""

import json
import os
import shutil

from pathlib import Path
from typing import Any

import pytest

import doc_organize.scan._broken_outputs as module

from doc_organize.converter import DocumentConverter
from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentMetadata, DocumentStatus, ScanEvent, ScanEventType, ScanOptions
from doc_organize.projects import ProjectLayout
from doc_organize.projects.layout import resolve_output_paths
from doc_organize.scan import ScanCommand
from doc_organize.scan.scan_command import ScanSummary

pytestmark = pytest.mark.asyncio


@pytest.fixture
def layout(tmp_path: Path) -> ProjectLayout:
    return ProjectLayout(tmp_path / "proyecto")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path.resolve() / "origen"
    (folder / "sub").mkdir(parents=True)
    for name in ("a", "b", "sub/c"):
        (folder / f"{name}.html").write_text(f"<html><body><h1>{name}</h1><p>texto de {name}</p></body></html>", encoding="utf-8")
    return folder


async def _scan(layout: ProjectLayout, source: Path, **options: Any) -> tuple[ScanSummary, list[str], list[str]]:
    """Resumen, avisos y nombres de lo convertido."""
    events: list[ScanEvent] = [
        event
        async for event in ScanCommand().run_streaming(
            [str(source)], layout.conversion_dir, layout.cache_db, layout.folders_json, options=ScanOptions(**{"use_ocr": False} | options)
        )
    ]
    warnings = next(event.data["warnings"] for event in events if event.event is ScanEventType.SCANNED)
    converted = sorted(Path(event.data["path"]).name for event in events if event.event is ScanEventType.FILE_CONVERTED)
    return ScanSummary(**events[-1].data), warnings, converted


def _tree(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _damage(path: Path, how: str) -> None:
    data = path.read_bytes()
    if how == "borrado":
        path.unlink()
    else:
        path.write_bytes({"vacio": b"", "cortado": data[: len(data) // 2], "ceros": bytes(len(data))}[how])


@pytest.mark.parametrize(
    ("suffix", "how"),
    [(".md", "borrado"), (".md", "vacio"), (".json", "borrado"), (".json", "vacio"), (".json", "cortado"), (".json", "ceros")],
)
async def test_only_the_broken_document_is_converted_again(layout: ProjectLayout, source: Path, suffix: str, how: str) -> None:
    await _scan(layout, source)
    before = _tree(layout.conversion_dir)
    _damage(layout.conversion_dir / f"a{suffix}", how)

    summary, warnings, converted = await _scan(layout, source, repair_outputs=True)

    assert converted == ["a.html"]
    assert (summary.broken_outputs, summary.converted, summary.unchanged) == (1, 1, 3)
    assert len(warnings) == 1 and "a.html" in warnings[0]
    assert "salida perdida o dañada: 1" in summary.render()
    after = _tree(layout.conversion_dir)
    assert after.keys() == before.keys()
    assert after["a.md"] == before["a.md"]
    assert (await _scan(layout, source, repair_outputs=True))[2] == []


async def test_without_the_option_nothing_changes(layout: ProjectLayout, source: Path) -> None:
    await _scan(layout, source)
    (layout.conversion_dir / "a.md").unlink()
    summary, warnings, converted = await _scan(layout, source)
    assert (summary.broken_outputs, warnings, converted) == (0, [], [])


async def test_healthy_outputs_are_not_touched(layout: ProjectLayout, source: Path) -> None:
    await _scan(layout, source)
    (layout.conversion_dir / "a.md").write_text("corregido a mano", encoding="utf-8")
    summary, warnings, converted = await _scan(layout, source, repair_outputs=True)
    assert (summary.broken_outputs, warnings, converted) == (0, [], [])


async def test_a_document_without_text_is_not_converted_forever(layout: ProjectLayout, source: Path) -> None:
    (source / "a.html").write_text("<html><body></body></html>", encoding="utf-8")
    await _scan(layout, source)
    assert (layout.conversion_dir / "a.md").read_bytes().strip() == b""
    assert (await _scan(layout, source, repair_outputs=True))[2] == []


@pytest.mark.parametrize("gone", [True, False], ids=["sin-carpeta", "vacia"])
async def test_an_empty_output_folder_may_be_an_unmounted_drive(layout: ProjectLayout, source: Path, gone: bool) -> None:
    await _scan(layout, source)
    shutil.rmtree(layout.conversion_dir)
    if not gone:
        layout.conversion_dir.mkdir()
    summary, warnings, converted = await _scan(layout, source, repair_outputs=True)
    assert (summary.broken_outputs, converted) == (0, [])
    assert len(warnings) == 1 and "desmontada" in warnings[0]


@pytest.mark.parametrize("change", [{"extension_in_output": True}, {"root_name_in_output": True}])
async def test_outputs_named_with_other_options_are_not_lost(layout: ProjectLayout, source: Path, change: dict[str, bool]) -> None:
    await _scan(layout, source)
    summary, warnings, converted = await _scan(layout, source, repair_outputs=True, **change)
    assert (summary.broken_outputs, warnings, converted) == (0, [], [])


async def test_the_document_limit_leaves_the_rest_for_the_next_scan(layout: ProjectLayout, source: Path) -> None:
    await _scan(layout, source)
    for name in ("a", "b"):
        (layout.conversion_dir / f"{name}.md").unlink()
    first = await _scan(layout, source, repair_outputs=True, max_documents=1)
    second = await _scan(layout, source, repair_outputs=True, max_documents=1)
    assert (first[0].broken_outputs, first[0].remaining, second[0].broken_outputs) == (2, 1, 1)
    assert sorted(first[2] + second[2]) == ["a.html", "b.html"]


async def test_a_document_without_its_shared_output_is_not_repaired(layout: ProjectLayout, source: Path) -> None:
    (source / "a.csv").write_text("clave,valor\nuno,1\n", encoding="utf-8")
    first = await _scan(layout, source)
    summary, _, converted = await _scan(layout, source, repair_outputs=True)
    assert (first[0].output_collisions, summary.output_collisions, summary.broken_outputs, converted) == (1, 1, 0, [])


# --- Sin Docling: PDF, OCR y errores de lectura ---------------------------------------------------------------------


def _found(tmp_path: Path, *, status: ConversionStatus = ConversionStatus.SUCCESS, damage: str = "", **options: Any) -> module.BrokenOutputs:
    """Revisa un PDF convertido al que se le ha quitado `damage` (`.md`, `.json` o los dos)."""
    root, output_dir = tmp_path / "origen", tmp_path / "Conversión"
    path = str(root / "acta.pdf")
    doc = DocumentMetadata(
        full_path=path,
        display_name="acta.pdf",
        extension=".pdf",
        size_bytes=1,
        sha256_hash="x",
        created_time=0,
        modified_time=0,
        mime_type="application/pdf",
    )
    entry = CacheEntry(file_path=path, sha256_hash="x", timestamp=0, status=DocumentStatus.UNCHANGED, conversion_status=status)
    markdown, json_path = resolve_output_paths(path, output_dir, [str(root)])
    output_dir.mkdir()
    (output_dir / "otro.md").write_text("x", encoding="utf-8")
    markdown.write_text("texto", encoding="utf-8")
    json_path.write_text(json.dumps({"source_path": "acta.pdf"}), encoding="utf-8")
    for output in (markdown, json_path):
        if output.suffix in damage.split():
            output.unlink()
    return module.find_broken_outputs([path], {path: doc}, {path: entry}, output_dir, [str(root)], ScanOptions(**options))


@pytest.mark.parametrize("damage", [".md", ".json"])
async def test_without_ocr_half_an_output_of_a_pdf_is_kept(tmp_path: Path, damage: str) -> None:
    found = _found(tmp_path, damage=damage, use_ocr=False)
    assert found.reconvert == set()
    assert len(found.warnings) == 1 and "sin OCR" in found.warnings[0]


@pytest.mark.parametrize(("damage", "use_ocr"), [(".md", True), (".json", True), (".md .json", True), (".md .json", False)])
async def test_a_pdf_is_repaired_when_nothing_can_be_lost(tmp_path: Path, damage: str, use_ocr: bool) -> None:
    assert len(_found(tmp_path, damage=damage, use_ocr=use_ocr).reconvert) == 1


@pytest.mark.parametrize(
    ("status", "use_ocr", "repaired"),
    [
        (ConversionStatus.OCR_PENDING, True, 0),  # Lo hace la pasada de OCR
        (ConversionStatus.OCR_PENDING, False, 1),
        (ConversionStatus.ERROR, True, 0),  # Tiene sus propios reintentos
    ],
)
async def test_what_another_step_already_does_is_left_alone(tmp_path: Path, status: ConversionStatus, use_ocr: bool, repaired: int) -> None:
    assert len(_found(tmp_path, status=status, damage=".md .json", use_ocr=use_ocr).reconvert) == repaired


async def test_an_error_while_looking_is_not_a_missing_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        raise PermissionError(13, "denegado", str(path))

    monkeypatch.setattr(module.os, "stat", denied)
    assert _found(tmp_path, damage=".md .json") == module.BrokenOutputs()


async def test_a_long_list_is_cut_in_the_warning() -> None:
    assert module._listed([str(n) for n in range(7)]) == "7 ('0', '1', '2', '3', '4' y 2 más)"
    assert module._listed(["a"]) == "1 ('a')"


async def test_a_failed_repair_is_recorded_as_an_error(layout: ProjectLayout, source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await _scan(layout, source)
    (layout.conversion_dir / "a.md").unlink()

    async def fail(self: DocumentConverter, doc: DocumentMetadata, *args: Any, **kwargs: Any) -> Any:
        return DocumentConverter._failed(doc, "fallo", 0.0)

    monkeypatch.setattr(DocumentConverter, "convert_document", fail)
    summary, _, _ = await _scan(layout, source, repair_outputs=True)
    assert (summary.broken_outputs, summary.converted, summary.conversion_errors) == (1, 0, 1)
