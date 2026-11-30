"""Subcarpetas en la caché (2.9.0): filtro `folder` y `list_subfolders`."""

import sqlite3
import time

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from doc_organize.cache import CacheManager
from doc_organize.cache.cache_manager import normalize_cache_folder
from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentStatus
from doc_organize.utils.metadata_detector import guess_mime_type

_HASH = "ab" * 32
_PDF = "application/pdf"


def _entry(path: str, conversion_status: ConversionStatus = ConversionStatus.SUCCESS, mime_type: str | None = _PDF) -> CacheEntry:
    return CacheEntry(
        file_path=path, sha256_hash=_HASH, timestamp=1.0, status=DocumentStatus.NEW, conversion_status=conversion_status, mime_type=mime_type
    )


@pytest_asyncio.fixture
async def cache(tmp_path: Path) -> AsyncIterator[CacheManager]:
    root = tmp_path / "raiz"
    entries = [
        _entry(str(root / "suelto.pdf")),
        _entry(str(root / "2024" / "enero" / "factura.pdf")),
        _entry(str(root / "2024" / "enero" / "acta.pdf"), ConversionStatus.ERROR),
        _entry(str(root / "2024" / "resumen.pdf")),
        _entry(str(root / "Ávila" / "plano.pdf"), mime_type="image/png"),
        _entry(str(root / "a_b%c" / "raro.pdf")),
        _entry(str(root / "ab" / "otro.pdf")),  # «a_b%c» no debe casar con «ab» (comodines escapados)
        _entry(str(root / "2024-bis" / "copia.pdf")),  # «2024» no debe casar con «2024-bis»
        _entry(str(tmp_path / "otra" / "2024" / "fuera.pdf")),
    ]
    async with CacheManager(tmp_path / "cache.db") as manager:
        await manager.save_entries(entries)
        yield manager


def _names(entries: list[CacheEntry]) -> list[str]:
    return sorted(Path(entry.file_path).name for entry in entries)


@pytest.mark.asyncio
async def test_folder_includes_everything_below_it(cache: CacheManager, tmp_path: Path) -> None:
    root = tmp_path / "raiz"

    assert await cache.count_entries(relative_to=root, folder="2024") == 3
    assert _names(await cache.load_cache_page(10, 0, relative_to=root, folder="2024/enero")) == ["acta.pdf", "factura.pdf"]
    assert await cache.count_entries(relative_to=root, folder="") == 8  # la raíz no filtra
    assert await cache.count_entries(relative_to=root, folder="2024/", conversion_status=ConversionStatus.ERROR) == 1
    assert await cache.count_entries(relative_to=root, folder="a_b%c") == 1
    assert await cache.count_entries(relative_to=root, folder="no-existe") == 0
    assert await cache.list_mime_types(relative_to=root, folder="Ávila") == [("image/png", 1)]


@pytest.mark.asyncio
async def test_folder_ignores_case(cache: CacheManager, tmp_path: Path) -> None:
    assert await cache.count_entries(relative_to=tmp_path / "raiz", folder="ávila") == 1


@pytest.mark.asyncio
async def test_list_subfolders_one_level_with_counts(cache: CacheManager, tmp_path: Path) -> None:
    root = tmp_path / "raiz"

    assert await cache.list_subfolders(relative_to=root) == [("2024", 3), ("2024-bis", 1), ("a_b%c", 1), ("ab", 1), ("Ávila", 1)]
    assert await cache.list_subfolders("2024", relative_to=root) == [("enero", 2)]  # resumen.pdf está en 2024 mismo
    assert await cache.list_subfolders("2024/enero", relative_to=root) == []
    assert await cache.list_subfolders(relative_to=root, conversion_status=ConversionStatus.ERROR) == [("2024", 1)]
    assert await cache.list_subfolders(relative_to=root, search="plano") == [("Ávila", 1)]


@pytest.mark.asyncio
async def test_validation(cache: CacheManager, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="relative_to"):
        await cache.count_entries(folder="2024")
    for bad in ("../fuera", "2024/../..", "a//b", "a/./b", "a\x00b"):
        with pytest.raises(ValueError, match="no válida"):
            await cache.list_subfolders(bad, relative_to=tmp_path / "raiz")
    assert normalize_cache_folder("/2024\\enero/") == "2024/enero"


@pytest.mark.asyncio
async def test_windows_separators_in_the_cache(tmp_path: Path) -> None:
    """Una caché escrita en Windows guarda `\\`: el filtro y la lista usan `/` igual (`py_relposix`)."""
    db = tmp_path / "cache.db"
    root = "C:\\docs"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE cache_entries (file_path TEXT PRIMARY KEY, sha256_hash TEXT NOT NULL, timestamp REAL NOT NULL, "
            "status TEXT NOT NULL, conversion_status TEXT, error_message TEXT, error_retry_count INTEGER NOT NULL DEFAULT 0, "
            "size_bytes INTEGER, created_time REAL, mime_type TEXT, file_permissions TEXT, owner_name TEXT)"
        )
        conn.executemany(
            "INSERT INTO cache_entries (file_path, sha256_hash, timestamp, status) VALUES (?, ?, 1.0, 'new')",
            [(f"{root}\\2024\\enero\\a.pdf", _HASH), (f"{root}\\2024\\b.pdf", _HASH), (f"{root}\\c.pdf", _HASH)],
        )
    async with CacheManager(db, read_only=True) as cache:
        # `_normalize_root` resuelve la ruta; con una raíz de Windows en otro sistema no coincidiría, así que se usa la
        # función SQL directamente con la raíz tal cual la guardó Windows.
        rows = await (
            await cache._connection.execute("SELECT py_subfolder(py_relposix(file_path, ?), ?) FROM cache_entries ORDER BY file_path", [root, "2024"])
        ).fetchall()
    # Por ruta: 2024\b.pdf (en 2024 mismo), 2024\enero\a.pdf y c.pdf (fuera de 2024).
    assert [row[0] for row in rows] == [None, "enero", None]


@pytest.mark.slow
@pytest.mark.asyncio
async def test_list_subfolders_with_100000_entries_is_fast(tmp_path: Path) -> None:
    """C2 del PLAN: agrupar 100 000 entradas en menos de 1 s."""
    root = tmp_path / "raiz"
    entries = [_entry(str(root / f"carpeta-{i % 50}" / f"sub-{i % 7}" / f"doc-{i}.pdf")) for i in range(100_000)]
    async with CacheManager(tmp_path / "cache.db") as manager:
        await manager.save_entries(entries)
        start = time.perf_counter()
        found = await manager.list_subfolders(relative_to=root)
        elapsed = time.perf_counter() - start
    assert len(found) == 50 and sum(count for _, count in found) == 100_000
    assert elapsed < 1.0, f"{elapsed:.2f} s"


@pytest.mark.parametrize(
    ("name", "mime"),
    [
        ("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("a.XLSX", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("a.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
        ("a.odt", "application/vnd.oasis.opendocument.text"),
    ],
)
def test_office_mime_types_without_system_table(monkeypatch: pytest.MonkeyPatch, name: str, mime: str) -> None:
    """A4: sin `/etc/mime.types` (imagen `slim`), los tipos de Office salen igual."""
    import mimetypes

    monkeypatch.setattr(mimetypes, "guess_type", lambda *_args, **_kwargs: (None, None))
    assert guess_mime_type(name) == mime
