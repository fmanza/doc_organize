"""
Sub-fase semántica (2.0.0, G4, opt-in por D13): rellenar ejes vacíos comparando embeddings, sin llamar al modelo de
lenguaje.

Va después de las reglas y las decisiones y antes de la IA (`ContextBuilder.build(semantic=True)`). Para cada
documento con algún eje vacío (y no decidido por una persona) compara el vector de su extracto con el de cada valor del
catálogo («nombre. descripción. palabras clave»):

- en un eje de un valor, asigna el más parecido si la similitud llega al umbral **y** le saca `SEMANTIC_MARGIN` al
  segundo (si dos valores empatan, mejor dejarlo a la IA o a una persona);
- en un eje de varios valores, todos los que llegan al umbral, hasta 5.

Lo asignado queda con `classified_by="semantic"` y la similitud como confianza; la IA solo ve lo que siga vacío.

Desde 4.2.0 las similitudes se calculan con numpy, por bloques, en un hilo y mirando la cancelación. Lo que decide es siempre
`cosine`: numpy solo descarta lo que está claro, y los valores a menos de `SIMILARITY_ERROR` de un umbral, del margen o de un
empate se recalculan, así que las asignaciones son las mismas.
"""

from __future__ import annotations

import asyncio

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path

import numpy as np

from doc_organize.ai.embeddings import SIMILARITY_ERROR, EmbeddingIndex, cosine, similarity_rows
from doc_organize.ai.excerpt import build_document_excerpt
from doc_organize.ai.llm_client import LlmClient
from doc_organize.ai.services import MAX_CONTENT_CHARS, MAX_VALUES_PER_AXIS
from doc_organize.context.conversion_document import read_conversion_document
from doc_organize.core.constants import UNCLASSIFIED_SLUG
from doc_organize.core.exceptions import AiError
from doc_organize.core.models import AiPhaseStats, AxisValue, DomainDocument, TaxonomyAxis, TaxonomyEntry, TaxonomyManifest
from doc_organize.core.progress import CancelToken, checkpoint
from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

#: Similitud mínima por defecto para asignar un valor.
DEFAULT_SEMANTIC_THRESHOLD = 0.75
#: Ventaja mínima del mejor valor sobre el segundo en un eje de un valor.
SEMANTIC_MARGIN = 0.03
#: Ejemplos de documentos parecidos que recibe la IA por documento (G4).
DEFAULT_AI_EXAMPLES = 3
#: Confianza mínima en un eje que organiza para que un documento sirva de ejemplo (si no lo decidió una persona).
EXAMPLE_MIN_CONFIDENCE = 0.9
#: Un eje con más valores que esto se preselecciona: al modelo solo van los `PRESELECT_TOP` más parecidos.
PRESELECT_MIN_ENTRIES = 25
PRESELECT_TOP = 15


def entry_text(axis: TaxonomyAxis, entry: TaxonomyEntry) -> str:
    """El texto de un valor del catálogo que se compara con los documentos.

    Example:
        >>> entry_text(TaxonomyAxis(key="d", name="Dominios", entries=[TaxonomyEntry(slug="c", name="C")]),
        ...            TaxonomyEntry(slug="calidad", name="Calidad", description="Sistema de gestión", keywords=["ISO 9001"]))
        'Dominios: Calidad. Sistema de gestión. ISO 9001'
    """
    parts = [f"{axis.name}: {entry.name}", entry.description or "", ", ".join(entry.keywords)]
    return ". ".join(part for part in parts if part)


def best_values(document: list[float], entries: list[tuple[str, list[float]]], *, multiple: bool, threshold: float) -> list[tuple[str, float]]:
    """Los valores que se asignan a un eje: `(slug, similitud)`, del más parecido al menos.

    Example:
        >>> best_values([1.0, 0.0], [("a", [1.0, 0.0]), ("b", [0.0, 1.0])], multiple=False, threshold=0.75)
        [('a', 1.0)]
    """
    return _choose([(slug, cosine(document, vector)) for slug, vector in entries], multiple=multiple, threshold=threshold)


