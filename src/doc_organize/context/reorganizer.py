"""
Copia física de los documentos clasificados a la carpeta reorganizada del proyecto.

Dos formas (4.1.0): la completa borra cada dominio y lo copia entero; la incremental (`incremental=True`) compara cada
copia con su origen, solo rehace las que difieren y borra al final lo que sobra. Las dos dejan el mismo árbol. No hay
índice: la copia conserva la fecha del origen, así que el propio origen dice si la copia vale.
"""

import asyncio
import contextlib
import hashlib
import os
import stat
import tempfile
import time
import unicodedata

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from doc_organize.core.exceptions import IncompleteConversionArtifactsError, InvalidPathError
from doc_organize.core.models import Context, Domain, DomainDocument, Project
from doc_organize.core.output_folder import validate_path_segment
from doc_organize.core.progress import CancelToken, checkpoint
from doc_organize.projects.layout import validate_output_folder_name
from doc_organize.utils.logging import get_logger
from doc_organize.utils.path_utils import (
    copy_file_nofollow,
    copy_tree_nofollow,
    ensure_no_symlinks,
    ensure_tree_has_no_symlinks,
    is_link_stat,
    remove_tree,
)

logger = get_logger(__name__)

_STAGING_PREFIX = ".tmp-"
"""Carpeta temporal de la copia incremental, dentro de la reorganizada: cambiar de sitio es entonces un `rename`."""

_RENAME_RETRY_DELAYS: tuple[float, ...] = (0.05, 0.2, 0.5) if os.name == "nt" else ()
"""Esperas (s) para repetir un `rename` denegado: en Windows, el antivirus o el indexador abren un momento lo recién escrito."""

_DATE_STEPS_NS = (100, 1_000_000_000)
"""Precisión (ns) con la que algunos destinos guardan la fecha de una copia: 100 ns en NTFS y SMB; 1 s en una carpeta de
Windows montada en Docker Desktop."""


def resolve_document_slug_parts(document: DomainDocument) -> tuple[str, str]:
    """`(tipo, stem)`: determina la carpeta de un documento clasificado
    bajo `<output_folder_name>/<dominio>/<tipo>/<stem>/`.

    Compartida entre `Reorganizer` (ruta real en disco) y `SiteGenerator` (ruta
    del `.md` en el `nav` de `zensical.toml`, siempre con `/` literales — nunca
    `Path`, que en Windows usaría `\\`) — antes cada uno repetía
    `Path(document.markdown_path).stem` por su cuenta, sin nada que garantizara
    que no divergieran (AUDIT_CODE, sesión 2026-09-09).

    `tipo` es `document.material_type` (tipo de material de origen del manifiesto de
    taxonomía) cuando está definido, o `document.document_type` (extensión) en el modo
    sin manifiesto — mismo campo `tipo` de siempre, solo cambia qué lo resuelve, así que
    el modo sin manifiesto (`material_type=None`) queda con el comportamiento idéntico
    al de antes de esta sesión.
    """
    stem = Path(document.markdown_path).stem
    tipo = document.material_type if document.material_type is not None else document.document_type
    return tipo, stem


_SUFFIX_LENGTHS = (8, 16, 64)
"""Hex del SHA-256 del sufijo de colisión (L-8d): 8 basta; los otros solo si aun así chocan."""


def _collision_key(name: str) -> str:
    """Igual criterio que una carpeta en SMB/Windows: NFC, sin mayúsculas y sin puntos ni espacios finales."""
    return unicodedata.normalize("NFC", name.rstrip(" .")).casefold()


def _relative_markdown_path(document: DomainDocument, project_root: str | Path) -> str:
    """`.md` relativo a la raíz del proyecto (POSIX): replica la ruta de origen relativa y no depende del montaje."""
    markdown = Path(os.path.abspath(document.markdown_path))
    try:
        return markdown.relative_to(os.path.abspath(project_root)).as_posix()
    except ValueError:
        return markdown.as_posix()


