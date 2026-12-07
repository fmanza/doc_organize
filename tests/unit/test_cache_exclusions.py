"""Exclusiones en la caché (3.2.0, G47): `CacheExclusions`, el filtro `exclude` y el borrado de entradas."""

import asyncio
import time

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from doc_organize import CacheExclusions
from doc_organize.cache import CacheManager
from doc_organize.core.exceptions import CacheError
from doc_organize.core.models import MAX_IGNORE_PATTERN_LENGTH, CacheEntry, ConversionStatus, DocumentStatus
from doc_organize.scanner.document_scanner import EntryFilter

_HASH = "ab" * 32


def _entry(path: Path | str, conversion_status: ConversionStatus = ConversionStatus.SUCCESS, mime_type: str = "application/pdf") -> CacheEntry:
    return CacheEntry(
        file_path=str(path), sha256_hash=_HASH, timestamp=1.0, status=DocumentStatus.NEW, conversion_status=conversion_status, mime_type=mime_type
    )


# --- Mismo criterio que EntryFilter.covers_cached --------------------------------------------------------------------

#: Rutas relativas a `tmp_path` que se comparan en cada escenario.
CANDIDATES = (
    "raiz/acta.pdf",
    "raiz/borradores/acta.pdf",
    "raiz/borradores",
    "raiz/borradores-2024/acta.pdf",
    "raiz/BORRADORES/sub/acta.pdf",
    "raiz/2024/copia.TMP",
    "raiz/2024/~$acta.docx",
    "raiz/Temp/acta.pdf",
    "raiz/2024/temp/sub/acta.pdf",
    "raiz/2024/contemp/acta.pdf",
    "raiz/informe.pdf",
    "raiz/anidada/temp/acta.pdf",
    "otra/temp/acta.pdf",
    "otra/copia.tmp",
    "temp/acta.pdf",
)

SCENARIOS = {
    "solo rutas": (["raiz"], ["raiz/borradores"], []),
    "ruta de fichero": (["raiz"], ["raiz/informe.pdf"], []),
    "ruta con separador final": (["raiz"], ["raiz/borradores/"], []),
    "solo patrones": (["raiz"], [], ["*.tmp", "~$*", "temp"]),
    "patrones en mayúsculas": (["raiz"], [], ["*.TMP", "TEMP"]),
    "rutas y patrones": (["raiz", "otra"], ["raiz/borradores", "otra/copia.tmp"], ["temp"]),
    "patrones sin raíz": ([], [], ["temp", "*.tmp"]),
    "raíces anidadas": (["raiz", "raiz/anidada"], [], ["anidada", "temp"]),
    "raíz que encaja con el patrón": (["temp"], [], ["temp"]),
    "nada": (["raiz"], [], []),
}


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_covers_is_the_same_as_entry_filter_covers_cached(tmp_path: Path, scenario: str) -> None:
    roots, excluded, patterns = SCENARIOS[scenario]
    roots = [tmp_path / root for root in roots]
    excluded = [str(tmp_path / path) + ("/" if path.endswith("/") else "") for path in excluded]
    exclusions = CacheExclusions.build(roots=roots, exclude_paths=excluded, ignore_patterns=patterns)
    entry_filter = EntryFilter.build(excluded, patterns)
    resolved_roots = [str(Path(root).expanduser().resolve()) for root in roots]  # como `ScanCommand`

    for candidate in CANDIDATES:
        path = str((tmp_path / candidate).resolve())
        assert exclusions.covers(path) == entry_filter.covers_cached(path, resolved_roots), candidate