def _choose(similarities: list[tuple[str, float]], *, multiple: bool, threshold: float) -> list[tuple[str, float]]:
    """Las reglas de umbral, empate y tope sobre las similitudes de un eje, en el orden del catálogo."""
    scored = sorted(similarities, key=lambda item: item[1], reverse=True)
    if multiple:
        return [(slug, round(score, 4)) for slug, score in scored if score >= threshold][:MAX_VALUES_PER_AXIS]
    if not scored or scored[0][1] < threshold:
        return []
    if len(scored) > 1 and scored[0][1] - scored[1][1] < SEMANTIC_MARGIN:
        return []  # empate: mejor no decidir
    return [(scored[0][0], round(scored[0][1], 4))]


def _contenders(row: np.ndarray, *, multiple: bool, threshold: float) -> np.ndarray:
    """Las posiciones de `row` (similitudes de `similarity_rows`) que pueden cambiar lo que decide `_choose`, en orden.

    Con las demás a más de `SIMILARITY_ERROR` de cualquier límite, `_choose` da lo mismo con estas que con todas.
    """
    everything = np.arange(len(row))
    if not np.isfinite(row).all():
        return everything  # un vector dañado (NaN o infinito): se calcula todo como siempre
    slack = 2 * SIMILARITY_ERROR  # dos similitudes, cada una con su error
    if multiple:
        near = np.flatnonzero(row >= threshold - slack)
        if len(near) > MAX_VALUES_PER_AXIS:
            limit = np.partition(row[near], -MAX_VALUES_PER_AXIS)[-MAX_VALUES_PER_AXIS]
            near = near[row[near] >= limit - slack]
        return near
    if not len(row) or row.max() < threshold - slack:
        return everything[:0]
    if len(row) == 1:
        return everything
    second, best = np.partition(row, -2)[-2:]
    if best - second < SEMANTIC_MARGIN - slack:
        return everything[:0]  # empate claro
    if best - second > SEMANTIC_MARGIN + slack:
        return np.flatnonzero(row == best)
    return np.flatnonzero(row >= second - slack)


def _exact(vector: np.ndarray, others: np.ndarray, positions: Iterable[int]) -> list[float]:
    """`cosine` de `vector` con las filas `positions` de `others`; las filas idénticas se calculan una vez."""
    own = vector.tolist()
    known: dict[bytes, float] = {}
    scores = []
    for position in positions:
        other = others[position]
        key = other.tobytes()
        if key not in known:
            known[key] = cosine(own, other.tolist())
        scores.append(known[key])
    return scores


def _by_similarity(row: np.ndarray, vector: np.ndarray, others: np.ndarray) -> Iterator[int]:
    """Las posiciones de `others` de la más a la menos parecida a `vector`, como si se ordenaran con `cosine` (entre
    iguales, la de posición menor). `row` son sus similitudes de `similarity_rows`; solo se recalculan las que están tan
    cerca que su orden es dudoso."""
    if not np.isfinite(row).all():
        scores = _exact(vector, others, range(len(row)))
        yield from sorted(range(len(row)), key=scores.__getitem__, reverse=True)
        return
    order = np.argsort(-row, kind="stable")
    ends = [*(np.flatnonzero(-np.diff(row[order]) > 2 * SIMILARITY_ERROR) + 1).tolist(), len(order)] if len(order) else []
    start = 0
    for end in ends:  # se suelen pedir solo los primeros: el resto de grupos no se toca
        positions = sorted(order[start:end].tolist())
        start = end
        if len(positions) == 1:
            yield positions[0]
            continue
        exact = dict(zip(positions, _exact(vector, others, positions), strict=True))
        yield from sorted(positions, key=exact.__getitem__, reverse=True)