def resolve_organized_paths(domain: Domain, project_root: str | Path) -> list[str]:
    """Ruta POSIX del `.md` copiado de cada documento de `domain`, relativa a la carpeta reorganizada (L-8d, G30).

    Una por documento, en el mismo orden que `domain.documents`: `<dominio>/<tipo>/<carpeta>/<stem>.md`. Sin
    colisiones, `<carpeta>` es el `stem` del `.md`, igual que en 0.13.0. Si dos o más documentos del dominio comparten
    `(tipo, stem)` sin distinguir mayúsculas (en SMB/Windows «Acta» y «acta» son la misma carpeta), **todos** ellos
    llevan `<stem>-<8 hex>`, del SHA-256 de su `.md` relativo a `project_root`: determinista y sin depender del orden.
    `img/<stem>/` y los nombres de fichero no cambian (el `.md` sigue resolviendo sus imágenes).

    Única fuente de la ruta para `Reorganizer` (disco) y `SiteGenerator` (`nav`), que la recalculan siempre: nunca se
    usa `DomainDocument.organized_path` leído de disco.

    Example:
        >>> from doc_organize.core.models import Domain, DomainDocument
        >>> def doc(name):
        ...     return DomainDocument(source_path=name, markdown_path=f"/p/Conversión/{name}.md", json_path="x.json",
        ...                           title="t", document_type="pdf", confidence=1.0)
        >>> domain = Domain(slug="calidad", name="Calidad", documents=[doc("a/Acta"), doc("b/acta"), doc("c/Informe")])
        >>> [len(path.split("/")[2]) for path in resolve_organized_paths(domain, "/p")]
        [13, 13, 7]
    """
    parts = [resolve_document_slug_parts(document) for document in domain.documents]
    groups: dict[tuple[str, str], list[int]] = {}
    for index, (tipo, stem) in enumerate(parts):
        groups.setdefault((_collision_key(tipo), _collision_key(stem)), []).append(index)

    folders = [stem for _tipo, stem in parts]
    plain_keys = {key for key, members in groups.items() if len(members) == 1}
    for key, members in groups.items():
        if len(members) == 1:
            continue
        digests = [hashlib.sha256(_relative_markdown_path(domain.documents[i], project_root).encode("utf-8")).hexdigest() for i in members]
        for length in _SUFFIX_LENGTHS:
            candidates = [f"{parts[i][1]}-{digest[:length]}" for i, digest in zip(members, digests, strict=True)]
            candidate_keys = [(key[0], _collision_key(name)) for name in candidates]
            if len(set(candidate_keys)) == len(candidates) and not plain_keys.intersection(candidate_keys):
                break
        for i, name in zip(members, candidates, strict=True):
            folders[i] = name

    return [PurePosixPath(domain.slug, tipo, folder, f"{stem}.md").as_posix() for (tipo, stem), folder in zip(parts, folders, strict=True)]


def assign_organized_paths(context: Context, project_root: str | Path) -> None:
    """Rellena `DomainDocument.organized_path` de todos los documentos de `context` (ver `resolve_organized_paths`)."""
    for domain in context.domains:
        for document, organized_path in zip(domain.documents, resolve_organized_paths(domain, project_root), strict=True):
            document.organized_path = organized_path