def test_the_battery_covers_both_outcomes(tmp_path: Path) -> None:
    """Que la equivalencia no sea vacía: con rutas y patrones hay entradas cubiertas y entradas que no."""
    exclusions = CacheExclusions.build(roots=[tmp_path / "raiz"], exclude_paths=[tmp_path / "raiz" / "borradores"], ignore_patterns=["*.tmp", "temp"])
    covered = {candidate for candidate in CANDIDATES if exclusions.covers(str((tmp_path / candidate).resolve()))}

    assert "raiz/borradores/acta.pdf" in covered
    assert "raiz/2024/copia.TMP" in covered  # patrón sin distinguir mayúsculas
    assert "raiz/2024/temp/sub/acta.pdf" in covered  # un tramo intermedio
    assert "raiz/borradores-2024/acta.pdf" not in covered  # mismo prefijo, otra carpeta
    assert "raiz/2024/contemp/acta.pdf" not in covered
    assert "otra/temp/acta.pdf" not in covered  # fuera de las raíces, los patrones no se aplican


def test_build_resolves_lowercases_and_drops_repeats(tmp_path: Path) -> None:
    exclusions = CacheExclusions.build(
        roots=[tmp_path / "raiz", tmp_path / "raiz" / ".." / "raiz"],
        exclude_paths=[tmp_path / "raiz" / "x", tmp_path / "raiz" / "x"],
        ignore_patterns=["*.TMP", "*.tmp"],
    )

    assert exclusions.roots == (str((tmp_path / "raiz").resolve()),)
    assert len(exclusions.paths) == 1
    assert exclusions.patterns == ("*.tmp",)
    assert not exclusions.empty
    assert CacheExclusions.build(roots=[tmp_path]).empty
    assert CacheExclusions().empty


@pytest.mark.parametrize(
    ("kwargs", "error", "match"),
    [
        ({"exclude_paths": ["  "]}, ValueError, "rutas vacías"),
        ({"ignore_patterns": [""]}, ValueError, "patrones vacíos"),
        ({"ignore_patterns": ["a/b"]}, ValueError, "sin separadores"),
        ({"ignore_patterns": ["a\\b"]}, ValueError, "sin separadores"),
        ({"ignore_patterns": ["x" * (MAX_IGNORE_PATTERN_LENGTH + 1)]}, ValueError, "hasta"),
        ({"ignore_patterns": "*.tmp"}, TypeError, "cadena suelta"),
        ({"exclude_paths": "/datos"}, TypeError, "cadena suelta"),
        ({"roots": "/datos"}, TypeError, "cadena suelta"),
    ],
)
def test_build_validates_like_scan_options(kwargs: dict, error: type[Exception], match: str) -> None:
    with pytest.raises(error, match=match):
        CacheExclusions.build(**kwargs)


# --- Filtros de CacheManager -----------------------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db(tmp_path: Path) -> AsyncIterator[Path]:
    root = tmp_path / "raiz"
    entries = [
        _entry(root / "acta.pdf"),
        _entry(root / "borradores" / "uno.pdf"),
        _entry(root / "borradores" / "dos.pdf", ConversionStatus.ERROR),
        _entry(root / "2024" / "factura.pdf"),
        _entry(root / "2024" / "copia.tmp", mime_type="application/octet-stream"),
        _entry(root / "2024" / "temp" / "plano.png", mime_type="image/png"),
        _entry(root / "2025" / "resumen.pdf"),
    ]
    db_path = tmp_path / "cache.db"
    async with CacheManager(db_path) as manager:
        await manager.save_entries(entries)
    return db_path


def _exclusions(tmp_path: Path) -> CacheExclusions:
    root = tmp_path / "raiz"
    return CacheExclusions.build(roots=[root], exclude_paths=[root / "borradores"], ignore_patterns=["*.tmp", "temp"])