async def _in_thread[T](work: Callable[[Callable[[], None]], T], cancel_token: CancelToken | None) -> T:
    """`work(check)` en un hilo. `check` lanza `OperationCancelledError` si se canceló con `cancel_token` o si se canceló la
    tarea que espera: así el hilo no sigue calculando para nadie."""
    abandoned = CancelToken()

    def check() -> None:
        checkpoint(cancel_token)
        abandoned.raise_if_cancelled()

    try:
        return await asyncio.to_thread(work, check)
    except asyncio.CancelledError:
        abandoned.cancel()
        raise


async def classify_semantic(
    llm: LlmClient,
    classified: dict[str, list[DomainDocument]],
    manifest: TaxonomyManifest,
    *,
    project_root: str | Path,
    threshold: float = DEFAULT_SEMANTIC_THRESHOLD,
    locked: dict[int, set[str]] | None = None,
    slugify: Callable[[str], str] = str,
    cancel_token: CancelToken | None = None,
) -> AiPhaseStats:
    """Rellena con embeddings los ejes vacíos de `classified` (in-place, moviendo de dominio si hace falta).

    Un fallo del modelo de embeddings no para la construcción: se registra y la fase queda sin asignar nada
    (`AiPhaseStats.failed`).

    Raises:
        OperationCancelledError: Se canceló con `cancel_token` (4.2.0); `classified` queda como estaba.
    """
    stats = AiPhaseStats()
    pending = [
        (slug, document, keys)
        for slug, documents in classified.items()
        for document in documents
        if (keys := _missing(slug, document, manifest, (locked or {}).get(id(document), set())))
    ]
    if not pending:
        return stats
    index = EmbeddingIndex(project_root, model=llm.model_for("embed"), redacted=llm.settings.redact_credentials)
    axes = {axis.key: axis for axis in manifest.axes}
    wanted = sorted({key for _, _, keys in pending for key in keys})
    catalog = [(key, _slug(axes[key], entry, slugify), entry_text(axes[key], entry)) for key in wanted for entry in axes[key].entries]
    readable = [(item, excerpt) for item in pending if (excerpt := await _excerpt(item[1], cancel_token))]
    if not readable:
        return stats
    try:
        vectors = await index.matrix(llm, [text for _, _, text in catalog] + [excerpt for _, excerpt in readable], cancel_token=cancel_token)
    except AiError as exc:
        logger.warning("Falló la clasificación semántica: %s", exc)
        stats.failed = len(pending)
        return stats

    def choose(check: Callable[[], None]) -> list[dict[str, list[tuple[str, float]]]]:
        chosen: list[dict[str, list[tuple[str, float]]]] = [{} for _ in readable]
        for key in wanted:
            slugs = [slug for axis, slug, _ in catalog if axis == key]
            entries = vectors[[position for position, (axis, _, _) in enumerate(catalog) if axis == key]]
            asking = [position for position, ((_, _, keys), _) in enumerate(readable) if key in keys]
            own = vectors[[len(catalog) + position for position in asking]]
            multiple = axes[key].multiple
            for position, vector, row in zip(asking, own, similarity_rows(own, entries, check), strict=True):
                near = _contenders(row, multiple=multiple, threshold=threshold)
                scored = [(slugs[entry], score) for entry, score in zip(near, _exact(vector, entries, near), strict=True)]
                chosen[position][key] = _choose(scored, multiple=multiple, threshold=threshold)
        return chosen

    for ((old_slug, document, keys), _), chosen in zip(readable, await _in_thread(choose, cancel_token), strict=True):
        values = {key: chosen[key] for key in keys}
        if _apply(document, old_slug, values, classified, manifest, slugify):
            stats.assigned += 1
    stats.sent, stats.cached = index.embedded, index.reused
    for slug in [slug for slug, documents in classified.items() if not documents]:
        del classified[slug]
    return stats


@dataclass
class AiHints:
    """Lo que la sub-fase semántica le pasa a la IA para un documento (2.0.0, G4).

    Attributes:
        examples (list[str]): Documentos parecidos ya clasificados con fiabilidad, una línea cada uno.
        preselected (dict[str, list[str]]): Por eje con más de `PRESELECT_MIN_ENTRIES` valores, los
            `PRESELECT_TOP` más parecidos al documento: solo esos van al modelo.
    """

    examples: list[str] = field(default_factory=list)
    preselected: dict[str, list[str]] = field(default_factory=dict)