class Reorganizer:
    """Copia el original + `.md` + `.json` de cada documento clasificado a `<output_folder_name>/`.

    Destino: `<project.root_path>/<context.output_folder_name>/<dominio>/<tipo>/<stem>/`,
    con los tres artefactos dentro (original, `.md`, `.json`) — nunca solo uno (ver
    `.ai/sessions/2026-09-08-organizacion-documental-contextos/00_REQUEST.md` §1/§4).
    Copia, nunca mueve: la fuente original no se toca.

    A diferencia de `DomainClassifier` (Level 1), que manda en silencio a "sin
    clasificar" un documento con artefactos incompletos, aquí SÍ es un error: si
    `Context` dice que un documento está clasificado, sus tres rutas deben existir
    de verdad en disco para poder copiarlo — de ahí `IncompleteConversionArtifactsError`.

    No sigue enlaces simbólicos (L-8a, G27; mismo criterio que la deduplicación desde
    0.12.1): la carpeta de salida no puede ser ni pasar por un enlace
    (`InvalidPathError` antes de tocar nada), y un documento con algún tramo enlazado
    (original, `.md`, `.json`, `img/<stem>/` o lo que contiene) falla solo, sin copiar
    el destino del enlace: queda en `Context.reorganize_failed_documents` y en
    `on_document_failed`, y el resto sigue.

    Dos documentos del mismo dominio/tipo con el mismo `stem` (sin distinguir
    mayúsculas) ya no comparten carpeta: cada uno va a `<stem>-<8 hex>/` (L-8d, G30;
    ver `resolve_organized_paths`). Hasta 0.13.0 el segundo sobrescribía al primero.

    Attributes:
        logger (logging.Logger): Logger estructurado de la instancia.

    Example:
        >>> import asyncio, tempfile
        >>> from datetime import UTC, datetime
        >>> async def main():
        ...     root = tempfile.mkdtemp()
        ...     project = Project(name="Demo", root_path=root, created_at=datetime.now(UTC).isoformat())
        ...     context = Context(project_name="Demo", created_at="2026-01-01", updated_at="2026-01-01")
        ...     output_root = await Reorganizer().reorganize(project, context)
        ...     return output_root.name, context.reorganize_failed_documents
        >>> asyncio.run(main())  # doctest: +SKIP
        ('organizado', [])
    """

    def __init__(self) -> None:
        self.logger = logger

    async def reorganize(
        self,
        project: Project,
        context: Context,
        on_document_copied: Callable[[int, int, str], Awaitable[None]] | None = None,
        *,
        on_document_failed: Callable[[int, int, str, str], Awaitable[None]] | None = None,
        incremental: bool = False,
        cancel_token: CancelToken | None = None,
    ) -> Path:
        """Copia todos los documentos clasificados de `context` a la carpeta de salida.

        Valida que los tres artefactos de **todos** los documentos existan en
        disco antes de borrar o copiar nada — si alguno falta, se levanta
        `IncompleteConversionArtifactsError` sin haber tocado una sola carpeta.
        Sin esta validación previa, un documento roto a mitad del lote podía
        hacer que ya se hubiera borrado la carpeta de un dominio (para
        reconstruirla) antes de descubrir el fallo, perdiendo copias válidas de
        una reconstrucción anterior sin posibilidad de recuperarlas
        (AUDIT_CODE, sesión 2026-09-09).

        Solo después de validar: borra la carpeta de cada dominio actual (se
        reconstruye entera) y la de cualquier dominio ya no presente en
        `context` — sin esto, un documento reclasificado a otro dominio (o un
        dominio eliminado entre dos reconstrucciones) dejaba su copia física
        huérfana en disco para siempre (AUDIT_CODE, sesión 2026-09-08). Un enlace
        que aparezca en el lugar de una de esas carpetas se quita (el enlace, nunca
        su destino).

        Un documento que no se puede copiar (`OSError`: un tramo enlazado, un permiso
        denegado...) no interrumpe el resto (L-8a, G27): se borra lo que se hubiera
        copiado de él, se añade su `source_path` a `context.reorganize_failed_documents`
        (que se rehace en cada llamada) y se notifica por `on_document_failed`.

        Con `incremental=True` (4.1.0) no se borra nada al empezar. Se conserva la copia que tiene los mismos ficheros
        que su origen, con el mismo tamaño y la misma fecha (o truncada, si el destino la guarda con menos precisión);
        ante cualquier diferencia, el documento se copia entero en
        una carpeta temporal y se cambia de nombre. Lo que ya no está en `context` se borra al final. El resultado es
        el de la copia completa, también después de que `SiteGenerator` reescriba páginas: esas se vuelven a copiar. No
        se detecta un origen que cambió sin cambiar de tamaño ni de fecha.

        Args:
            on_document_copied: Si se da, se invoca `await on_document_copied(index, total, source_path)`
                tras copiar cada documento (`index` empezando en 1) — pensado para
                que el consumidor retransmita el progreso en tiempo real (semáforo). `None` (default) no tiene efecto
                ninguno: los llamadores existentes no cambian de comportamiento.
                Con `incremental`, también por cada documento cuya copia se conserva.
            on_document_failed: Si se da, se invoca `await on_document_failed(index, total, source_path, error)`
                por cada documento que no se pudo copiar (mismo `index` que habría tenido en
                `on_document_copied`).
            incremental: Copiar solo lo que cambió (4.1.0). Por defecto, copia completa.
            cancel_token: Se mira antes de tocar nada y entre documentos (4.1.0). Con `incremental`, cada documento
                queda entero, el nuevo o el anterior, no se borra lo que sobra y otra llamada incremental sigue desde
                ahí. Sin él, la carpeta queda a medias: ya se había borrado.

        Returns:
            La carpeta de salida (`<project.root_path>/<context.output_folder_name>/`).

        Rellena `DomainDocument.organized_path` de cada documento con la ruta en la que
        queda su `.md` (L-8d), también la de los que fallan (es donde habría quedado).

        Raises:
            InvalidPathError: Si `context.output_folder_name` no es válido (L-8f), algún slug de dominio, tipo o
                nombre de documento no es un tramo de carpeta simple (3.5.2: `..` copiaría o borraría fuera de la
                carpeta reorganizada) o la carpeta de salida es o pasa por un enlace — antes de tocar nada.
            IncompleteConversionArtifactsError: Si a algún documento le falta el
                original, el `.md` o el `.json` en disco — antes de tocar nada.
            OperationCancelledError: Se canceló con `cancel_token`; `reorganize_failed_documents` no se actualiza.
            OSError: No se pudo borrar una copia que sobra o crear la carpeta temporal.
        """
        output_root = Path(project.root_path) / validate_output_folder_name(context.output_folder_name)
        await asyncio.to_thread(self.check_output_root, output_root)

        for domain in context.domains:
            # 3.5.2: cada tramo de `<dominio>/<tipo>/<carpeta>/` se valida antes de borrar nada; el modelo ya lo
            # valida al crearse, pero se puede mutar después o construir sin validar (`model_construct`).
            validate_path_segment(domain.slug)
            for document in domain.documents:
                for segment in resolve_document_slug_parts(document):
                    validate_path_segment(segment)
                self._validate_artifacts(document)

        checkpoint(cancel_token)
        paths = [resolve_organized_paths(domain, project.root_path) for domain in context.domains]
        documents = [pair for domain, organized in zip(context.domains, paths, strict=True) for pair in zip(domain.documents, organized, strict=True)]
        if incremental:
            tree = _expected_tree([domain.slug for domain in context.domains], [path for organized in paths for path in organized])
            staging = await asyncio.to_thread(_start_incremental, output_root, tree)
            try:
                failed = await self._copy_all(output_root, documents, on_document_copied, on_document_failed, cancel_token, staging)
            finally:
                await asyncio.to_thread(remove_tree, staging, ignore_errors=True)
            await asyncio.to_thread(_remove_unexpected, output_root, tree)
        else:
            await self._remove_stale_domain_dirs(output_root, {domain.slug for domain in context.domains})
            for domain in context.domains:
                await self._reset_domain_dir(output_root, domain.slug)
            failed = await self._copy_all(output_root, documents, on_document_copied, on_document_failed, cancel_token, None)
        context.reorganize_failed_documents = failed
        return output_root

    async def _copy_all(
        self,
        output_root: Path,
        documents: list[tuple[DomainDocument, str]],
        on_document_copied: Callable[[int, int, str], Awaitable[None]] | None,
        on_document_failed: Callable[[int, int, str, str], Awaitable[None]] | None,
        cancel_token: CancelToken | None,
        staging: Path | None,
    ) -> list[str]:
        """Copia los documentos, uno a uno; con `staging`, solo los que difieren. Devuelve los que fallaron."""
        failed: list[str] = []
        checked: set[Path] = set()
        for index, (document, organized_path) in enumerate(documents, start=1):
            checkpoint(cancel_token)
            document.organized_path = organized_path
            try:
                if staging is None:
                    await self._copy_document(output_root, organized_path, document)
                else:
                    await asyncio.to_thread(self._update_document_sync, output_root, organized_path, document, staging / str(index), checked)
            except OSError as exc:
                failed.append(document.source_path)
                self.logger.warning("No se pudo reorganizar '%s': %s", document.source_path, exc)
                if on_document_failed is not None:
                    await on_document_failed(index, len(documents), document.source_path, str(exc))
                continue
            if on_document_copied is not None:
                await on_document_copied(index, len(documents), document.source_path)
        checkpoint(cancel_token)
        return failed

    @staticmethod
    def check_output_root(output_root: Path) -> None:
        """Comprueba que la carpeta de salida no sea ni pase por un enlace simbólico (L-8a).

        Raises:
            InvalidPathError: Si algún tramo existente de `output_root` es un enlace.
        """
        try:
            ensure_no_symlinks(output_root)
        except OSError as exc:
            raise InvalidPathError(f"La carpeta reorganizada '{output_root}' no puede ser ni pasar por un enlace simbólico.") from exc

    @staticmethod
    def _validate_artifacts(document: DomainDocument) -> None:
        for artifact in (Path(document.source_path), Path(document.markdown_path), Path(document.json_path)):
            # Un enlace no es un artefacto que falte: falla solo ese documento al copiarlo (L-8a).
            if not artifact.is_file() and not artifact.is_symlink():
                raise IncompleteConversionArtifactsError(f"Falta '{artifact}' — no se puede reorganizar '{document.source_path}' a medias.")

    async def _remove_stale_domain_dirs(self, output_root: Path, current_slugs: set[str]) -> None:
        if not output_root.is_dir():
            return
        stale_dirs = await asyncio.to_thread(self._list_stale_domain_dirs, output_root, current_slugs)
        for stale_dir in stale_dirs:
            await asyncio.to_thread(_remove_dir_or_link, stale_dir)
            self.logger.info("Copia obsoleta eliminada tras reorganizar: %s", stale_dir)

    @staticmethod
    def _list_stale_domain_dirs(output_root: Path, current_slugs: set[str]) -> list[Path]:
        return [entry for entry in output_root.iterdir() if entry.is_dir() and entry.name not in current_slugs]

    async def _reset_domain_dir(self, output_root: Path, domain_slug: str) -> None:
        """Borra `output_root/<domain_slug>/` si ya existía de una reconstrucción
        anterior, para que documentos que ya no pertenecen a este dominio (o que
        se eliminaron) no queden como sub-carpetas huérfanas."""
        domain_dir = output_root / domain_slug
        if domain_dir.is_dir() or domain_dir.is_symlink():
            await asyncio.to_thread(_remove_dir_or_link, domain_dir)

    async def delete_output(self, project: Project, context: Context) -> None:
        """Borra `<project.root_path>/<context.output_folder_name>/` por completo, si existe.

        Usado al eliminar el contexto de un proyecto
        para volver al estado anterior a la primera construcción — sin esto, la
        copia física quedaría huérfana en disco tras borrar `context.json`. Si la
        carpeta es un enlace, se quita el enlace (nunca su destino).

        Raises:
            InvalidPathError: Si `context.output_folder_name` no es válido (L-8f) o la raíz del proyecto pasa por un
                enlace simbólico.
        """
        output_root = Path(project.root_path) / validate_output_folder_name(context.output_folder_name)
        await asyncio.to_thread(self.check_output_root, output_root.parent)
        if await asyncio.to_thread(output_root.is_symlink) or await asyncio.to_thread(output_root.is_dir):
            await asyncio.to_thread(_remove_dir_or_link, output_root)

    async def _copy_document(self, output_root: Path, organized_path: str, document: DomainDocument) -> None:
        await asyncio.to_thread(self._copy_document_sync, output_root, organized_path, document)

    @staticmethod
    def _copy_document_sync(output_root: Path, organized_path: str, document: DomainDocument) -> None:
        """Copia los artefactos de `document` a la carpeta de `organized_path` sin seguir enlaces; si falla, borra lo copiado."""
        artifacts = _checked_artifacts(document)
        target_dir = ensure_no_symlinks(output_root.joinpath(*PurePosixPath(organized_path).parent.parts))
        created = not os.path.lexists(target_dir)
        try:
            _copy_artifacts(document, artifacts, target_dir)
        except OSError:
            if created:
                remove_tree(target_dir, ignore_errors=True)
            raise

    @staticmethod
    def _update_document_sync(output_root: Path, organized_path: str, document: DomainDocument, work_dir: Path, checked: set[Path]) -> None:
        """Deja al día la copia de `document` (4.1.0): la conserva si vale o la prepara en `work_dir` y la cambia por la
        anterior. Si falla no queda ninguna copia, como en la completa."""
        target_dir = output_root.joinpath(*PurePosixPath(organized_path).parent.parts)
        try:
            if _is_current(document, target_dir, checked):
                return
            artifacts = _checked_artifacts(document)
            _copy_artifacts(document, artifacts, work_dir)
            ensure_no_symlinks(target_dir.parent)
            target_dir.parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(target_dir):
                previous = work_dir.with_name(f"{work_dir.name}-anterior")
                _rename(target_dir, previous)
                _rename(work_dir, target_dir)
                with contextlib.suppress(OSError):  # lo que quede se borra con la carpeta temporal
                    _remove_entry(previous)
            else:
                _rename(work_dir, target_dir)
        except OSError:
            try:
                ensure_no_symlinks(target_dir.parent)
                _remove_entry(target_dir)
            except OSError as exc:
                logger.error("No se pudo borrar la copia anterior de '%s', que no está al día: %s", document.source_path, exc)
            raise