@pytest.mark.asyncio
@pytest.mark.parametrize("read_only", [False, True])
async def test_listing_methods_leave_out_what_is_excluded(db: Path, tmp_path: Path, read_only: bool) -> None:
    root = tmp_path / "raiz"
    exclude = _exclusions(tmp_path)

    async with CacheManager(db, read_only=read_only) as cache:
        assert await cache.count_entries() == 7
        assert await cache.count_entries(exclude=exclude) == 3
        assert await cache.count_entries(relative_to=root, folder="2024", exclude=exclude) == 1
        assert await cache.count_entries(conversion_status=ConversionStatus.ERROR, exclude=exclude) == 0
        page = await cache.load_cache_page(10, 0, exclude=exclude)
        assert [Path(entry.file_path).name for entry in page] == ["factura.pdf", "resumen.pdf", "acta.pdf"]
        second = await cache.load_cache_page(1, 1, order_by="size_bytes", exclude=exclude)
        assert len(second) == 1
        assert not exclude.covers(second[0].file_path)
        assert await cache.list_mime_types(exclude=exclude) == [("application/pdf", 3)]
        assert await cache.list_subfolders(relative_to=root, exclude=exclude) == [("2024", 1), ("2025", 1)]
        assert await cache.list_subfolders("2024", relative_to=root, exclude=exclude) == []
        assert cache._exclusions == {}  # nada queda registrado tras las consultas


@pytest.mark.asyncio
async def test_empty_or_missing_exclusions_do_not_filter(db: Path, tmp_path: Path) -> None:
    async with CacheManager(db, read_only=True) as cache:
        assert await cache.count_entries(exclude=None) == 7
        assert await cache.count_entries(exclude=CacheExclusions.build(roots=[tmp_path / "raiz"])) == 7
        assert await cache.list_subfolders(relative_to=tmp_path / "raiz", exclude=CacheExclusions()) == [
            ("2024", 3),
            ("2025", 1),
            ("borradores", 2),
        ]


@pytest.mark.asyncio
async def test_concurrent_queries_with_different_exclusions_do_not_mix(db: Path, tmp_path: Path) -> None:
    root = tmp_path / "raiz"
    only_drafts = CacheExclusions.build(exclude_paths=[root / "borradores"])
    only_2024 = CacheExclusions.build(exclude_paths=[root / "2024"])

    async with CacheManager(db, read_only=True) as cache:
        results = await asyncio.gather(*(cache.count_entries(exclude=exclude) for exclude in [only_drafts, only_2024, only_drafts] * 5))
        assert cache._exclusions == {}

    assert results == [5, 4, 5] * 5


@pytest.mark.asyncio
async def test_registry_is_released_when_a_query_fails(db: Path) -> None:
    async with CacheManager(db, read_only=True) as cache:
        with pytest.raises(ValueError, match="relative_to"):
            await cache.count_entries(folder="2024", exclude=CacheExclusions.build(ignore_patterns=["*.tmp"]))
        assert cache._exclusions == {}


# --- Borrado ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_entries_removes_exact_paths_and_returns_those_that_existed(db: Path, tmp_path: Path) -> None:
    root = tmp_path / "raiz"
    wanted = [str(root / "acta.pdf"), str(root / "no-existe.pdf"), str(root / "2025" / "resumen.pdf"), str(root / "acta.pdf")]

    async with CacheManager(db) as cache:
        deleted = await cache.delete_entries(wanted)
        assert deleted == sorted([str(root / "acta.pdf"), str(root / "2025" / "resumen.pdf")])
        assert await cache.count_entries() == 5
        assert await cache.delete_entries([]) == []
        assert await cache.delete_entries([str(root / "borradores")]) == []  # una carpeta no es una ruta de la caché
        with pytest.raises(TypeError, match="cadena suelta"):
            await cache.delete_entries(str(root / "2024" / "factura.pdf"))  # type: ignore[arg-type]
        assert not cache._connection.in_transaction


@pytest.mark.asyncio
async def test_delete_entries_in_batches_above_the_sqlite_parameter_limit(tmp_path: Path) -> None:
    paths = [str(tmp_path / f"doc-{i:04}.pdf") for i in range(1_234)]

    async with CacheManager(tmp_path / "cache.db") as cache:
        await cache.save_entries([_entry(path) for path in paths])
        deleted = await cache.delete_entries([*paths[:1_200], str(tmp_path / "otro.pdf")])
        assert deleted == sorted(paths[:1_200])
        assert await cache.count_entries() == 34


