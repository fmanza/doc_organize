"""Similitud con numpy (4.2.0): las mismas asignaciones, ejemplos y preselección que comparando par a par con `cosine`."""

import asyncio
import json
import threading

import numpy as np
import pytest

from doc_organize.ai import embeddings
from doc_organize.ai.embeddings import SIMILARITY_ERROR, EmbeddingIndex, cosine, similarity_rows
from doc_organize.context import semantic
from doc_organize.context.semantic import AiHints, ai_hints, best_values, classify_semantic
from doc_organize.core.exceptions import OperationCancelledError
from doc_organize.core.models import AxisValue, DomainDocument, TaxonomyAxis, TaxonomyEntry
from doc_organize.core.progress import CancelToken
from tests.unit.fake_llm import fake_client
from tests.unit.taxonomy_helpers import two_axis_manifest


def _matrices(kind: str, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Documentos y valores al azar, con filas nulas y repetidas."""
    rng = np.random.default_rng(seed)
    if kind == "integers":  # pocos valores posibles: empates exactos por todas partes
        documents, entries = rng.integers(-2, 3, (40, 3)).astype(np.float32), rng.integers(-2, 3, (30, 3)).astype(np.float32)
    elif kind == "close":  # casi iguales entre sí: el margen y el orden dependen de los últimos decimales
        base = rng.normal(size=48)
        documents = (base + rng.normal(size=(40, 48)) * 0.3).astype(np.float32)
        entries = (base + rng.normal(size=(30, 48)) * rng.choice([1e-7, 1e-4, 0.3, 1.0], (30, 1))).astype(np.float32)
    else:
        entries = rng.normal(size=(30, 64)).astype(np.float32)
        documents = (entries[rng.integers(30, size=40)] + rng.normal(size=(40, 64)) * 0.8).astype(np.float32)
    documents[3] = 0
    entries[4] = 0
    entries[9] = entries[2]
    entries[11] = entries[2] * 2  # misma dirección, otra norma
    return documents, entries


def _thresholds(documents: np.ndarray, entries: np.ndarray) -> list[float]:
    """Umbrales habituales y otros justo en una similitud real o a un paso de `float` de ella."""
    values = [cosine(documents[row].tolist(), entries[row % 7].tolist()) for row in range(6)]
    exact = [value for value in values if 0 < value <= 1]
    return [0.0, 0.5, 0.75, *exact, *(float(np.nextafter(value, 2)) for value in exact)]


@pytest.mark.parametrize("multiple", [False, True])
@pytest.mark.parametrize("kind", ["integers", "close", "random"])
def test_same_assignments_as_comparing_one_by_one(kind: str, multiple: bool, monkeypatch) -> None:
    if kind == "close":  # con el margen normal, todo serían empates claros
        monkeypatch.setattr(semantic, "SEMANTIC_MARGIN", 1e-7)
    decided = 0
    for seed in range(8):
        documents, entries = _matrices(kind, seed)
        pairs = [(f"e{position}", row.tolist()) for position, row in enumerate(entries)]
        for threshold in _thresholds(documents, entries):
            for document, row in zip(documents, similarity_rows(documents, entries), strict=True):
                near = semantic._contenders(row, multiple=multiple, threshold=threshold)
                scored = [(f"e{position}", score) for position, score in zip(near, semantic._exact(document, entries, near), strict=True)]
                expected = best_values(document.tolist(), pairs, multiple=multiple, threshold=threshold)
                assert semantic._choose(scored, multiple=multiple, threshold=threshold) == expected
                decided += bool(expected)
    assert decided


@pytest.mark.parametrize("slack", [0.0, -1e-16, 1e-16, -5e-10, 5e-10])
def test_the_margin_is_decided_with_the_exact_similarity(slack: float, monkeypatch) -> None:
    """El margen, justo en la diferencia real entre los dos mejores."""
    documents, entries = _matrices("random", 5)
    pairs = [(f"e{position}", row.tolist()) for position, row in enumerate(entries)]
    for document, row in zip(documents, similarity_rows(documents, entries), strict=True):
        best, second = sorted((cosine(document.tolist(), vector) for _, vector in pairs), reverse=True)[:2]
        monkeypatch.setattr(semantic, "SEMANTIC_MARGIN", best - second + slack)
        near = semantic._contenders(row, multiple=False, threshold=0.1)
        scored = [(f"e{position}", score) for position, score in zip(near, semantic._exact(document, entries, near), strict=True)]
        assert semantic._choose(scored, multiple=False, threshold=0.1) == best_values(document.tolist(), pairs, multiple=False, threshold=0.1)


@pytest.mark.parametrize("kind", ["integers", "close", "random"])
def test_same_order_as_sorting_with_cosine(kind: str) -> None:
    for seed in range(8):
        documents, entries = _matrices(kind, seed)
        for document, row in zip(documents, similarity_rows(documents, entries), strict=True):
            scores = [cosine(document.tolist(), entry.tolist()) for entry in entries]
            assert list(semantic._by_similarity(row, document, entries)) == sorted(range(len(entries)), key=scores.__getitem__, reverse=True)


def test_rows_are_the_same_whatever_the_block_size(monkeypatch) -> None:
    documents, entries = _matrices("random", 1)
    expected = np.array([[cosine(document.tolist(), entry.tolist()) for entry in entries] for document in documents])
    monkeypatch.setattr(embeddings, "_BLOCK_VALUES", 60)
    monkeypatch.setattr(embeddings, "_BLOCK_COLUMNS", 7)

    rows = np.array(list(similarity_rows(documents, entries)))

    assert np.abs(rows - expected).max() < SIMILARITY_ERROR / 1000
    assert [row.size for row in similarity_rows(documents[:2], entries[:0])] == [0, 0]


def test_a_vector_with_nan_is_decided_as_before() -> None:
    documents, entries = _matrices("random", 2)
    documents[1, 0] = np.nan
    pairs = [(f"e{position}", row.tolist()) for position, row in enumerate(entries)]
    row = list(similarity_rows(documents, entries))[1]
    near = semantic._contenders(row, multiple=True, threshold=0.5)

    assert len(near) == len(entries)
    assert best_values(documents[1].tolist(), pairs, multiple=True, threshold=0.5) == []


# --- En la clasificación y en las ayudas de la IA -----------------------------------------------------------------------


def _document(tmp_path, number: int, **fields) -> DomainDocument:
    path = tmp_path / f"{number}.json"
    path.write_text(json.dumps({"title": f"T{number}", "chunks": [{"text": f"Texto {number}"}]}), encoding="utf-8")
    return DomainDocument(
        source_path=f"/r/{number}.pdf", markdown_path=f"/r/{number}.md", json_path=str(path), title=f"T{number}", document_type="pdf",
        confidence=0.0, material_type="sin-clasificar", **fields,
    )  # fmt: skip


def _manifest(count: int = 30):
    entries = [TaxonomyEntry(slug=f"e{number}", name=f"E{number}") for number in range(count)]
    topics = TaxonomyAxis(key="topics", name="Temas", multiple=True, rules=False, entries=entries)
    return two_axis_manifest(entries, entries[:12], extra_axes=[topics])


def _use(monkeypatch, vectors: np.ndarray) -> None:
    async def matrix(self, llm, texts, **options):
        assert len(texts) == len(vectors)
        return vectors

    monkeypatch.setattr(EmbeddingIndex, "matrix", matrix)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["integers", "close", "random"])
async def test_classification_assigns_what_best_values_says(tmp_path, monkeypatch, kind: str) -> None:
    vectors, entries = _matrices(kind, 3)
    documents = [_document(tmp_path, number) for number in range(len(vectors))]
    # Ejes por orden de clave: domains (30 valores), material_types (12) y topics (30).
    _use(monkeypatch, np.concatenate([entries, entries[:12], entries, vectors]))
    classified = {"sin-clasificar": list(documents)}

    await classify_semantic(fake_client(), classified, _manifest(), project_root=tmp_path, threshold=0.6)

    pairs = [(f"e{position}", row.tolist()) for position, row in enumerate(entries)]
    for document, vector in zip(documents, vectors, strict=True):
        assert {key: [(value.slug, value.confidence) for value in values] for key, values in document.classification.axes.items()} == {
            key: values
            for key, options, multiple in (("domains", pairs, False), ("material_types", pairs[:12], False), ("topics", pairs, True))
            if (values := best_values(vector.tolist(), options, multiple=multiple, threshold=0.6))
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["integers", "close", "random"])
async def test_hints_are_the_most_similar_ones(tmp_path, monkeypatch, kind: str) -> None:
    vectors, entries = _matrices(kind, 4)
    documents = [_document(tmp_path, number, source_sha256=f"{number % 17:064x}") for number in range(len(vectors))]
    for number, document in enumerate(documents[:25]):
        document.classification.axes["domains"] = [AxisValue(slug=f"e{number}", name="E", confidence=1.0, classified_by="human")]
    pending = [(document, ["domains", "material_types"]) for document in documents[20:]]
    _use(monkeypatch, np.concatenate([entries, entries, vectors]))  # dominios y temas pasan de 25 valores

    hints = await ai_hints(fake_client(), {"x": documents}, _manifest(), pending, project_root=tmp_path, examples=3)

    for number in range(20, len(documents)):
        own = vectors[number].tolist()
        others = [other for other in range(25) if other != number and other % 17 != number % 17]
        nearest = sorted(others, key=lambda other: cosine(own, vectors[other].tolist()), reverse=True)[:3]
        catalog = sorted(range(30), key=lambda entry: cosine(own, entries[entry].tolist()), reverse=True)[:15]
        assert hints[id(documents[number])] == AiHints(
            examples=[f"«T{other}» → domains: e{other}" for other in nearest], preselected={"domains": [f"e{entry}" for entry in catalog]}
        )


@pytest.mark.asyncio
async def test_similarity_runs_in_a_thread_and_stops_when_cancelled(tmp_path, monkeypatch) -> None:
    vectors, entries = _matrices("random", 6)
    documents = [_document(tmp_path, number) for number in range(len(vectors))]
    _use(monkeypatch, np.concatenate([entries, entries[:12], entries, vectors]))
    token, threads = CancelToken(), []
    exact = semantic._exact

    def cancel_on_first(*args):
        threads.append(threading.current_thread())
        token.cancel()
        return exact(*args)

    monkeypatch.setattr(semantic, "_exact", cancel_on_first)
    classified = {"sin-clasificar": list(documents)}

    with pytest.raises(OperationCancelledError):
        await classify_semantic(fake_client(), classified, _manifest(), project_root=tmp_path, cancel_token=token)

    assert len(threads) == 1 and threads[0] is not threading.main_thread()
    assert classified == {"sin-clasificar": documents} and not any(document.classification.axes for document in documents)


@pytest.mark.asyncio
async def test_cancelling_the_task_stops_the_thread() -> None:
    loop, started, stopped = asyncio.get_running_loop(), asyncio.Event(), threading.Event()

    def work(check) -> None:
        loop.call_soon_threadsafe(started.set)
        try:
            while not stopped.wait(0.001):
                check()
        except OperationCancelledError:
            stopped.set()
            raise

    task = asyncio.create_task(semantic._in_thread(work, None))
    await asyncio.wait_for(started.wait(), 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await asyncio.to_thread(stopped.wait, 10)


@pytest.mark.asyncio
async def test_cancelled_before_reading_the_documents(tmp_path) -> None:
    token = CancelToken()
    token.cancel()
    documents = [_document(tmp_path, 1)]

    with pytest.raises(OperationCancelledError):
        await classify_semantic(fake_client(), {"sin-clasificar": documents}, _manifest(), project_root=tmp_path, cancel_token=token)
    with pytest.raises(OperationCancelledError):
        await ai_hints(fake_client(), {"x": documents}, _manifest(), [(documents[0], ["domains"])], project_root=tmp_path, cancel_token=token)