@dataclass(frozen=True)
class _Artifacts:
    """Los ficheros de origen de un documento, ya comprobados (sin enlaces)."""

    source: Path
    markdown: Path
    json_file: Path
    images_dir: Path | None


def _checked_artifacts(document: DomainDocument) -> _Artifacts:
    """Todo se comprueba antes de copiar nada: un enlace en cualquier artefacto no deja ni una copia parcial."""
    source, markdown, json_file = Path(document.source_path), Path(document.markdown_path), Path(document.json_path)
    for artifact in (source, markdown, json_file):
        ensure_no_symlinks(artifact)
    images_dir: Path | None = None
    if document.images_dir is not None:
        images_dir = ensure_no_symlinks(document.images_dir)
        if os.path.isdir(images_dir):
            ensure_tree_has_no_symlinks(images_dir)
        else:
            images_dir = None
    return _Artifacts(source, markdown, json_file, images_dir)


def _copy_artifacts(document: DomainDocument, artifacts: _Artifacts, target_dir: Path) -> None:
    """Copia los artefactos a `target_dir` (que se crea si falta) sin seguir enlaces."""
    target_dir.mkdir(parents=True, exist_ok=True)
    # Con `overwrite`: la carpeta es solo de este documento (L-8d); solo pisa restos de una copia anterior.
    for artifact in (artifacts.source, artifacts.markdown, artifacts.json_file):
        copy_file_nofollow(artifact, target_dir / artifact.name, overwrite=True)
    if artifacts.images_dir is not None:
        # Mismo layout relativo ("img/<stem>/") que asume la referencia
        # `![](img/<stem>/imagen.png)` del `.md` (ver `converter.resolve_images_dir`)
        # — el `.md` no se reescribe, así que la carpeta debe quedar sibling
        # con el mismo nombre para que la ruta relativa siga resolviendo.
        copy_tree_nofollow(artifacts.images_dir, target_dir / "img" / artifacts.markdown.stem)


