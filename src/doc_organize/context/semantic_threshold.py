"""
Umbral sugerido para la sub-fase semántica a partir de una referencia (4.2.0).

Cada modelo de embeddings reparte las similitudes de forma distinta, así que el umbral por defecto (0,75) no vale igual para
todos. `suggest_semantic_threshold` busca el que mejor separa los aciertos de los errores en una clasificación de prueba.
"""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from itertools import pairwise

from pydantic import BaseModel

from doc_organize.context.evaluation import GoldStandard, document_keys
from doc_organize.context.semantic import DEFAULT_SEMANTIC_THRESHOLD
from doc_organize.core.models import Context

#: Similitudes propuestas y etiquetadas que hacen falta para sugerir un umbral semántico (4.2.0). Es una cautela, no un tamaño
#: de muestra calculado: con unas pocas, el mejor umbral depende de uno o dos documentos.
DEFAULT_MIN_THRESHOLD_EXAMPLES = 30


class SemanticThresholdSuggestion(BaseModel):
    """Resultado de `suggest_semantic_threshold` (4.2.0).

    El F1 es sobre los mismos documentos con los que se elige el umbral, así que es optimista: compruébalo con otros.

    Attributes:
        threshold (float | None): Umbral sugerido para `semantic_threshold`; `None` si no hay ejemplos suficientes o ninguna
            propuesta acierta.
        examples (int): Ejemplos que lo respaldan: ejes etiquetados de un documento con alguna propuesta semántica.
        min_examples (int): Los que se pedían.
        f1 (float | None): F1 con el umbral sugerido (`None` sin sugerencia).
        default_f1 (float | None): F1 con el umbral por defecto (0,75), para comparar (`None` sin sugerencia).
    """

    threshold: float | None = None
    examples: int = 0
    min_examples: int = DEFAULT_MIN_THRESHOLD_EXAMPLES
    f1: float | None = None
    default_f1: float | None = None


def suggest_semantic_threshold(
    context: Context, gold: GoldStandard, *, roots: Sequence[str] | None = None, min_examples: int = DEFAULT_MIN_THRESHOLD_EXAMPLES
) -> SemanticThresholdSuggestion:
    """El umbral semántico con mejor F1 sobre `gold`, para el modelo de embeddings con el que se clasificó `context` (4.2.0).

    Cada modelo reparte las similitudes de otra forma, y el umbral por defecto (0,75) puede quedar alto o bajo. Las similitudes
    salen de `context`: constrúyelo sin guardarlo con `dry_run_classify(semantic=True, semantic_threshold=0.0,
    decisions=False)` y sin IA (`ai_scope="off"`, por defecto). Así cada propuesta semántica queda en él con su similitud, después
    del margen y del tope, que no dependen del umbral. Con otro `semantic_threshold`, las propuestas por debajo de él faltan y no
    se pueden valorar.

    Solo cuenta los ejes que rellenó la semántica o que quedaron vacíos: los que resolvieron las reglas no dependen del umbral.
    El F1 es sobre los valores de todos los ejes juntos, porque `build` admite un solo umbral. Si varios umbrales empatan, da el
    más cercano a 0,75. No cambia nada: el umbral se aplica pasándolo a `build`.

    Args:
        context: La clasificación de prueba con todas las propuestas semánticas.
        gold: La referencia (`load_gold_xlsx`, `gold_from_decisions` o hecha a mano).
        roots: Raíces de escaneo para las claves, como en `evaluate_classification`.
        min_examples: Ejemplos mínimos para sugerir algo (≥ 1).

    Returns:
        `SemanticThresholdSuggestion`; `threshold` es `None`, con el recuento en `examples`, si hay pocos ejemplos.

    Raises:
        ValueError: `min_examples` menor que 1.

    Example:
        >>> from doc_organize import GoldLabel
        >>> context = Context(project_name="p", created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")
        >>> suggestion = suggest_semantic_threshold(context, GoldStandard(labels=[GoldLabel(document="a.pdf", axes={"domains": ["x"]})]))
        >>> suggestion.threshold, suggestion.examples
        (None, 0)
    """
    if min_examples < 1:
        raise ValueError(f"min_examples debe ser al menos 1, no {min_examples}")
    documents = [document for domain in context.domains for document in domain.documents]
    # Las claves, con todos los originales, como en `evaluate_classification`: sin `roots` dependen de su carpeta común.
    keys = document_keys([document.source_path for document in documents] + [detail.source_path for detail in context.unclassified_details], roots)
    labels = gold.by_document()
    proposals: list[tuple[float, bool]] = []  # similitud de cada valor propuesto y si es correcto
    examples = support = 0
    for document in documents:
        label = labels.get(keys[document.source_path])
        for axis, correct in label.axes.items() if label is not None else ():
            values = document.classification.axes.get(axis, [])
            if any(value.classified_by != "semantic" for value in values):
                continue
            support += len(set(correct))
            examples += bool(values)
            proposals += [(value.confidence, value.slug in correct) for value in values]

    if examples < min_examples or not any(hit for _, hit in proposals):
        return SemanticThresholdSuggestion(examples=examples, min_examples=min_examples)

    def f1(threshold: float) -> Fraction:
        assigned = [hit for similarity, hit in proposals if similarity >= threshold]
        return Fraction(2 * sum(assigned), len(assigned) + support)

    best = max([DEFAULT_SEMANTIC_THRESHOLD, *_cuts(proposals)], key=lambda threshold: (f1(threshold), -abs(threshold - DEFAULT_SEMANTIC_THRESHOLD)))
    return SemanticThresholdSuggestion(
        threshold=best,
        examples=examples,
        min_examples=min_examples,
        f1=round(float(f1(best)), 4),
        default_f1=round(float(f1(DEFAULT_SEMANTIC_THRESHOLD)), 4),
    )


def _cuts(proposals: list[tuple[float, bool]]) -> list[float]:
    """Un umbral entre cada dos similitudes distintas y otro justo bajo la menor. Las similitudes vienen con cuatro decimales y
    el corte lleva cinco: separa igual las de verdad, sin redondear."""
    ordered = sorted({similarity for similarity, _ in proposals})
    return [max(0.0, round(ordered[0] - 0.00005, 5)), *(round((low + high) / 2, 5) for low, high in pairwise(ordered))]


__all__ = ["DEFAULT_MIN_THRESHOLD_EXAMPLES", "SemanticThresholdSuggestion", "suggest_semantic_threshold"]
