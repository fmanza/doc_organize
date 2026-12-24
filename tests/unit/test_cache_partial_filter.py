"""`partial` en `list_mime_types` y `list_subfolders` (4.3.0): los recuentos suman lo mismo que la lista filtrada."""

import sqlite3

from pathlib import Path

import pytest

from doc_organize import CacheExclusions, CacheManager
from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentStatus

pytestmark = pytest.mark.asyncio

PDF, HTML = "application/pdf", "text/html"


async def _cache(tmp_path: Path) -> tuple[Path, Path]:
    root, db_path = tmp_path / "origen", tmp_path / "cache.db"
    rows = [
        ("2024/a.pdf", PDF, True),
        ("2024/b.pdf", PDF, False),
        ("2024/enero/c.html", HTML, True),
        ("2025/d.pdf", PDF, None),  # Anterior a 3.6.0
        ("2025/e.html", HTML, False),
        ("raiz.pdf", PDF, True),
    ]
    async with CacheManager(db_path) as cache:
        await cache.save_entries(
            [
                CacheEntry(
                    file_path=str(root / name),
                    sha256_hash="x",
                    timestamp=0,
                    status=DocumentStatus.NEW,
                    conversion_status=ConversionStatus.SUCCESS,
                    mime_type=mime,
                    partial=partial,
                )
                for name, mime, partial in rows
            ]
        )
    return root, db_path


@pytest.mark.parametrize(
    ("partial", "mimes", "folders"),
    [
        (True, [(PDF, 2), (HTML, 1)], [("2024", 2)]),
        (False, [(PDF, 2), (HTML, 1)], [("2024", 1), ("2025", 2)]),
        (None, [(PDF, 4), (HTML, 2)], [("2024", 3), ("2025", 2)]),
    ],
)
async def test_counts_follow_the_filter(tmp_path: Path, partial: bool | None, mimes: list, folders: list) -> None:
    root, db_path = await _cache(tmp_path)
    async with CacheManager(db_path, read_only=True) as cache:
        assert await cache.list_mime_types(relative_to=root, partial=partial) == mimes
        assert await cache.list_subfolders(relative_to=root, partial=partial) == folders
        assert sum(count for _, count in mimes) == await cache.count_entries(relative_to=root, partial=partial)


async def test_it_combines_with_the_other_filters(tmp_path: Path) -> None:
    root, db_path = await _cache(tmp_path)
    exclude = CacheExclusions.build(roots=[str(root)], exclude_paths=[str(root / "2024" / "a.pdf")])
    async with CacheManager(db_path, read_only=True) as cache:
        assert await cache.list_mime_types(relative_to=root, folder="2024", partial=True) == [(PDF, 1), (HTML, 1)]
        assert await cache.list_mime_types(relative_to=root, folder="2024", exclude=exclude, partial=True) == [(HTML, 1)]
        assert await cache.list_subfolders(relative_to=root, mime_type=PDF, partial=True) == [("2024", 1)]
        assert await cache.list_subfolders(relative_to=root, search="c", exclude=exclude, partial=True) == [("2024", 1)]
        assert await cache.list_subfolders("2024", relative_to=root, partial=True) == [("enero", 1)]


async def test_a_cache_from_before_the_column_has_no_partial_entries(tmp_path: Path) -> None:
    root, db_path = await _cache(tmp_path)
    connection = sqlite3.connect(db_path)
    connection.execute("ALTER TABLE cache_entries DROP COLUMN partial")
    connection.commit()
    connection.close()
    async with CacheManager(db_path, read_only=True) as cache:
        assert await cache.list_mime_types(partial=True) == []
        assert await cache.list_subfolders(relative_to=root, partial=True) == []
        assert await cache.list_mime_types(partial=False) == [(PDF, 4), (HTML, 2)]
        assert await cache.list_subfolders(relative_to=root, partial=False) == [("2024", 3), ("2025", 2)]