def _is_current(document: DomainDocument, target_dir: Path, checked: set[Path]) -> bool:
    """Si `target_dir` tiene exactamente lo que dejaría copiar `document`: mismos ficheros, tamaños y fechas (4.1.0; ver
    `_same_date`).

    Ante un enlace o cualquier error al mirar, `False`: se intenta copiar de nuevo, y es la copia la que lo comprueba
    todo. `checked` son las carpetas ya vistas sin enlaces en esta ejecución: revisarlas por cada documento costaba más
    que comparar. Solo sirve para decidir si se conserva; antes de copiar se revisa la ruta entera.
    """

    def folder_without_links(folder: Path) -> None:
        if folder not in checked:
            ensure_no_symlinks(folder)
            checked.add(folder)

    try:
        # En el orden en que se copian: si dos se llaman igual (un original `.md`), queda el último.
        expected: dict[str, tuple[int, int] | None] = {}
        for file in (Path(document.source_path), Path(document.markdown_path), Path(document.json_path)):
            folder_without_links(file.parent)
            expected[file.name] = _signature(os.lstat(file))
        if document.images_dir is not None and os.path.lexists(document.images_dir):
            images_dir, folder = Path(document.images_dir), f"img/{Path(document.markdown_path).stem}"
            folder_without_links(images_dir.parent)
            if _signature(os.lstat(images_dir)) is None:
                expected |= {"img": None, folder: None} | _snapshot(images_dir, f"{folder}/")
        folder_without_links(target_dir.parent)
        return _signature(os.lstat(target_dir)) is None and _matches(_snapshot(target_dir), expected)
    except OSError:
        return False