async def ai_hints(
    llm: LlmClient,
    classified: dict[str, list[DomainDocument]],
    manifest: TaxonomyManifest,
    pending: Sequence[tuple[DomainDocument, list[str]]],
    *,
    project_root: str | Path,
    examples: int = DEFAULT_AI_EXAMPLES,
    exclude: Iterable[str] = (),
    slugify: Callable[[str], str] = str,
    cancel_token: CancelToken | None = None,
) -> dict[int, AiHints]:
    """Ejemplos y preselección para los documentos que van a la IA (`pending`: documento y ejes que se le piden),
    por `id()` del documento.

    Los ejemplos salen de los documentos clasificados **con fiabilidad** (un valor de una persona, o confianza de al
    menos `EXAMPLE_MIN_CONFIDENCE` en un eje que organiza), los `examples` más parecidos. **Nunca** son el propio
    documento, sus duplicados (mismo `source_sha256`) ni los de `exclude` (al evaluar, los de la referencia: si no, el
    modelo vería la respuesta, B16). Un fallo del modelo de embeddings deja la IA sin ayudas, sin parar nada.

    Raises:
        OperationCancelledError: Se canceló con `cancel_token` (4.2.0).
    """
    if not pending:
        return {}
    index = EmbeddingIndex(project_root, model=llm.model_for("embed"), redacted=llm.settings.redact_credentials)
    excluded = set(exclude)
    documents = [document for docs in classified.values() for document in docs]
    trusted = [document for document in documents if _trusted(document, manifest) and document.source_path not in excluded]
    wanted = {id(document) for document, _ in pending} | {id(document) for document in trusted}
    readable = [(document, excerpt) for document in documents if id(document) in wanted and (excerpt := await _excerpt(document, cancel_token))]
    big = [axis for axis in manifest.axes if len(axis.entries) > PRESELECT_MIN_ENTRIES]
    catalog = [(axis, entry) for axis in big for entry in axis.entries]
    try:
        texts = [entry_text(axis, entry) for axis, entry in catalog] + [excerpt for _, excerpt in readable]
        vectors = await index.matrix(llm, texts, cancel_token=cancel_token)
    except AiError as exc:
        logger.warning("Sin ejemplos ni preselección para la IA: falló el modelo de embeddings: %s", exc)
        return {}
    row_of = {id(document): len(catalog) + position for position, (document, _) in enumerate(readable)}
    pool = [document for document in trusted if id(document) in row_of]
    asking = [(document, keys) for document, keys in pending if id(document) in row_of]

    def find(check: Callable[[], None]) -> dict[int, AiHints]:
        own = vectors[[row_of[id(document)] for document, _ in asking]]
        others = vectors[[row_of[id(document)] for document in pool]]
        hints = {id(document): AiHints() for document, _ in asking}
        for (document, keys), vector, row in zip(asking, own, similarity_rows(own, others, check), strict=True):
            neighbours = (pool[position] for position in _by_similarity(row, vector, others))
            lines = (line for other in neighbours if not _same_document(document, other) and (line := _example_line(other, keys)))
            hints[id(document)].examples = list(islice(lines, examples))
        for axis in big:
            slugs = [_slug(axis, entry, slugify) for entry in axis.entries]
            entries = vectors[[position for position, (candidate, _) in enumerate(catalog) if candidate is axis]]
            rows = [position for position, (_, keys) in enumerate(asking) if axis.key in keys]
            for position, row in zip(rows, similarity_rows(own[rows], entries, check), strict=True):
                nearest = islice(_by_similarity(row, own[position], entries), PRESELECT_TOP)
                hints[id(asking[position][0])].preselected[axis.key] = [slugs[entry] for entry in nearest]
        return hints

    return await _in_thread(find, cancel_token)


