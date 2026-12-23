"""Documentos borrados, carpetas desmontadas, recorrido y sustitución de la caché (3.7.0)."""

import os
import shutil
import stat

from pathlib import Path
from typing import Any

import pytest

import doc_organize.scan._deleted_documents as deleted_module
import doc_organize.scanner.document_scanner as scanner_module

from doc_organize import CacheManager, ProjectLayout, ScanCommand, ScanOptions
from doc_organize.context.freshness import check_context_freshness
from doc_organize.converter import DocumentConverter
from doc_organize.core.exceptions import CacheError, InvalidPathError
from doc_organize.core.models import CacheEntry, Context, ConversionResult, ConversionStatus, DocumentMetadata, DocumentStatus, Project
from doc_organize.scan.scan_command import ScanSummary
from doc_organize.scanner import DocumentScanner


@pytest.fixture
def converted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Conversión simulada: escribe la salida y anota el nombre de cada documento."""
    names: list[str] = []

    async def _convert(self: DocumentConverter, doc: DocumentMetadata, output_dir: Path, **kwargs: Any) -> ConversionResult:
        names.append(doc.display_name)
        markdown, json_path = DocumentConverter.resolve_output_paths(doc.full_path, output_dir, kwargs["scan_roots"])
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text("x", encoding="utf-8")
        json_path.write_text("{}", encoding="utf-8")
        return ConversionResult(source_path=doc.full_path, success=True, markdown_path=str(markdown), json_path=str(json_path))

    monkeypatch.setattr(DocumentConverter, "convert_document", _convert)
    return names


@pytest.fixture
def layout(tmp_path: Path) -> ProjectLayout:
    return ProjectLayout(tmp_path / "proyecto")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return _write(tmp_path.resolve() / "origen", "a.pdf", "b.pdf", "sub/c.pdf")


def _write(root: Path, *names: str) -> Path:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    return root


async def _scan(layout: ProjectLayout, *roots: Path, **options: Any) -> tuple[ScanSummary, list[str]]:
    """Resumen y avisos de un escaneo."""
    warnings: list[str] = []
    data: dict[str, Any] = {}
    async for event in ScanCommand().run_streaming(
        [str(root) for root in roots], layout.conversion_dir, layout.cache_db, layout.folders_json, options=ScanOptions(use_ocr=False, **options)
    ):
        warnings.extend(event.data.get("warnings", []))
        data = event.data
    return ScanSummary(**data), warnings


async def _statuses(layout: ProjectLayout, root: Path) -> dict[str, DocumentStatus]:
    async with CacheManager(layout.cache_db, read_only=True) as cache:
        return {Path(path).relative_to(root).as_posix(): entry.status for path, entry in (await cache.load_cache()).items()}


def _deleted(statuses: dict[str, DocumentStatus]) -> set[str]:
    return {name for name, status in statuses.items() if status is DocumentStatus.DELETED}


# --- Marcado de borrados: una prueba por caso ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deleted_original_is_marked_and_keeps_its_conversion(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    (root / "b.pdf").unlink()
    shutil.rmtree(root / "sub")

    summary, warnings = await _scan(layout, root)
    again, _ = await _scan(layout, root)

    assert _deleted(await _statuses(layout, root)) == {"b.pdf", "sub/c.pdf"}
    assert (summary.deleted, again.deleted) == (2, 0)  # solo cuenta los que se detectan en este escaneo
    assert "Ya no están en su carpeta: 2" in summary.render() and warnings == []
    assert (layout.conversion_dir / "b.md").is_file()


@pytest.mark.asyncio
async def test_original_that_returns_is_not_converted_again(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    (root / "b.pdf").unlink()
    await _scan(layout, root)
    _write(root, "b.pdf")
    converted.clear()

    summary, _ = await _scan(layout, root)

    assert (converted, summary.unchanged) == ([], 3)
    assert (await _statuses(layout, root))["b.pdf"] is DocumentStatus.UNCHANGED


@pytest.mark.asyncio
async def test_original_that_returns_changed_is_converted(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    (root / "b.pdf").unlink()
    await _scan(layout, root)
    (root / "b.pdf").write_bytes(b"otro contenido")
    converted.clear()

    summary, _ = await _scan(layout, root)

    assert (converted, summary.modified) == (["b.pdf"], 1)
    assert _deleted(await _statuses(layout, root)) == set()


@pytest.mark.asyncio
async def test_unreadable_folder_marks_nothing(layout: ProjectLayout, root: Path, converted: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    await _scan(layout, root)
    original = scanner_module._list_dir

    def _list_dir(path: Path) -> list[Any]:
        if path.name == "sub":
            raise PermissionError(13, "sin permiso", str(path))
        return original(path)

    monkeypatch.setattr(scanner_module, "_list_dir", _list_dir)
    shutil.rmtree(root / "sub")
    (root / "sub").mkdir()

    summary, _ = await _scan(layout, root)

    assert summary.deleted == 0 and _deleted(await _statuses(layout, root)) == set()


@pytest.mark.asyncio
async def test_unreadable_file_is_not_marked(layout: ProjectLayout, root: Path, converted: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    await _scan(layout, root)

    async def _fails(path: str) -> str:
        raise OSError(5, "error de E/S", path)

    monkeypatch.setattr(scanner_module, "hash_file", _fails)

    summary, _ = await _scan(layout, root)

    assert (summary.io_errors, summary.deleted) == (3, 0)
    assert _deleted(await _statuses(layout, root)) == set()


@pytest.mark.asyncio
async def test_excluded_document_is_not_marked(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    (root / "b.pdf").unlink()

    summary, _ = await _scan(layout, root, exclude_paths=[str(root / "sub")], ignore_patterns=["b.*"])

    assert (summary.excluded_cached, summary.deleted) == (2, 0)
    assert _deleted(await _statuses(layout, root)) == set()


@pytest.mark.asyncio
async def test_empty_root_marks_nothing_and_warns(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    shutil.rmtree(root)
    root.mkdir()

    summary, (warning,) = await _scan(layout, root)
    assert summary.deleted == 0 and _deleted(await _statuses(layout, root)) == set()
    assert str(root) in warning and "allow_empty_roots" in warning

    allowed, warnings = await _scan(layout, root, allow_empty_roots=True)
    assert (allowed.deleted, warnings) == (3, [])
    assert (layout.conversion_dir / "a.md").is_file()


@pytest.mark.asyncio
async def test_root_that_goes_away_during_the_scan_marks_nothing(
    layout: ProjectLayout, root: Path, converted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La unidad se cae tras leer parte del árbol: el resto parece borrado, y también al comprobarlo."""
    await _scan(layout, root)
    original = DocumentScanner.scan_folders

    async def _drops(self: DocumentScanner, *args: Any, **kwargs: Any) -> Any:
        result = await original(self, *args, **kwargs)
        shutil.rmtree(root)
        root.mkdir()
        return result.model_copy(update={"documents": [doc for doc in result.documents if doc.display_name == "a.pdf"]})

    monkeypatch.setattr(DocumentScanner, "scan_folders", _drops)

    summary, warnings = await _scan(layout, root)
    assert summary.deleted == 0 and len(warnings) == 1
    _write(root, "a.pdf", "b.pdf", "sub/c.pdf")
    with pytest.raises(InvalidPathError, match="allow_empty_roots"):
        await _scan(layout, root, force=True)
    assert (layout.conversion_dir / "sub" / "c.md").is_file()