def _matches(copies: dict[str, tuple[int, int] | None], expected: dict[str, tuple[int, int] | None]) -> bool:
    """Si están los mismos ficheros y carpetas, y cada copia tiene el tamaño y la fecha de su origen."""
    if copies.keys() != expected.keys():
        return False
    for name, source in expected.items():
        copy = copies[name]
        if copy is None or source is None:
            if copy is not source:
                return False
        elif copy[0] != source[0] or not _same_date(copy[1], source[1]):
            return False
    return True


def _same_date(copy_ns: int, source_ns: int) -> bool:
    """Si `copy_ns` es la fecha del origen, exacta o truncada a lo que guarda el destino (`_DATE_STEPS_NS`).

    No es un margen: solo vale el valor truncado, así que otra fecha del mismo segundo no pasa por buena.
    """
    return copy_ns == source_ns or any(copy_ns == source_ns - source_ns % step for step in _DATE_STEPS_NS)


def _signature(st: os.stat_result) -> tuple[int, int] | None:
    """Tamaño y fecha (ns) de un fichero; `None` si es una carpeta.

    Raises:
        OSError: Ni una cosa ni la otra: un enlace o una unión de Windows, por ejemplo.
    """
    if is_link_stat(st):
        raise OSError("Es un enlace (no se sigue)")
    if stat.S_ISDIR(st.st_mode):
        return None
    if not stat.S_ISREG(st.st_mode):
        raise OSError("No es una carpeta ni un fichero normal")
    return st.st_size, st.st_mtime_ns


