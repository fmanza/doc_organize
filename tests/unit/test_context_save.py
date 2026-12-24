"""`ContextBuilder.save` (4.3.0): copiar antes de guardar, para que cancelar la copia no deje un contexto sin copiar."""

import json

from pathlib import Path

import pytest

from doc_organize import CancelToken, ContextBuilder, ContextRegistry, Reorganizer
from doc_organize.core.exceptions import ContextNotFoundError, OperationCancelledError
from doc_organize.core.models import Context, ConversionResult, Project
from doc_organize.projects import ProjectLayout

pytestmark = pytest.mark.asyncio

VOLATILE = {"created_at", "updated_at"}


def _project(root: Path) -> Project:
    root.mkdir(parents=True, exist_ok=True)
    return Project(name="Demo", root_path=str(root), created_at="2026-01-01T00:00:00+00:00")


def _document(root: Path, folder: str, name: str) -> ConversionResult:
    source, base = root / "origen" / folder / f"{name}.pdf", root / "Conversión" / folder / name
    source.parent.mkdir(parents=True, exist_ok=True)
    base.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(name.encode())
    markdown, json_path = base.with_name(f"{name}.md"), base.with_name(f"{name}.json")
    markdown.write_text(f"# {name}\n", encoding="utf-8")
    json_path.write_text(json.dumps({"title": name, "chunks": []}), encoding="utf-8")
    return ConversionResult(source_path=str(source), markdown_path=str(markdown), json_path=str(json_path), success=True)


def _history(project: Project) -> list[dict]:
    path = ProjectLayout.for_project(project).context_history
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _saved(root: Path) -> dict[str, bytes]:
    """Lo que guarda `ContextRegistry`, byte a byte."""
    files = [root / "context.json", root / "unclassified.json", *(root / "domains").rglob("*")]
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in files if path.is_file()}


async def _publish(project: Project, documents: list[ConversionResult], token: CancelToken | None = None, stop_after: int | None = None) -> Context:
    """La secuencia que documenta `docs/api/context.md`; con `stop_after`, cancela tras ese documento."""

    async def copied(index: int, total: int, path: str) -> None:
        if index == stop_after and token is not None:
            token.cancel()

    builder = ContextBuilder()
    context = await builder.build(project, documents, persist=False, cancel_token=token)
    await Reorganizer().reorganize(project, context, copied, incremental=True, cancel_token=token)
    context.reorganized = True
    await builder.save(project, context)
    return context


async def test_saving_apart_gives_the_same_as_build(tmp_path: Path) -> None:
    project = _project(tmp_path)
    documents = [_document(tmp_path, "Calidad", "a"), _document(tmp_path, "Seguridad", "b")]
    registry = ContextRegistry()

    built = await ContextBuilder().build(project, documents)
    at_once = await registry.load_context(project)
    builder = ContextBuilder()
    apart = await builder.build(project, documents, persist=False)
    await builder.save(project, apart)
    loaded = await registry.load_context(project)

    assert loaded.model_dump(exclude=VOLATILE) == at_once.model_dump(exclude=VOLATILE)
    assert loaded.created_at == built.created_at == apart.created_at
    history = _history(project)
    assert len(history) == 2
    assert history[1]["previous_built_at"] == built.updated_at


async def test_nothing_is_saved_until_save(tmp_path: Path) -> None:
    project = _project(tmp_path)
    context = await ContextBuilder().build(project, [_document(tmp_path, "Calidad", "a")], persist=False)
    with pytest.raises(ContextNotFoundError):
        await ContextRegistry().load_context(project)
    assert _history(project) == []
    await ContextBuilder().save(project, context)
    assert (await ContextRegistry().load_context(project)).domains[0].slug == "calidad"
    assert len(_history(project)) == 1


@pytest.mark.parametrize("stop_after", [1, 2, 3])
async def test_cancelling_the_copy_keeps_the_previous_context(tmp_path: Path, stop_after: int) -> None:
    project = _project(tmp_path)
    documents = [_document(tmp_path, "Calidad", "a")]
    await _publish(project, documents)
    before, history = _saved(tmp_path), _history(project)
    documents += [_document(tmp_path, "Seguridad", "b"), _document(tmp_path, "Seguridad", "c")]

    with pytest.raises(OperationCancelledError):
        await _publish(project, documents, CancelToken(), stop_after)

    assert _saved(tmp_path) == before
    assert _history(project) == history

    context = await _publish(project, documents)
    assert {domain.slug for domain in (await ContextRegistry().load_context(project)).domains} == {"calidad", "seguridad"}
    assert all((tmp_path / "organizado" / str(doc.organized_path)).is_file() for domain in context.domains for doc in domain.documents)
    assert len(_history(project)) == len(history) + 1


async def test_build_saves_through_save(tmp_path: Path) -> None:
    """Quien amplíe `save` ve también lo que guarda `build`."""
    saved: list[str] = []

    class Builder(ContextBuilder):
        async def save(self, project: Project, context: Context) -> None:
            saved.append(context.project_name)
            await super().save(project, context)

    project, document = _project(tmp_path), _document(tmp_path, "Calidad", "a")
    await Builder().build(project, [document], persist=False)
    assert saved == []
    await Builder().build(project, [document])
    assert saved == ["Demo"]