@pytest.mark.asyncio
async def test_root_that_is_not_scanned_is_not_touched(layout: ProjectLayout, root: Path, tmp_path: Path, converted: list[str]) -> None:
    other = _write(tmp_path.resolve() / "otra", "x.pdf")
    await _scan(layout, root, other)
    (root / "a.pdf").unlink()

    summary, _ = await _scan(layout, other)

    assert summary.deleted == 0


@pytest.mark.asyncio
async def test_file_left_out_by_an_option_is_not_marked(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    """Un vídeo sigue en disco aunque este escaneo no incluya audio y vídeo."""
    _write(root, "clip.mp4")
    entry = CacheEntry(file_path=str(root / "clip.mp4"), sha256_hash="0" * 64, timestamp=1.0, status=DocumentStatus.NEW)
    layout.cache_db.parent.mkdir(parents=True)
    async with CacheManager(layout.cache_db) as cache:
        await cache.save_entries([entry])

    summary, _ = await _scan(layout, root)

    assert summary.deleted == 0 and (await _statuses(layout, root))["clip.mp4"] is DocumentStatus.NEW


@pytest.mark.parametrize(("error", "gone"), [(FileNotFoundError(2, "x"), True), (PermissionError(13, "x"), False), (OSError(5, "x"), False)])
def test_only_not_found_proves_a_deletion(monkeypatch: pytest.MonkeyPatch, error: OSError, gone: bool) -> None:
    def _lstat(path: str) -> Any:
        raise error

    monkeypatch.setattr(deleted_module.os, "lstat", _lstat)

    assert deleted_module._is_gone("a.pdf") is gone


@pytest.mark.asyncio
async def test_freshness_reports_the_deleted_original_as_removed(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    (root / "b.pdf").unlink()
    await _scan(layout, root)

    async with CacheManager(layout.cache_db, read_only=True) as cache:
        entries = list((await cache.load_cache()).values())
    context = Context(project_name="P", created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")
    report = check_context_freshness(Project(name="P", root_path=str(layout.output_root), created_at="x"), context, entries)

    assert [Path(path).name for path in report.added] == ["a.pdf", "c.pdf"]


# --- `force` -------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_force_over_an_empty_root_needs_the_option(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    shutil.rmtree(root)
    root.mkdir()

    with pytest.raises(InvalidPathError, match="allow_empty_roots"):
        await _scan(layout, root, force=True)
    assert (layout.conversion_dir / "a.md").is_file()

    summary, _ = await _scan(layout, root, force=True, allow_empty_roots=True)
    assert summary.deleted == 3
    assert not (layout.conversion_dir / "a.md").exists() and await _statuses(layout, root) == {}


@pytest.mark.asyncio
async def test_force_cleans_what_an_earlier_scan_marked(layout: ProjectLayout, root: Path, converted: list[str]) -> None:
    await _scan(layout, root)
    (root / "b.pdf").unlink()
    await _scan(layout, root)

    summary, _ = await _scan(layout, root, force=True)

    assert summary.deleted == 0  # ya se contó al marcarlo
    assert not (layout.conversion_dir / "b.md").exists()
    assert set(await _statuses(layout, root)) == {"a.pdf", "sub/c.pdf"}


# --- `replace_all` -------------------------------------------------------------------------------------------------


def _entry(path: str) -> CacheEntry:
    return CacheEntry(file_path=path, sha256_hash="0" * 64, timestamp=1.0, status=DocumentStatus.NEW, conversion_status=ConversionStatus.SUCCESS)


@pytest.mark.asyncio
async def test_replace_all_is_one_transaction(tmp_path: Path) -> None:
    database = tmp_path / "cache.db"
    async with CacheManager(database) as cache, CacheManager(database, read_only=True) as reader:
        await cache.save_entries([_entry("/a"), _entry("/b")])
        broken = _entry("/c").model_copy(update={"sha256_hash": None})  # viola NOT NULL a mitad de la sustitución
        with pytest.raises(Exception, match="NOT NULL"):
            await cache.replace_all([_entry("/d"), broken])
        assert set(await reader.load_cache()) == {"/a", "/b"}

        await cache.replace_all([_entry("/b"), _entry("/d")])
        assert set(await reader.load_cache()) == {"/b", "/d"}
        with pytest.raises(CacheError):
            await reader.replace_all([])


# --- Recorrido y hash ----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_walk_gives_the_same_metadata_as_the_file(root: Path) -> None:
    async with DocumentScanner(capture_owner=True) as scanner:
        result = await scanner.scan_folders([str(root)])

    assert [Path(doc.full_path).name for doc in result.documents] == ["a.pdf", "b.pdf", "c.pdf"]
    for doc in result.documents:
        info = os.stat(doc.full_path)
        assert (doc.size_bytes, doc.modified_time) == (info.st_size, info.st_mtime)
        assert doc.created_time == getattr(info, "st_birthtime", None)
        assert doc.file_permissions == (None if os.name == "nt" else f"{stat.S_IMODE(info.st_mode):03o}")


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt", reason="solo en Windows el listado trae los metadatos")
async def test_stale_listing_does_not_hide_a_change(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """El listado de una carpeta de Windows puede ir por detrás del fichero: antes de reutilizar el hash se comprueba en él."""
    async with DocumentScanner() as scanner:
        first = {doc.full_path: doc for doc in (await scanner.scan_folders([str(root)])).documents}
    known = {
        path: CacheEntry(
            file_path=path, sha256_hash=doc.sha256_hash, timestamp=doc.modified_time, size_bytes=doc.size_bytes, status=DocumentStatus.NEW
        )
        for path, doc in first.items()
    }
    changed = root / "a.pdf"
    before = os.lstat(changed)
    changed.write_bytes(b"contenido nuevo y mas largo")
    original = scanner_module._lstat
    monkeypatch.setattr(scanner_module, "_lstat", lambda path, listed: before if path == changed else original(path, listed))
    hashed: list[str] = []
    hash_file = scanner_module.hash_file

    async def _hash(path: str) -> str:
        hashed.append(Path(path).name)
        return await hash_file(path)

    monkeypatch.setattr(scanner_module, "hash_file", _hash)

    async with DocumentScanner() as scanner:
        second = {doc.full_path: doc for doc in (await scanner.scan_folders([str(root)], known_entries=known)).documents}

    assert hashed == ["a.pdf"]
    assert second[str(changed)].sha256_hash != first[str(changed)].sha256_hash
    assert second[str(changed)].size_bytes == changed.stat().st_size