def _snapshot(folder: Path, prefix: str = "") -> dict[str, tuple[int, int] | None]:
    """`_signature` de todo lo que hay en `folder`, por ruta relativa. Con `lstat` de cada fichero: en Windows, el tamaño y
    la fecha que da el listado de la carpeta pueden ir atrasados."""
    found: dict[str, tuple[int, int] | None] = {}
    for name in os.listdir(folder):
        path = folder / name
        signature = found[prefix + name] = _signature(os.lstat(path))
        if signature is None:
            found |= _snapshot(path, f"{prefix}{name}/")
    return found


_Tree = dict[str, dict[str, set[str]]]
"""Carpetas que tiene que haber: dominio → tipo → carpeta de cada documento."""


def _expected_tree(slugs: list[str], organized_paths: list[str]) -> _Tree:
    tree: _Tree = {slug: {} for slug in slugs}
    for path in organized_paths:
        slug, tipo, folder, _markdown = PurePosixPath(path).parts
        tree[slug].setdefault(tipo, set()).add(folder)
    return tree


def _start_incremental(output_root: Path, tree: _Tree) -> Path:
    """Quita lo que impediría escribir (enlaces o ficheros en el sitio de una carpeta), ajusta mayúsculas y crea la
    carpeta temporal, que devuelve."""
    output_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=_STAGING_PREFIX, dir=output_root))
    try:
        _match_case(output_root, tree)
        for slug, tipos in tree.items():
            domain_dir = output_root / slug
            if domain_dir.is_symlink() or domain_dir.is_junction():
                os.unlink(domain_dir)
            if not domain_dir.is_dir():
                continue
            _match_case(domain_dir, tipos)
            for tipo, folders in tipos.items():
                tipo_dir = domain_dir / tipo
                if tipo_dir.is_symlink() or tipo_dir.is_junction() or tipo_dir.is_file():
                    _remove_entry(tipo_dir)
                if tipo_dir.is_dir():
                    _match_case(tipo_dir, folders)
    except BaseException:
        remove_tree(staging, ignore_errors=True)
        raise
    return staging