@pytest.mark.asyncio
async def test_delete_excluded_removes_what_the_exclusions_cover(db: Path, tmp_path: Path) -> None:
    exclude = _exclusions(tmp_path)

    async with CacheManager(db) as cache:
        before = {entry for entry in await cache.load_cache() if exclude.covers(entry)}
        deleted = await cache.delete_excluded(exclude)
        assert deleted == sorted(before)
        assert len(deleted) == 4
        assert await cache.count_entries() == 3
        assert await cache.delete_excluded(exclude) == []  # ya no queda nada cubierto
        assert await cache.delete_excluded(CacheExclusions()) == []
        assert await cache.delete_excluded(CacheExclusions.build(roots=[tmp_path])) == []
        assert cache._exclusions == {}
        assert not cache._connection.in_transaction


@pytest.mark.asyncio
async def test_deleting_is_refused_in_read_only(db: Path, tmp_path: Path) -> None:
    async with CacheManager(db, read_only=True) as cache:
        with pytest.raises(CacheError, match="solo lectura"):
            await cache.delete_entries([str(tmp_path / "raiz" / "acta.pdf")])
        with pytest.raises(CacheError, match="solo lectura"):
            await cache.delete_excluded(CacheExclusions())  # también vacías: el error no depende de lo que se pida
        assert await cache.count_entries() == 7


@pytest.mark.asyncio
async def test_a_failure_while_deleting_rolls_back(db: Path, tmp_path: Path) -> None:
    class Broken(CacheExclusions):
        def covers(self, file_path: str) -> bool:
            raise RuntimeError("fallo al decidir")

    async with CacheManager(db) as cache:
        with pytest.raises(Exception, match="user-defined function raised exception"):
            await cache.delete_excluded(Broken(paths=(str(tmp_path),)))
        assert not cache._connection.in_transaction
        assert cache._exclusions == {}
        assert await cache.count_entries() == 7


# --- Rendimiento -----------------------------------------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
async def test_excluding_on_100000_entries_is_fast(tmp_path: Path) -> None:
    """Con 100 000 entradas, excluir añade menos de 1 s (10 µs por entrada) a contar y a agrupar por carpeta.

    Se compara con la misma consulta sin exclusiones en la misma máquina: un umbral absoluto fallaba en los runners de CI,
    más lentos (1,2 s al agrupar, con unos 0,5 s en un PC de escritorio).
    """
    root = tmp_path / "raiz"
    entries = [_entry(root / f"carpeta-{i % 50}" / f"sub-{i % 7}" / f"doc-{i}.pdf") for i in range(100_000)]
    exclude = CacheExclusions.build(
        roots=[root],
        exclude_paths=[root / f"carpeta-{i}" for i in range(0, 50, 5)],  # 10 carpetas
        ignore_patterns=["sub-3", "*.tmp", "~$*"],
    )
    async with CacheManager(tmp_path / "cache.db") as manager:
        await manager.save_entries(entries)
        start = time.perf_counter()
        await manager.count_entries()
        baseline_count = time.perf_counter() - start
        start = time.perf_counter()
        await manager.list_subfolders(relative_to=root)
        baseline_group = time.perf_counter() - start
        start = time.perf_counter()
        count = await manager.count_entries(exclude=exclude)
        counted = time.perf_counter() - start
        start = time.perf_counter()
        found = await manager.list_subfolders(relative_to=root, exclude=exclude)
        grouped = time.perf_counter() - start

    expected = sum(1 for entry in entries if not exclude.covers(entry.file_path))
    assert count == expected
    assert sum(entries for _, entries in found) == expected
    assert len(found) == 40
    assert counted - baseline_count < 1.0, f"count_entries: {counted:.2f} s (sin exclusiones, {baseline_count:.2f} s)"
    assert grouped - baseline_group < 1.0, f"list_subfolders: {grouped:.2f} s (sin exclusiones, {baseline_group:.2f} s)"
