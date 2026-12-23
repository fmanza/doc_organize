"""
Deduplicacion y resolucion de conflictos de version (REQ-005).
"""

import asyncio
import errno
import hashlib
import os
import shutil
import stat
import uuid

from collections.abc import Mapping
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np

from rapidfuzz import fuzz, process, utils

from doc_organize.core.constants import DEDUP_HISTORY_JSONL_NAME, DEDUP_REPORT_JSON_NAME
from doc_organize.core.exceptions import InvalidPathError
from doc_organize.core.models import ConversionResult, DeduplicationReport, DedupMode, DocumentMetadata, DuplicateGroup, DuplicateReason
from doc_organize.projects.layout import duplicate_conversions_dir
from doc_organize.utils.io_retry import retry_io_async
from doc_organize.utils.logging import get_logger
from doc_organize.utils.path_utils import _copy_nofollow, _open_dir_nofollow, ensure_no_symlinks
from doc_organize.utils.version_names import VersionName, read_version_name

#: Filas de la matriz de nombres parecidos que se calculan a la vez: la memoria crece con los documentos, no con su cuadrado.
_FUZZY_BLOCK_ROWS = 512


class DeduplicationManager:
    """Detecta duplicados exactos y conflictos de version, y los resuelve.

    `find_duplicates` es sincrono: solo compara metadatos ya calculados
    (hash, nombre, fecha de modificacion), sin tocar disco.
    `resolve_duplicates` es async porque mueve archivos en el sistema de
    ficheros. Por defecto se conserva el documento mas antiguo de cada
    grupo, salvo en los conflictos de version, donde se conserva la mas nueva
    (4.0.0; `user_choice` permite sobrescribir esa eleccion).

    Attributes:
        logger (logging.Logger): Logger estructurado de la instancia.

    Example:
        >>> import asyncio, tempfile
        >>> async def main():
        ...     source_dir = Path(tempfile.mkdtemp())
        ...     original = source_dir / "a.pdf"
        ...     copia = source_dir / "a_copy.pdf"
        ...     original.write_bytes(b"contenido-identico")
        ...     copia.write_bytes(b"contenido-identico")
        ...     documents = [
        ...         DocumentMetadata(full_path=str(original), display_name="a.pdf", extension="pdf",
        ...             size_bytes=19, modified_time=1.0, sha256_hash="hash-igual"),
        ...         DocumentMetadata(full_path=str(copia), display_name="a_copy.pdf", extension="pdf",
        ...             size_bytes=19, modified_time=2.0, sha256_hash="hash-igual"),
        ...     ]
        ...     manager = DeduplicationManager()
        ...     groups = manager.find_duplicates(documents)
        ...     duplicates_dir = Path(tempfile.mkdtemp())
        ...     report = await manager.resolve_duplicates(groups, duplicates_dir)
        ...     return report.total_exact_duplicates
        >>> asyncio.run(main())
        1
    """

    def __init__(self, *, io_retries: int = 0, io_retry_backoff_s: float = 1.0) -> None:
        """Crea el gestor.

        Args:
            io_retries: Reintentos de cada copia (`mode="copy"`) ante errores de E/S transitorios (G11, 1.1.0); 0 por
                defecto. Mover no se reintenta: un movimiento a medias entre volúmenes puede dejar el fichero en los
                dos sitios.
            io_retry_backoff_s: Espera antes del primer reintento; se duplica en cada uno.
        """
        self.logger = get_logger(__name__)
        self._io_retries = io_retries
        self._io_retry_backoff_s = io_retry_backoff_s

    def find_duplicates(self, docs: list[DocumentMetadata], fuzzy_threshold: int | None = None) -> list[DuplicateGroup]:
        """Agrupa `docs` en duplicados exactos (mismo hash), conflictos de
        version y, si se indica `fuzzy_threshold`, similitud aproximada de
        nombre sobre lo que quede sin agrupar tras las dos pasadas anteriores.

        Un conflicto de version (4.0.0) son dos o mas ficheros de la **misma
        carpeta y extension**, con hash distinto, cuyo nombre solo difiere en una
        marca de version: un numero (`v2`, `rev 3`), `final`, `borrador`,
        `draft`, `- copia` o `(1)`. Se conserva la mas nueva: el numero mas alto y,
        si algun fichero no lleva numero, la fecha mas reciente entre ese y la
        version mas alta.

        `fuzzy_threshold` es `None` por defecto (retrocompatible, cero
        regresiones): sin él, el comportamiento es idéntico al de antes de esta
        tercera pasada. Cuando se indica (0-100, score RapidFuzz normalizado),
        cada documento aun sin agrupar se compara por `display_name` contra el
        resto vía `rapidfuzz.process.cdist` (vectorizado en C, no un doble bucle
        Python) y se agrupan por componentes conexas del grafo de similitud
        (pares con score >= `fuzzy_threshold`), sin exigir que TODOS los pares
        de un grupo superen el umbral entre sí -- ver `_build_fuzzy_groups()`.

        Los grupos `FUZZY_NAME_MATCH` resultantes nunca deben pasar por la
        resolución automática masiva de "Buscar duplicados"
        (`ScanCommand.deduplicate_streaming`, que llama a este método sin
        `fuzzy_threshold`): al ser coincidencias probabilísticas por nombre,
        solo se resuelven desde el formulario interactivo de "Revisar
        Duplicados", donde el usuario elige explícitamente qué archivo
        conservar por grupo.
        """
        groups: list[DuplicateGroup] = []
        by_hash: dict[str, list[DocumentMetadata]] = {}
        for doc in docs:
            by_hash.setdefault(doc.sha256_hash, []).append(doc)

        unique_hash_docs: list[DocumentMetadata] = []
        for hash_docs in by_hash.values():
            if len(hash_docs) > 1:
                groups.append(self._build_group(hash_docs, DuplicateReason.EXACT_DUPLICATE))
            else:
                unique_hash_docs.append(hash_docs[0])

        by_base: dict[tuple[str, str, str], list[tuple[DocumentMetadata, VersionName]]] = {}
        for doc in unique_hash_docs:
            name = read_version_name(doc.display_name)
            by_base.setdefault((str(Path(doc.full_path).parent), name.base, doc.extension), []).append((doc, name))

        for members in by_base.values():
            if _are_versions([name for _, name in members]):
                groups.append(self._build_group([doc for doc, _ in members], DuplicateReason.VERSION_CONFLICT, canonical=_newest_version(members)))

        if fuzzy_threshold is not None:
            grouped_paths = {doc.full_path for group in groups for doc in [group.canonical_doc, *group.duplicates]}
            remaining = [doc for doc in unique_hash_docs if doc.full_path not in grouped_paths]
            groups.extend(self._build_fuzzy_groups(remaining, fuzzy_threshold))

        self.logger.info("Deduplicación: %s grupos detectados sobre %s documentos", len(groups), len(docs))
        return groups

    async def move_group(
        self,
        group: DuplicateGroup,
        duplicates_dir: Path,
        *,
        mode: DedupMode = "move",
        relative_to: Path | None = None,
        conversions: Mapping[str, ConversionResult] | None = None,
        conversion_dir: Path | None = None,
    ) -> tuple[int, int, list[str]]:
        """Mueve los documentos descartados de un único `group` a `duplicates_dir`.

        Devuelve `(duplicados_exactos_movidos, conflictos_de_version_resueltos,
        rutas_fallidas)` de este grupo (0/`[]` en lo que no aplique, según
        `group.reason`). Extraído de `resolve_duplicates()` (que lo reutiliza en
        su propio bucle) para que `ScanCommand.deduplicate_streaming()` pueda
        yieldear progreso por grupo sin duplicar la lógica de movimiento --
        mismo criterio que la relación entre `DocumentConverter.convert_document()`
        (por documento) y el bucle de `ScanCommand._convert_documents()`.

        Resiliencia por fichero (AUDIT_CODE, sesión 2026-09-04): si mover un
        documento falla (`OSError` -- permiso denegado, fichero ausente/bloqueado,
        colisión doble tras sufijo de hash), se registra en `rutas_fallidas` y se
        sigue con el resto del grupo, en vez de abortar el grupo entero (y, en
        cascada, el resto del lote) por un único fichero -- mismo criterio que
        `DocumentConverter.convert_document()` aísla un documento del resto del
        batch de conversión.

        `mode` (L-6): `move` (por defecto, como siempre), `copy` (copia a `duplicates_dir` sin tocar el origen, apto
        para orígenes de solo lectura) o `report_only` (no toca ningún fichero; los descartados solo se cuentan).

        `relative_to` (L-11a): ver `_move_to_duplicates`; un documento que no cuelgue de esa carpeta cuenta como fallido.

        `conversions` (2.2.0): la conversión de cada original, por `full_path`. En modo `move`, la del descartado (su
        `.md`, su `.json` y su carpeta de imágenes) se mueve con él a `duplicates_dir/Conversión/`, replicando su ruta
        relativa a `conversion_dir`: así deja de entrar en el contexto y se puede devolver a su sitio sin volver a
        convertir. Si un artefacto no se puede mover, su ruta va a `rutas_fallidas` (el original ya se movió). En `copy`
        y `report_only` la conversión no se toca (en `copy`, ver `exclude_from_context`). Los grupos por contenido
        (`SAME_CONTENT`, `SEMANTIC_CONTENT_MATCH`) cuentan, como los de nombre parecido, en el segundo valor.
        """
        keep = group.user_choice or group.canonical_doc
        # Sin `relative_to`, la misma llamada que antes de L-11a (compatibilidad con quien sustituye _move_to_duplicates).
        extra: dict[str, Any] = {"relative_to": relative_to} if relative_to is not None else {}
        to_move = [doc for doc in [group.canonical_doc, *group.duplicates] if doc.full_path != keep.full_path]
        moved = 0
        failed_paths: list[str] = []
        for doc in to_move:
            if mode == "report_only":
                moved += 1
                continue
            try:
                if mode == "copy":
                    await retry_io_async(
                        partial(self._move_to_duplicates, Path(doc.full_path), duplicates_dir, doc.sha256_hash, copy=True, **extra),
                        retries=self._io_retries,
                        backoff_s=self._io_retry_backoff_s,
                        what=f"copiar '{doc.full_path}' a duplicados",
                    )
                else:
                    await self._move_to_duplicates(Path(doc.full_path), duplicates_dir, doc.sha256_hash, **extra)
            except OSError as exc:
                self.logger.warning("No se pudo %s '%s' a duplicados: %s", "copiar" if mode == "copy" else "mover", doc.full_path, exc)
                failed_paths.append(doc.full_path)
                continue
            moved += 1
            if mode == "move" and conversions and doc.full_path in conversions:
                failed_paths.extend(await self._move_conversion(conversions[doc.full_path], duplicates_dir, doc.sha256_hash, conversion_dir))
        if group.reason == DuplicateReason.EXACT_DUPLICATE:
            return moved, 0, failed_paths
        return 0, moved, failed_paths

    async def _move_conversion(self, conversion: ConversionResult, duplicates_dir: Path, sha256_hash: str, conversion_dir: Path | None) -> list[str]:
        """Mueve los artefactos de `conversion` que existan a `duplicates_dir/Conversión/` (2.2.0); devuelve los que no
        se pudieron mover.

        La carpeta de imágenes se mueve fichero a fichero con la misma transferencia que los originales (en POSIX solo
        mueve ficheros normales, sin seguir enlaces): un enlace dentro de ella no se sigue y cuenta como fallido. La
        carpeta, ya vacía, se borra al final.
        """
        target = duplicate_conversions_dir(duplicates_dir)
        extra: dict[str, Any] = {"relative_to": conversion_dir} if conversion_dir is not None else {}
        failed: list[str] = []

        async def move(path: Path) -> None:
            try:
                await self._move_to_duplicates(path, target, sha256_hash, **extra)
            except OSError as exc:
                self.logger.warning("No se pudo mover la conversión '%s' a duplicados: %s", path, exc)
                failed.append(str(path))

        for artifact in (conversion.markdown_path, conversion.json_path):
            if artifact and os.path.lexists(artifact):
                await move(Path(artifact))
        if conversion.images_dir and os.path.lexists(conversion.images_dir):
            for path in await asyncio.to_thread(_files_without_links, Path(conversion.images_dir), failed):
                await move(path)
            await asyncio.to_thread(_remove_empty_dirs, Path(conversion.images_dir))
        return failed

    async def finalize_report(
        self,
        groups: list[DuplicateGroup],
        duplicates_dir: Path,
        exact_moved: int,
        version_resolved: int,
        started_at: datetime | None = None,
        failed_paths: list[str] | None = None,
        report_dir: Path | None = None,
        mode: DedupMode = "move",
    ) -> DeduplicationReport:
        """Construye el `DeduplicationReport` de una resolución ya completada
        (todos los grupos ya movidos vía `move_group`), escribe
        `DEDUP_REPORT.json` (solo el último run) y añade una línea a
        `DEDUP_HISTORY.jsonl` (histórico acumulado de todas las ejecuciones).

        Público (no un detalle interno de `resolve_duplicates()`):
        `ScanCommand.deduplicate_streaming()` también lo llama, tras su propio
        bucle con progreso por grupo -- mismo criterio de "no importar símbolos
        privados entre módulos" ya establecido en el proyecto.

        `started_at` es opcional (compatibilidad con llamadores no adaptados):
        cuando se pasa, `duration_seconds` cubre desde ahí hasta que este método
        termina -- el llamador debe capturarlo *antes* de detectar los grupos
        (`find_duplicates`/re-escaneo), no solo antes de mover ficheros, para que
        la duración mostrada en pantalla represente la operación completa
        ("Buscar duplicados"), igual que `ScanRunReport` cubre el run entero de
        Escanear. Si se omite, `DeduplicationReport.duration_seconds` queda en
        `None` (sin dato) en vez de medir solo el movimiento de ficheros, que
        sería una duración parcial engañosa.

        `report_dir` (L-5) separa el estado de las salidas: `DEDUP_REPORT.json` y
        `DEDUP_HISTORY.jsonl` se escriben ahí en lugar de en `duplicates_dir` (por
        defecto). Ver `ProjectLayout.dedup_report_dir`.
        """
        finished_at = datetime.now(UTC)
        target_dir = report_dir if report_dir is not None else duplicates_dir
        await asyncio.to_thread(target_dir.mkdir, parents=True, exist_ok=True)
        audit_path = target_dir / DEDUP_REPORT_JSON_NAME
        report = DeduplicationReport(
            mode=mode,
            timestamp=finished_at.isoformat(),
            total_exact_duplicates=exact_moved,
            total_version_conflicts=version_resolved,
            duplicates_folder_path=str(duplicates_dir),
            started_at=started_at.isoformat() if started_at else None,
            duration_seconds=(finished_at - started_at).total_seconds() if started_at else None,
            failed_paths=failed_paths or [],
            audit_json_path=str(audit_path),
            groups=groups,
        )
        await asyncio.to_thread(audit_path.write_text, report.model_dump_json(indent=2), encoding="utf-8")
        await self._append_to_history(target_dir, report)
        return report

    async def resolve_duplicates(
        self,
        groups: list[DuplicateGroup],
        duplicates_dir: Path,
        started_at: datetime | None = None,
        *,
        report_dir: Path | None = None,
        mode: DedupMode = "move",
        relative_to: Path | None = None,
        conversions: Mapping[str, ConversionResult] | None = None,
        conversion_dir: Path | None = None,
    ) -> DeduplicationReport:
        """Mueve los documentos descartados de cada grupo a `duplicates_dir`,
        preservando su estructura de directorios original (la ruta absoluta, o
        la relativa a `relative_to` si se indica; ver `_move_to_duplicates`), y escribe
        `DEDUP_REPORT.json` (solo el último run) y añade una línea a
        `DEDUP_HISTORY.jsonl` (histórico acumulado de todas las ejecuciones).

        Composición de `move_group()` (bucle, sin progreso) + `finalize_report()`
        (persistencia) -- la vía "todo de una vez" de un resolver
        interactivo. `ScanCommand.
        deduplicate_streaming()` usa las mismas dos primitivas por separado, con
        eventos de progreso entre medias.

        `started_at` es opcional, ver `finalize_report()`.

        Aplica **solo** los `groups` recibidos (p. ej. los confirmados de una vista previa de `find_duplicates`, que se
        identifican por su `group_id` estable). `mode`: ver `move_group` (L-6); con `report_only` no se crea
        `duplicates_dir` ni se toca ningún fichero, solo se escribe el informe. `conversions` y `conversion_dir`
        (2.2.0): ver `move_group`.
        """
        duplicates_dir = Path(duplicates_dir)
        self.check_duplicates_dir(duplicates_dir)
        # Con los valores por defecto, la misma llamada que antes de L-6 (compatibilidad con quien sustituye move_group).
        group_kwargs: dict[str, Any] = {}
        if mode != "move":
            group_kwargs["mode"] = mode
        if relative_to is not None:
            group_kwargs["relative_to"] = relative_to
        if conversions:
            group_kwargs["conversions"] = conversions
            if conversion_dir is not None:
                group_kwargs["conversion_dir"] = conversion_dir
        if mode != "report_only":
            await asyncio.to_thread(duplicates_dir.mkdir, parents=True, exist_ok=True)

        exact_moved = 0
        version_resolved = 0
        failed_paths: list[str] = []
        for group in groups:
            exact, version, group_failed = await self.move_group(group, duplicates_dir, **group_kwargs)
            exact_moved += exact
            version_resolved += version
            failed_paths.extend(group_failed)

        report = await self.finalize_report(
            groups,
            duplicates_dir,
            exact_moved,
            version_resolved,
            started_at,
            failed_paths=failed_paths,
            report_dir=report_dir,
            mode=mode,
        )
        self.logger.info(
            "Deduplicación resuelta: %s duplicados exactos, %s conflictos de versión%s",
            exact_moved,
            version_resolved,
            f", {len(failed_paths)} fallidos" if failed_paths else "",
        )
        return report

    @staticmethod
    def check_duplicates_dir(duplicates_dir: Path) -> None:
        """Rechaza un `duplicates_dir` que sea (o pase por) un enlace simbólico, antes de escribir nada (L-11a, G26).

        Raises:
            InvalidPathError: si algún tramo existente de `duplicates_dir` es un enlace.
        """
        try:
            ensure_no_symlinks(duplicates_dir)
        except OSError as exc:
            raise InvalidPathError(f"La carpeta de duplicados no puede ser ni contener un enlace simbólico: {exc}") from exc

    @staticmethod
    async def _append_to_history(duplicates_dir: Path, report: DeduplicationReport) -> None:
        """Añade `report` como una línea a `DEDUP_HISTORY.jsonl` (append, nunca
        sobrescribe): a diferencia de `DEDUP_REPORT.json` (solo el último run),
        este fichero acumula todas las ejecuciones para poder consultarlas —
        tanto las lanzadas desde "Buscar duplicados" como las del formulario
        interactivo de resolución manual, ambas pasan por aquí."""
        history_path = duplicates_dir / DEDUP_HISTORY_JSONL_NAME
        line = report.model_dump_json() + "\n"

        def _append() -> None:
            with history_path.open("a", encoding="utf-8") as handle:
                handle.write(line)

        await asyncio.to_thread(_append)

    @staticmethod
    def _build_fuzzy_groups(docs: list[DocumentMetadata], fuzzy_threshold: int) -> list[DuplicateGroup]:
        """Agrupa `docs` (ya sin duplicados exactos ni conflictos de versión) por
        similitud aproximada de `display_name`, normalizando cada nombre antes de
        comparar: se quita la extensión (`Path.stem`) y se pasa por
        `rapidfuzz.utils.default_process` (pliega a minúsculas y convierte
        cualquier separador no alfanumérico -- `_`, `-`, espacios repetidos -- en
        un único espacio). Sin esto, dos nombres que solo difieren en el
        separador (`informe-ventas` vs `informe_ventas`) o que comparten
        extensión larga penalizan el score sin motivo real.

        Usa `fuzz.WRatio` como scorer -- no `fuzz.ratio` (distancia Indel/
        Levenshtein pura) -- porque `WRatio` combina ratio simple y
        partial-ratio según la diferencia de longitud entre cadenas: capta el
        caso común de nombres de fichero con sufijos añadidos (copias,
        revisiones, fechas), donde uno es sustancialmente prefijo/substring del
        otro y `ratio` penaliza fuerte solo por la diferencia de longitud.

        Usa `rapidfuzz.process.cdist` para calcular los scores por bloques de
        filas (vectorizado en C), cada pareja una sola vez, y `numpy` para extraer
        de cada bloque los pares con score >= `fuzzy_threshold` -- ningún doble
        bucle Python sobre pares de nombres, solo sobre las aristas ya filtradas.
        Por bloques (4.0.0) la memoria no crece con el cuadrado de los documentos.
        Esos pares se agrupan por componentes conexas (union-find): dos
        documentos terminan en el mismo grupo si hay una cadena de pares que los
        conecta, sin exigir que absolutamente todos los pares del grupo superen
        el umbral entre sí (REQ de negocio: no asumir transitividad estricta).
        """
        if len(docs) < 2:
            return []

        names = [utils.default_process(Path(doc.display_name).stem) for doc in docs]

        parent = list(range(len(docs)))

        def find(index: int) -> int:
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(a: int, b: int) -> None:
            root_a, root_b = find(a), find(b)
            if root_a != root_b:
                parent[root_a] = root_b

        for start in range(0, len(names), _FUZZY_BLOCK_ROWS):
            # Solo las columnas desde `start`: las anteriores ya se compararon en su bloque.
            scores = process.cdist(
                names[start : start + _FUZZY_BLOCK_ROWS], names[start:], scorer=fuzz.WRatio, score_cutoff=fuzzy_threshold, workers=-1
            )
            for i, j in np.argwhere(np.triu(scores >= fuzzy_threshold, k=1)).tolist():
                union(start + i, start + j)

        components: dict[int, list[DocumentMetadata]] = {}
        for index, doc in enumerate(docs):
            components.setdefault(find(index), []).append(doc)

        return [DeduplicationManager._build_group(members, DuplicateReason.FUZZY_NAME_MATCH) for members in components.values() if len(members) > 1]

    @staticmethod
    def stable_group_id(docs: list[DocumentMetadata], reason: DuplicateReason) -> str:
        """Id del grupo derivado de su razón y de las rutas y hashes de sus miembros (L-6).

        Estable entre ejecuciones mientras el grupo no cambie: un consumidor puede pedir confirmación sobre una vista
        previa y aplicar después solo los grupos confirmados. Tiene forma de UUID.
        """
        material = "\n".join([reason.value, *sorted(f"{doc.full_path}|{doc.sha256_hash}" for doc in docs)])
        return str(uuid.UUID(hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]))

    @staticmethod
    def _build_group(docs: list[DocumentMetadata], reason: DuplicateReason, *, canonical: DocumentMetadata | None = None) -> DuplicateGroup:
        if canonical is None:
            # Empate de fecha → ruta menor (2.4.1), como `same_content`: el canónico no depende del orden del escaneo.
            canonical = min(docs, key=lambda d: (d.modified_time, d.full_path))
        duplicates = [doc for doc in docs if doc.full_path != canonical.full_path]
        return DuplicateGroup(
            group_id=DeduplicationManager.stable_group_id(docs, reason),
            canonical_doc=canonical,
            duplicates=duplicates,
            reason=reason,
            user_choice=None,
        )

    async def _move_to_duplicates(
        self, source: Path, duplicates_dir: Path, sha256_hash: str, *, copy: bool = False, relative_to: Path | None = None
    ) -> None:
        """Mueve `source` replicando su ruta absoluta (salvo la unidad/raiz)
        bajo `duplicates_dir`; si el destino ya existe, se le añade un
        sufijo con el hash para no sobrescribir nunca en silencio.

        Con `relative_to` (L-11a) se replica solo la ruta relativa a esa carpeta
        (`duplicados/2024/a.pdf` en lugar de `duplicados/mnt/origen/2024/a.pdf`),
        sin revelar rutas del servidor. Si `source` no cuelga de `relative_to`
        lanza `OSError` (fallo por fichero en `move_group`) en vez de recurrir a
        la ruta absoluta.

        No sigue enlaces simbólicos (L-11a, G26): ni `source` ni `duplicates_dir`
        se resuelven, y si algún tramo de cualquiera de los dos (o de la carpeta
        destino) es un enlace se lanza `OSError`. En POSIX el origen y el destino
        se abren tramo a tramo con `O_NOFOLLOW` y se mueven con `rename` relativo
        a esos descriptores, así que un enlace puesto justo antes de mover tampoco
        se sigue; en Windows (sin `dir_fd`) queda la comprobación con `lstat`.

        Si el destino ya sufijado con el hash **también** existe (AUDIT_CODE,
        sesión 2026-09-03), no se reintenta ni se sobrescribe: `shutil.move` cae
        a un fallback copy+unlink cuando `os.rename` falla por destino existente
        y ese fallback sobrescribe sin avisar en Windows — se rechaza
        explícitamente en vez de arriesgar esa pérdida silenciosa de datos.
        """
        await asyncio.to_thread(self._transfer_to_duplicates, source, duplicates_dir, sha256_hash, copy, relative_to)

    @staticmethod
    def _transfer_to_duplicates(source: Path, duplicates_dir: Path, sha256_hash: str, copy: bool, relative_to: Path | None) -> None:
        """Parte síncrona de `_move_to_duplicates` (se ejecuta en un hilo)."""
        # Rutas absolutas normalizadas sin resolver enlaces: sus partes nunca contienen "..".
        duplicates_abs = ensure_no_symlinks(duplicates_dir)
        source_abs = ensure_no_symlinks(source)
        if relative_to is None:
            relative_parts = source_abs.parts[1:] or (source_abs.name,)
        else:
            try:
                relative_parts = source_abs.relative_to(os.path.abspath(relative_to)).parts or (source_abs.name,)
            except ValueError as exc:
                raise OSError(f"No se pudo mover '{source_abs}' a duplicados: no cuelga de '{relative_to}'.") from exc
        target = duplicates_abs.joinpath(*relative_parts)
        if os.path.lexists(target):
            target = target.with_name(f"{target.stem}_{sha256_hash[:8]}{target.suffix}")
            if os.path.lexists(target):
                raise FileExistsError(
                    f"No se pudo mover '{source_abs}' a duplicados: el destino '{target}' ya existe "
                    "incluso tras añadir el sufijo de hash (colisión doble)."
                )

        target.parent.mkdir(parents=True, exist_ok=True)
        ensure_no_symlinks(target.parent)
        if _NOFOLLOW_DIR_FD:
            _transfer_nofollow(source_abs, target, copy=copy)
        elif copy:
            try:
                shutil.copy2(source_abs, target, follow_symlinks=False)
            except OSError:
                # Una copia a medias no debe quedarse en duplicados/ (ni desviar un reintento al nombre con sufijo, G11).
                target.unlink(missing_ok=True)
                raise
        else:
            shutil.move(source_abs, target)


