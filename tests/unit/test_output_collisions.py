"""Salidas compartidas entre documentos (3.6.0): ningún documento pierde su conversión en silencio.

La conversión es la real de Docling con HTML y CSV, que no usan modelos.
"""

import json

from pathlib import Path
from typing import Any

import pytest

from doc_organize import ScanCommand, ScanOptions
from doc_organize.cache import CacheManager
from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentMetadata, ScanEvent, ScanEventType
from doc_organize.projects import ProjectLayout
from doc_organize.projects.layout import OutputPathResolver, resolve_output_paths
from doc_organize.scan._output_collisions import find_output_collisions, is_case_sensitive
from doc_organize.scan.scan_command import ScanSummary


def _write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    body = f"<html><body><h1>Título</h1><p>{text}</p></body></html>" if path.suffix == ".html" else f"clave,valor\n{text},1\n"
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path.resolve() / "origen"
    _write(folder, "acta.html", "contenido html")
    _write(folder, "acta.csv", "contenido csv")
    return folder


async def _scan(layout: ProjectLayout, *roots: Path, **options: Any) -> tuple[ScanSummary, list[str]]:
    """Resumen y avisos de un escaneo."""
    events: list[ScanEvent] = [
        event
        async for event in ScanCommand().run_streaming(
            paths=[str(root) for root in roots],
            output_dir=layout.conversion_dir,
            cache_db=layout.cache_db,
            folders_json=layout.folders_json,
            error_log_path=layout.scan_errors_log,
            options=ScanOptions(use_ocr=False, **options),
        )
    ]
    warnings = next(event.data["warnings"] for event in events if event.event is ScanEventType.SCANNED)
    return ScanSummary(**events[-1].data), warnings


async def _entries(layout: ProjectLayout) -> dict[str, CacheEntry]:
    async with CacheManager(layout.cache_db, read_only=True) as cache:
        return {Path(path).name: entry for path, entry in (await cache.load_cache()).items()}


