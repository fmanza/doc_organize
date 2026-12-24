"""Guardado parcial del índice de embeddings (4.2.0): lo ya pagado se conserva si la petición termina a medias."""

import asyncio
import logging

import httpx
import numpy as np
import pytest

from doc_organize.ai import embeddings
from doc_organize.ai.embeddings import EmbeddingIndex
from doc_organize.core.exceptions import AiError, AiResponseError, OperationCancelledError
from doc_organize.core.progress import CancelToken
from tests.unit.fake_llm import fake_client

TEXTS = [f"texto {number}" for number in range(100)]


def _vector(text: str) -> list[float]:
    return [float(text.split()[1]) + 1, 1.0]


def _index(tmp_path) -> EmbeddingIndex:
    return EmbeddingIndex(tmp_path, model="emb", redacted=True)


def _failing_at(batch: int, error: object):
    """Un modelo que responde bien hasta el lote `batch` (desde 1); en ese devuelve o lanza `error`."""
    seen: list[list[str]] = []

    def respond(request):
        seen.append(list(request.body["input"]))
        if len(seen) == batch:
            if isinstance(error, BaseException):
                raise error
            return error
        return [_vector(text) for text in request.body["input"]]

    return respond, seen


@pytest.mark.asyncio
async def test_a_failure_in_batch_90_keeps_the_89_before(tmp_path) -> None:
    respond, seen = _failing_at(90, httpx.Response(500))
    with pytest.raises(AiError):
        await _index(tmp_path).vectors(fake_client(embed=respond), TEXTS, batch_size=1)
    assert len(seen) == 90

    again, asked = _failing_at(-1, None)
    index = _index(tmp_path)
    vectors = await index.vectors(fake_client(embed=again), TEXTS, batch_size=1)

    assert [text for batch in asked for text in batch] == TEXTS[89:]
    assert vectors == [_vector(text) for text in TEXTS]
    assert (index.embedded, index.reused) == (11, 89)


@pytest.mark.asyncio
async def test_cancelling_with_the_token_keeps_what_was_received(tmp_path) -> None:
    token = CancelToken()

    def respond(request):
        token.cancel()
        return [_vector(text) for text in request.body["input"]]

    with pytest.raises(OperationCancelledError):
        await _index(tmp_path).matrix(fake_client(embed=respond), TEXTS, batch_size=10, cancel_token=token)

    assert len(_index(tmp_path)._read()[0]) == 10


@pytest.mark.asyncio
async def test_cancelling_the_task_keeps_what_was_received(tmp_path) -> None:
    waiting = asyncio.Event()

    class Llm:
        calls = 0

        async def embed(self, texts, *, task):
            self.calls += 1
            if self.calls == 3:
                waiting.set()
                await asyncio.Event().wait()
            return [_vector(text) for text in texts]

    task = asyncio.create_task(_index(tmp_path).matrix(Llm(), TEXTS, batch_size=10))
    await asyncio.wait_for(waiting.wait(), 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(_index(tmp_path)._read()[0]) == 20


@pytest.mark.asyncio
async def test_a_failed_emergency_save_does_not_hide_the_first_error(tmp_path, monkeypatch, caplog) -> None:
    def broken(self, fresh):
        raise PermissionError("C:/ruta/privada")

    monkeypatch.setattr(EmbeddingIndex, "_write", broken)
    respond, _ = _failing_at(3, httpx.Response(500))

    with caplog.at_level(logging.INFO), pytest.raises(AiError):
        await _index(tmp_path).vectors(fake_client(embed=respond), TEXTS, batch_size=1)

    [record] = [record for record in caplog.records if record.name == "doc_organize.ai.embeddings"]
    assert "PermissionError" in record.getMessage()
    assert "privada" not in record.getMessage() and "texto" not in record.getMessage()


@pytest.mark.asyncio
async def test_saves_every_minute_and_not_every_batch(tmp_path, monkeypatch) -> None:
    now = 0.0
    saved: list[int] = []
    write = EmbeddingIndex._write

    def respond(request):
        nonlocal now
        now += 25.0
        return [_vector(text) for text in request.body["input"]]

    def spy(self, fresh):
        saved.append(len(fresh))
        if len(saved) == 1:
            raise TimeoutError("bloqueado")  # un guardado parcial que falla no para nada: se reintenta
        return write(self, fresh)

    monkeypatch.setattr(embeddings.time, "monotonic", lambda: now)
    monkeypatch.setattr(EmbeddingIndex, "_write", spy)
    # `exclusive_lock` también usa `time.monotonic`: con el reloj parado no caduca, y aquí nadie más tiene el bloqueo.
    vectors = await _index(tmp_path).vectors(fake_client(embed=respond), TEXTS[:10], batch_size=1)

    assert saved == [3, 6, 9, 10]
    assert vectors == [_vector(text) for text in TEXTS[:10]]


@pytest.mark.asyncio
async def test_vectors_of_another_dimension_stop_at_the_next_save(tmp_path, monkeypatch) -> None:
    await _index(tmp_path).vectors(fake_client(embed=lambda request: [[1.0, 2.0, 3.0] for _ in request.body["input"]]), ["texto 500"])
    monkeypatch.setattr(embeddings, "SAVE_INTERVAL_S", 0.0)
    respond, seen = _failing_at(-1, None)

    with pytest.raises(AiResponseError, match="dimensión"):
        await _index(tmp_path).vectors(fake_client(embed=respond), TEXTS, batch_size=1)

    assert len(seen) == 1  # no se siguen pagando vectores que no se podrán guardar


@pytest.mark.asyncio
async def test_a_save_cut_between_the_two_files_keeps_the_previous_rows(tmp_path, monkeypatch) -> None:
    llm = fake_client(embed=_failing_at(-1, None)[0])
    await _index(tmp_path).vectors(llm, TEXTS[:3])

    def broken(path, content):
        raise OSError("disco lleno")

    with monkeypatch.context() as patch:
        patch.setattr(embeddings, "write_text_atomic", broken)
        with pytest.raises(OSError, match="disco lleno"):
            await _index(tmp_path).vectors(llm, TEXTS[:5])

    rows, stored = _index(tmp_path)._read()
    assert len(rows) == 3 and stored.tolist() == [_vector(text) for text in TEXTS[:3]]
    assert await _index(tmp_path).vectors(llm, TEXTS[:5]) == [_vector(text) for text in TEXTS[:5]]


@pytest.mark.asyncio
async def test_rebuilding_a_damaged_index_never_mixes_old_rows_with_new_vectors(tmp_path, monkeypatch) -> None:
    llm = fake_client(embed=_failing_at(-1, None)[0])
    index = _index(tmp_path)
    await index.vectors(llm, TEXTS[:2])
    (index.folder / "vectors.bin").write_bytes(np.zeros(1, dtype=np.float32).tobytes())  # cortado: hay que empezar de cero

    def broken(path, content):
        raise OSError("disco lleno")

    with monkeypatch.context() as patch:
        patch.setattr(embeddings, "write_text_atomic", broken)
        with pytest.raises(OSError, match="disco lleno"):
            await _index(tmp_path).vectors(llm, TEXTS[50:60])

    assert _index(tmp_path)._read()[0] == {}