def _trusted(document: DomainDocument, manifest: TaxonomyManifest) -> bool:
    values = [value for values in document.classification.axes.values() for value in values]
    if any(value.classified_by == "human" for value in values):
        return True
    organizers = (manifest.folder_axis.key, manifest.subfolder_axis.key)
    return any(value.confidence >= EXAMPLE_MIN_CONFIDENCE for key in organizers for value in document.classification.axes.get(key, []))


def _same_document(document: DomainDocument, other: DomainDocument) -> bool:
    """El propio documento o un duplicado suyo (mismo original): nunca puede ser su ejemplo."""
    if other is document or other.source_path == document.source_path:
        return True
    return bool(document.source_sha256) and document.source_sha256 == other.source_sha256


def _example_line(document: DomainDocument, keys: list[str]) -> str:
    """`«Título» → eje: valor, valor; eje: valor` con los ejes pedidos que tiene el ejemplo; vacío si no tiene ninguno."""
    parts = [f"{key}: {', '.join(value.slug for value in values)}" for key in keys if (values := document.classification.axes.get(key))]
    return f"«{document.title}» → {'; '.join(parts)}" if parts else ""


def _missing(domain_slug: str, document: DomainDocument, manifest: TaxonomyManifest, decided: set[str]) -> list[str]:
    keys = []
    if domain_slug == UNCLASSIFIED_SLUG:
        keys.append(manifest.folder_axis.key)
    if document.material_type == UNCLASSIFIED_SLUG:
        keys.append(manifest.subfolder_axis.key)
    keys += [axis.key for axis in manifest.tag_axes if not document.classification.axes.get(axis.key)]
    return [key for key in keys if key not in decided]


def _slug(axis: TaxonomyAxis, entry: TaxonomyEntry, slugify: Callable[[str], str]) -> str:
    return slugify(entry.slug) if axis.organizes else entry.slug


async def _excerpt(document: DomainDocument, cancel_token: CancelToken | None) -> str | None:
    checkpoint(cancel_token)
    conversion = await read_conversion_document(document.json_path) if document.json_path else None
    if conversion is None:
        return None
    return build_document_excerpt(conversion, folder=str(Path(document.source_path).parent), max_chars=MAX_CONTENT_CHARS)


def _apply(
    document: DomainDocument,
    old_slug: str,
    values: dict[str, list[tuple[str, float]]],
    classified: dict[str, list[DomainDocument]],
    manifest: TaxonomyManifest,
    slugify: Callable[[str], str],
) -> bool:
    changed = False
    for key, chosen in values.items():
        if not chosen:
            continue
        axis = manifest.axis(key)
        assert axis is not None
        names = {_slug(axis, entry, slugify): entry.name for entry in axis.entries}
        axis_values = [AxisValue(slug=slug, name=names.get(slug, slug), confidence=score, classified_by="semantic") for slug, score in chosen]
        document.classification.axes[key] = axis_values
        if key == manifest.folder_axis.key:
            classified[old_slug] = [candidate for candidate in classified[old_slug] if candidate is not document]
            classified.setdefault(axis_values[0].slug, []).append(document)
            document.confidence = axis_values[0].confidence
        elif key == manifest.subfolder_axis.key:
            document.material_type = axis_values[0].slug
            document.material_type_name = axis_values[0].name if axis_values[0].name != axis_values[0].slug else None
            document.material_type_confidence = axis_values[0].confidence
        changed = True
    if changed and document.classified_by == "rules":
        document.classified_by = "semantic"
    return changed


__all__ = [
    "DEFAULT_AI_EXAMPLES",
    "DEFAULT_SEMANTIC_THRESHOLD",
    "EXAMPLE_MIN_CONFIDENCE",
    "PRESELECT_MIN_ENTRIES",
    "PRESELECT_TOP",
    "SEMANTIC_MARGIN",
    "AiHints",
    "ai_hints",
    "best_values",
    "classify_semantic",
    "entry_text",
]