def _are_versions(names: list[VersionName]) -> bool:
    """Si unos ficheros de la misma carpeta, base y extensión son versiones de un documento: alguno lleva marca.

    `foto (1)` y `foto (2)` sin un `foto` al lado no lo son: así nombra Windows los ficheros que se renombran juntos, que
    son documentos distintos.
    """
    return len(names) > 1 and any(name.marked for name in names) and not all(name.numbered_copy for name in names)


def _newest_version(members: list[tuple[DocumentMetadata, VersionName]]) -> DocumentMetadata:
    """La versión que se conserva (4.0.0): la de número más alto. Un fichero sin número no se puede comparar así (`informe`
    puede ser anterior a `informe_v1` o el que está en uso), y entonces decide la fecha entre ese y la más alta. Con la
    misma fecha, la ruta menor."""
    highest = max((name.numbers for _, name in members if name.numbers is not None), default=None)
    candidates = [doc for doc, name in members if name.numbers is None or name.numbers == highest]
    return min(candidates, key=lambda doc: (-doc.modified_time, doc.full_path))


# `dir_fd` + `O_NOFOLLOW` (POSIX): abrir cada tramo sin seguir enlaces y operar relativo a esos descriptores (los
# helpers viven en `utils.path_utils`, compartidos con `Reorganizer` desde 0.13.0).
_O_NOFOLLOW: int = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY: int = getattr(os, "O_DIRECTORY", 0)
_NOFOLLOW_DIR_FD = bool(_O_NOFOLLOW and _O_DIRECTORY) and {os.open, os.rename, os.unlink, os.stat} <= os.supports_dir_fd