def _match_case(parent: Path, names: Collection[str]) -> None:
    """Donde no se distinguen mayúsculas (Windows, SMB), renombra «Calidad» a «calidad» si ahora se espera así."""
    present = set(os.listdir(parent))
    for name in set(names) - present:
        for other in present - set(names):
            if _is_same_entry(parent, other, name):
                os.rename(parent / other, parent / name)


def _is_same_entry(parent: Path, name: str, expected: str) -> bool:
    """Si `name` y `expected` son la misma entrada de `parent` (en Windows y SMB, «Acta» y «acta»)."""
    if name == expected:
        return True
    if _collision_key(name) != _collision_key(expected):
        return False
    try:
        return os.path.samestat(os.lstat(parent / name), os.lstat(parent / expected))
    except OSError:
        return False


def _remove_unexpected(output_root: Path, tree: _Tree) -> None:
    """Borra lo que la copia completa no habría dejado. En la raíz, solo carpetas: los ficheros son del sitio.

    Raises:
        OSError: Algo no se pudo borrar. No se calla: seguiría publicándose un documento que ya no está en el contexto.
    """

    def sweep(folder: Path, names: Collection[str], *, only_dirs: bool = False) -> None:
        for name in os.listdir(folder):
            path = folder / name
            if any(_is_same_entry(folder, name, expected) for expected in ((name,) if name in names else names)) or (only_dirs and not path.is_dir()):
                continue
            _remove_entry(path)
            logger.info("Copia obsoleta eliminada tras reorganizar: %s", path)

    sweep(output_root, tree, only_dirs=True)
    for slug, tipos in tree.items():
        domain_dir = output_root / slug
        if not domain_dir.is_dir():
            continue
        sweep(domain_dir, tipos)
        for tipo, folders in tipos.items():
            if (domain_dir / tipo).is_dir():
                sweep(domain_dir / tipo, folders)
                _remove_if_empty(domain_dir / tipo)
        _remove_if_empty(domain_dir)


def _remove_if_empty(folder: Path) -> None:
    with contextlib.suppress(OSError):
        folder.rmdir()


def _rename(source: Path, target: Path) -> None:
    """`os.rename`, repetido si Windows lo deniega un momento (ver `_RENAME_RETRY_DELAYS`)."""
    for delay in _RENAME_RETRY_DELAYS:
        try:
            os.rename(source, target)
            return
        except PermissionError:
            time.sleep(delay)
    os.rename(source, target)


def _remove_entry(path: Path) -> None:
    """Borra lo que haya en `path`: una carpeta entera, un fichero o un enlace (nunca su destino). Si no existe, nada."""
    if path.is_symlink() or path.is_junction() or path.is_dir():
        _remove_dir_or_link(path)
    elif os.path.lexists(path):
        if os.name == "nt":
            os.chmod(path, stat.S_IWRITE)  # Windows no borra un fichero de solo lectura
        os.unlink(path)


def _remove_dir_or_link(path: Path) -> None:
    """Borra la carpeta `path` entera o, si es un enlace (o una unión de Windows), solo el enlace; si no existe, nada."""
    if path.is_symlink() or path.is_junction():
        os.unlink(path)
    elif path.is_dir():
        remove_tree(path)


__all__ = ["Reorganizer", "assign_organized_paths", "resolve_document_slug_parts", "resolve_organized_paths"]