def _output(layout: ProjectLayout, name: str = "acta") -> str:
    return (layout.conversion_dir / f"{name}.md").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_two_documents_with_the_same_output_never_both_succeed(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")

    summary, warnings = await _scan(layout, source)

    entries = await _entries(layout)
    assert entries["acta.csv"].conversion_status is ConversionStatus.SUCCESS
    loser = entries["acta.html"]
    assert loser.conversion_status is ConversionStatus.ERROR
    assert loser.error_retry_count == 0
    assert loser.error_message is not None and "'acta.csv'" in loser.error_message and "extension_in_output" in loser.error_message
    assert str(source) not in loser.error_message
    assert "contenido csv" in _output(layout)
    assert (summary.converted, summary.conversion_errors, summary.output_collisions) == (1, 0, 1)
    assert any("misma salida" in warning and "extension_in_output" in warning for warning in warnings)


@pytest.mark.asyncio
async def test_force_keeps_the_output_shared_with_a_current_document(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    await _scan(layout, source)
    (source / "acta.html").unlink()
    deleted: list[Path] = []
    original_unlink = Path.unlink

    def _spy(self: Path, missing_ok: bool = False) -> None:
        if self.is_relative_to(layout.conversion_dir):
            deleted.append(self)
        original_unlink(self, missing_ok=missing_ok)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Path, "unlink", _spy)
        await _scan(layout, source, force=True)

    assert layout.conversion_dir / "acta.md" not in deleted
    assert "contenido csv" in _output(layout)


@pytest.mark.asyncio
async def test_second_scan_repeats_the_error_without_counting_attempts(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    for _ in range(5):  # más que MAX_AUTO_ERROR_RETRIES
        summary, _warnings = await _scan(layout, source)

    assert (summary.converted, summary.error_retries, summary.error_retries_capped, summary.output_collisions) == (0, 0, 0, 1)
    assert (await _entries(layout))["acta.html"].error_retry_count == 0


@pytest.mark.asyncio
async def test_document_in_collision_is_converted_when_the_other_disappears(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    await _scan(layout, source)
    (source / "acta.csv").unlink()

    summary, warnings = await _scan(layout, source)

    assert (summary.converted, summary.output_collisions) == (1, 0)
    assert not any("misma salida" in warning for warning in warnings)
    assert "contenido html" in _output(layout)
    assert (await _entries(layout))["acta.html"].conversion_status is ConversionStatus.SUCCESS


@pytest.mark.asyncio
async def test_current_owner_keeps_the_output(tmp_path: Path, source: Path) -> None:
    """Llega un fichero que iría antes por orden: no le quita la salida a quien ya la tiene, tampoco con `force`."""
    layout = ProjectLayout(tmp_path / "p")
    (source / "acta.csv").unlink()
    await _scan(layout, source)
    _write(source, "acta.csv", "contenido csv")

    for force in (False, True):
        await _scan(layout, source, force=force)
        entries = await _entries(layout)
        assert entries["acta.html"].conversion_status is ConversionStatus.SUCCESS
        assert entries["acta.csv"].conversion_status is ConversionStatus.ERROR
        assert "contenido html" in _output(layout)


async def _as_left_by_3_5(layout: ProjectLayout, source: Path) -> None:
    """Lo que dejaba la 3.5: los dos documentos constan como correctos y la salida es del último."""
    await _scan(layout, source)
    async with CacheManager(layout.cache_db) as cache:
        entries = await cache.load_cache()
        await cache.save_entries(
            [entry.model_copy(update={"conversion_status": ConversionStatus.SUCCESS, "error_message": None}) for entry in entries.values()]
        )


@pytest.mark.asyncio
async def test_project_scanned_before_3_6_is_corrected(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    await _as_left_by_3_5(layout, source)

    summary, _warnings = await _scan(layout, source)

    entries = await _entries(layout)
    assert (summary.converted, summary.output_collisions) == (0, 1)
    assert entries["acta.csv"].conversion_status is ConversionStatus.SUCCESS  # el dueño según el JSON
    assert entries["acta.html"].conversion_status is ConversionStatus.ERROR


@pytest.mark.asyncio
async def test_output_overwritten_by_a_vanished_document_is_converted_again(tmp_path: Path, source: Path) -> None:
    """`acta.html` consta como correcto, pero la salida es la de un `acta.csv` que ya no está."""
    layout = ProjectLayout(tmp_path / "p")
    await _as_left_by_3_5(layout, source)
    (source / "acta.csv").unlink()

    summary, _warnings = await _scan(layout, source)

    assert summary.converted == 1
    assert "contenido html" in _output(layout)
    again, _warnings = await _scan(layout, source)
    assert again.converted == 0


@pytest.mark.asyncio
async def test_excluded_document_keeps_its_output(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    await _scan(layout, source)

    summary, _warnings = await _scan(layout, source, ignore_patterns=["*.csv"])

    assert (summary.converted, summary.output_collisions) == (0, 1)
    assert "contenido csv" in _output(layout)


@pytest.mark.asyncio
async def test_a_failing_document_does_not_block_the_other_forever(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    (source / "acta.csv").unlink()
    (source / "acta.docx").write_bytes(b"no es un docx")
    first, _warnings = await _scan(layout, source)
    second, _warnings = await _scan(layout, source)

    assert (first.converted, first.conversion_errors) == (0, 1)
    assert (second.converted, second.conversion_errors) == (1, 0)
    assert "contenido html" in _output(layout)


@pytest.mark.asyncio
async def test_extension_in_output_gives_each_document_its_own_output(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")

    summary, warnings = await _scan(layout, source, extension_in_output=True)

    assert (summary.converted, summary.output_collisions, warnings) == (2, 0, [])
    assert "contenido html" in _output(layout, "acta.html")
    assert "contenido csv" in _output(layout, "acta.csv")
    payload = json.loads((layout.conversion_dir / "acta.html.json").read_text(encoding="utf-8"))
    assert payload["title"] == "acta"


@pytest.mark.asyncio
@pytest.mark.parametrize("before", [False, True])
async def test_force_after_changing_the_option_removes_the_old_names(tmp_path: Path, source: Path, before: bool) -> None:
    layout = ProjectLayout(tmp_path / "p")
    foreign = layout.conversion_dir / "notas.md"
    await _scan(layout, source, extension_in_output=before)
    foreign.write_text("de otra persona", encoding="utf-8")

    await _scan(layout, source, extension_in_output=not before, force=True)

    names = {path.name for path in layout.conversion_dir.iterdir()}
    with_extension = {"acta.html.md", "acta.html.json", "acta.csv.md", "acta.csv.json"}
    plain = {"acta.md", "acta.json"}
    assert names == (plain if before else with_extension) | {"notas.md"}


@pytest.mark.asyncio
async def test_no_probe_or_temporary_files_are_left(tmp_path: Path, source: Path) -> None:
    layout = ProjectLayout(tmp_path / "p")
    (source / "acta.csv").rename(source / "ACTA.csv")

    await _scan(layout, source)

    assert not [path.name for path in layout.conversion_dir.rglob("*") if path.name.startswith(".")]


def _doc(path: str) -> DocumentMetadata:
    name = Path(path).name
    return DocumentMetadata(
        full_path=path, display_name=name, extension=name.rsplit(".", 1)[1], size_bytes=1, modified_time=0.0, sha256_hash=name.ljust(64, "0")
    )


@pytest.mark.parametrize(("sensitive", "errors"), [(True, 0), (False, 1)])
def test_names_that_differ_in_case_collide_only_where_the_folder_ignores_case(tmp_path: Path, sensitive: bool, errors: int) -> None:
    root = tmp_path.resolve() / "origen"
    documents = [_doc(str(root / "Acta.pdf")), _doc(str(root / "acta.docx"))]

    found = find_output_collisions(documents, {}, tmp_path / "out", [str(root)], ScanOptions(), case_sensitive=lambda _folder: sensitive)

    assert len(found.errors) == errors


def test_folder_probe_agrees_with_the_file_system(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")

    assert is_case_sensitive(tmp_path) is not (tmp_path / "A.TXT").exists()
    assert [path.name for path in tmp_path.iterdir()] == ["a.txt"]


def test_warnings_are_limited(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    documents = [_doc(str(root / f"d{number:03}.{extension}")) for number in range(30) for extension in ("pdf", "docx")]

    found = find_output_collisions(documents, {}, tmp_path / "out", [str(root)], ScanOptions())

    assert len(found.errors) == 30
    assert len(found.warnings) == 21 and found.warnings[-1] == "… y 10 salidas más compartidas entre documentos."


def test_fast_resolver_matches_the_public_function(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    roots = [str(base / "datos"), str(base / "datos" / "2024"), str(base / "otra")]
    paths = [base / "datos" / "x " / "a.pdf", base / "datos" / "2024" / "b. .docx", base / "otra" / "c.tar.gz", base / "fuera" / "d.pdf"]
    for include_root_name in (False, True):
        for include_extension in (False, True):
            resolver = OutputPathResolver(base / "out", roots, include_root_name=include_root_name, include_extension=include_extension)
            for path in paths:
                assert resolver(str(path)) == resolve_output_paths(
                    str(path), base / "out", roots, include_root_name=include_root_name, include_extension=include_extension
                )