def _files_without_links(folder: Path, failed: list[str]) -> list[Path]:
    """Los ficheros normales de `folder` y sus subcarpetas, sin entrar en enlaces: un enlace (o la propia `folder`, si
    lo es) va a `failed` y no se sigue."""
    if not stat.S_ISDIR(os.lstat(folder).st_mode):  # un enlace o un fichero suelto en lugar de la carpeta
        failed.append(str(folder))
        return []
    files: list[Path] = []
    with os.scandir(folder) as entries:
        for entry in sorted(entries, key=lambda item: item.name):
            if entry.is_symlink():
                failed.append(entry.path)
            elif entry.is_dir(follow_symlinks=False):
                files.extend(_files_without_links(Path(entry.path), failed))
            elif entry.is_file(follow_symlinks=False):
                files.append(Path(entry.path))
            else:
                failed.append(entry.path)
    return files


def _remove_empty_dirs(folder: Path) -> None:
    """Borra `folder` y sus subcarpetas si se quedaron vacías (nunca sigue enlaces ni borra ficheros)."""
    if not stat.S_ISDIR(os.lstat(folder).st_mode):
        return
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False) and not entry.is_symlink():
                _remove_empty_dirs(Path(entry.path))
    try:
        folder.rmdir()
    except OSError:
        pass  # queda algo que no se movió (un enlace, un fallo): la carpeta se queda


def _transfer_nofollow(source: Path, target: Path, *, copy: bool) -> None:
    """Mueve o copia `source` a `target` sin seguir enlaces en ningún tramo; nunca sobrescribe al copiar."""
    src_dir = _open_dir_nofollow(source.parent)
    try:
        dst_dir = _open_dir_nofollow(target.parent)
        try:
            if not copy:
                if not stat.S_ISREG(os.stat(source.name, dir_fd=src_dir, follow_symlinks=False).st_mode):
                    raise OSError(errno.ELOOP, "El origen no es un fichero normal (no se sigue)", str(source))
                try:
                    os.rename(source.name, target.name, src_dir_fd=src_dir, dst_dir_fd=dst_dir)
                    return
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
            _copy_nofollow(source, target, src_dir, dst_dir)
            if not copy:
                os.unlink(source.name, dir_fd=src_dir)
        finally:
            os.close(dst_dir)
    finally:
        os.close(src_dir)


__all__ = ["DeduplicationManager"]
