"""Bloqueo entre procesos de los registros JSON de `projects` (3.5.3). Módulo interno."""

import asyncio
import contextlib

from collections.abc import AsyncIterator
from pathlib import Path

from doc_organize.core.exceptions import ProjectError
from doc_organize.utils.file_lock import exclusive_lock


@contextlib.asynccontextmanager
async def registry_lock(path: Path) -> AsyncIterator[None]:
    """`exclusive_lock` sobre `path` para leer, cambiar y guardar sin pisar a otro proceso.

    Solo para tramos cortos: un bloqueo de más de un minuto se da por huérfano, así que nada de copiar ni borrar
    carpetas dentro.

    Raises:
        ProjectError: No se pudo tomar el bloqueo (otro proceso lo retiene o la carpeta es de solo lectura).
    """
    lock = exclusive_lock(path)

    def _enter() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock.__enter__()

    acquiring = asyncio.ensure_future(asyncio.to_thread(_enter))
    try:
        await asyncio.shield(acquiring)
    except asyncio.CancelledError:
        # El hilo sigue y puede tomar el bloqueo después: se suelta en cuanto termine.
        acquiring.add_done_callback(lambda done: None if done.cancelled() or done.exception() else lock.__exit__(None, None, None))
        raise
    except OSError as exc:
        raise ProjectError(f"No se pudo bloquear '{path}' para escribirlo: {exc}") from exc
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


__all__ = ["registry_lock"]
