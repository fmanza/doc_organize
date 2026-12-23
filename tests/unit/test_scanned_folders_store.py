"""Tests unitarios de ScannedFoldersStore (menú Escaneo: lista persistente de carpetas)."""

import asyncio
import json
import subprocess
import sys

from datetime import UTC, datetime

import pytest

from doc_organize.core.exceptions import InvalidPathError, ScannedFolderInUseError, ScannedFolderNotFoundError
from doc_organize.core.models import Project
from doc_organize.projects import ScannedFoldersStore, scanned_folders_store


def _project(tmp_path) -> Project:
    root = tmp_path / "Proyecto"
    root.mkdir()
    return Project(name="Proyecto", root_path=str(root), created_at="2026-08-30T00:00:00+00:00")


@pytest.mark.asyncio
async def test_add_folder_persists_entry(tmp_path) -> None:
    project = _project(tmp_path)
    folder = tmp_path / "datos"
    folder.mkdir()
    store = ScannedFoldersStore()

    entry = await store.add_folder(project, str(folder))

    assert entry.path == str(folder.resolve())
    assert entry.used is False

    registry_path = tmp_path / "Proyecto" / "scanned_folders.json"
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    assert payload["folders"][0]["path"] == str(folder.resolve())


@pytest.mark.asyncio
async def test_add_folder_rejects_nonexistent_path(tmp_path) -> None:
    project = _project(tmp_path)
    store = ScannedFoldersStore()

    with pytest.raises(InvalidPathError):
        await store.add_folder(project, str(tmp_path / "no-existe"))


@pytest.mark.asyncio
async def test_add_folder_is_idempotent(tmp_path) -> None:
    project = _project(tmp_path)
    folder = tmp_path / "datos"
    folder.mkdir()
    store = ScannedFoldersStore()

    first = await store.add_folder(project, str(folder))
    second = await store.add_folder(project, str(folder))

    assert first == second
    folders = await store.list_folders(project)
    assert len(folders) == 1


@pytest.mark.asyncio
async def test_remove_folder_deletes_unused_entry(tmp_path) -> None:
    project = _project(tmp_path)
    folder = tmp_path / "datos"
    folder.mkdir()
    store = ScannedFoldersStore()
    await store.add_folder(project, str(folder))

    await store.remove_folder(project, str(folder))

    assert await store.list_folders(project) == []


@pytest.mark.asyncio
async def test_remove_folder_rejects_unknown_path(tmp_path) -> None:
    project = _project(tmp_path)
    store = ScannedFoldersStore()

    with pytest.raises(ScannedFolderNotFoundError):
        await store.remove_folder(project, str(tmp_path))


@pytest.mark.asyncio
async def test_remove_folder_rejects_used_entry(tmp_path) -> None:
    project = _project(tmp_path)
    folder = tmp_path / "datos"
    folder.mkdir()
    store = ScannedFoldersStore()
    await store.add_folder(project, str(folder))
    await store.mark_used(project, [str(folder)])

    with pytest.raises(ScannedFolderInUseError):
        await store.remove_folder(project, str(folder))


@pytest.mark.asyncio
async def test_mark_used_flags_existing_entry(tmp_path) -> None:
    project = _project(tmp_path)
    folder = tmp_path / "datos"
    folder.mkdir()
    store = ScannedFoldersStore()
    await store.add_folder(project, str(folder))

    await store.mark_used(project, [str(folder)])

    [entry] = await store.list_folders(project)
    assert entry.used is True


@pytest.mark.asyncio
async def test_mark_used_creates_entry_for_untracked_path(tmp_path) -> None:
    """Una ruta escaneada por otra vía (CLI, API directa) que nunca pasó por
    `add_folder` debe quedar registrada igualmente, como historial completo de
    lo escaneado."""
    project = _project(tmp_path)
    folder = tmp_path / "datos"
    folder.mkdir()
    store = ScannedFoldersStore()

    await store.mark_used(project, [str(folder)])

    [entry] = await store.list_folders(project)
    assert entry.path == str(folder.resolve())
    assert entry.used is True


@pytest.mark.asyncio
async def test_list_folders_orders_most_recent_first(tmp_path) -> None:
    project = _project(tmp_path)
    older = tmp_path / "older"
    older.mkdir()
    newer = tmp_path / "newer"
    newer.mkdir()
    store = ScannedFoldersStore()

    await store.add_folder(project, str(older))
    await store.add_folder(project, str(newer))

    folders = await store.list_folders(project)
    assert [f.path for f in folders] == [str(newer.resolve()), str(older.resolve())]


@pytest.mark.asyncio
async def test_list_folders_breaks_timestamp_ties_by_insertion_order(tmp_path, monkeypatch) -> None:
    """Dos altas en el mismo tic del reloj (frecuente en Windows) tienen la misma `added_at`: va primero la última."""
    frozen = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(scanned_folders_store, "datetime", _FrozenDatetime)
    project = _project(tmp_path)
    names = ["primera", "segunda", "tercera"]
    for name in names:
        (tmp_path / name).mkdir()
    store = ScannedFoldersStore()

    for name in names:
        await store.add_folder(project, str(tmp_path / name))

    folders = await store.list_folders(project)
    assert len({f.added_at for f in folders}) == 1
    assert [f.path for f in folders] == [str((tmp_path / name).resolve()) for name in reversed(names)]


_FOLDERS_WORKER = """
import asyncio, sys
from pathlib import Path
from doc_organize.core.models import Project
from doc_organize.projects.scanned_folders_store import ScannedFoldersStore
async def main(base, tag):
    project = Project(name="P", root_path=str(base), created_at="2026-01-01T00:00:00+00:00")
    for index in range(15):
        await ScannedFoldersStore().mark_used(project, [str(base / f"{tag}{index}")])
asyncio.run(main(Path(sys.argv[1]), sys.argv[2]))
"""


@pytest.mark.slow
def test_two_processes_do_not_lose_folders(tmp_path) -> None:
    """3.5.3: leer, cambiar y guardar va bajo un bloqueo entre procesos: no se pierde ninguna alta."""
    workers = [subprocess.Popen([sys.executable, "-c", _FOLDERS_WORKER, str(tmp_path), tag]) for tag in ("a", "b")]
    assert [worker.wait(timeout=120) for worker in workers] == [0, 0]
    folders = asyncio.run(ScannedFoldersStore().list_folders(Project(name="P", root_path=str(tmp_path), created_at="")))
    assert len(folders) == 30
    assert not list(tmp_path.glob("*.tmp")) and not list(tmp_path.glob("*.lock"))
