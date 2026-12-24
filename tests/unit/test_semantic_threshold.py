"""Umbral semántico sugerido a partir de una referencia (4.2.0)."""

import json

from datetime import UTC, datetime

import pytest

from doc_organize import (
    ContextBuilder,
    GoldLabel,
    GoldStandard,
    SemanticThresholdSuggestion,
    dry_run_classify,
    evaluate_classification,
    suggest_semantic_threshold,
)
from doc_organize.core.models import AxisValue, Context, ConversionResult, Domain, DomainDocument, Project, TaxonomyEntry
from tests.unit.fake_llm import fake_client
from tests.unit.taxonomy_helpers import two_axis_manifest

ROOTS = ["/r"]


def _context(rows: list[tuple[str, float | None]], *, by: str = "semantic") -> Context:
    """Un documento por fila: el valor propuesto y su similitud (`None`: la semántica no propuso nada)."""
    documents = []
    for number, (slug, similarity) in enumerate(rows):
        document = DomainDocument(source_path=f"/r/{number}.pdf", markdown_path="m", json_path="j", title="t", document_type="pdf", confidence=0.0)
        if similarity is not None:
            document.classification.axes["domains"] = [AxisValue(slug=slug, name=slug, confidence=similarity, classified_by=by)]
        documents.append(document)
    now = datetime.now(UTC).isoformat()
    return Context(project_name="p", created_at=now, updated_at=now, domains=[Domain(slug="x", name="X", documents=documents)])


def _gold(labels: list[str | None]) -> GoldStandard:
    return GoldStandard(
        labels=[GoldLabel(document=f"{number}.pdf", axes={"domains": [label] if label else []}) for number, label in enumerate(labels)]
    )


def _suggest(rows, labels, **options) -> SemanticThresholdSuggestion:
    return suggest_semantic_threshold(_context(rows), _gold(labels), roots=ROOTS, **options)


def test_finds_the_threshold_that_separates_hits_from_misses() -> None:
    """Un modelo con similitudes bajas: con 0,75 no se asignaría casi nada."""
    rows = [("a", 0.60)] * 20 + [("a", 0.50)] * 20
    suggestion = _suggest(rows, ["a"] * 20 + ["b"] * 20)

    assert suggestion == SemanticThresholdSuggestion(threshold=0.55, examples=40, min_examples=30, f1=round(40 / 60, 4), default_f1=0.0)


def test_with_few_examples_there_is_no_threshold_but_the_count_is_given() -> None:
    rows, labels = [("a", 0.6)] * 29 + [("a", None)] * 10, ["a"] * 39

    assert _suggest(rows, labels) == SemanticThresholdSuggestion(threshold=None, examples=29, min_examples=30)
    assert _suggest(rows, labels, min_examples=29).threshold is not None
    with pytest.raises(ValueError, match="min_examples"):
        _suggest(rows, labels, min_examples=0)


def test_without_any_hit_there_is_no_threshold() -> None:
    assert _suggest([("a", 0.9)] * 40, ["b"] * 40) == SemanticThresholdSuggestion(threshold=None, examples=40)


def test_a_tie_keeps_the_default() -> None:
    suggestion = _suggest([("a", 0.9)] * 30 + [("a", 0.3)] * 5, ["a"] * 30 + [None] * 5)

    assert (suggestion.threshold, suggestion.f1, suggestion.default_f1) == (0.75, 1.0, 1.0)


def test_only_counts_labelled_axes_that_the_rules_left_empty() -> None:
    assert suggest_semantic_threshold(_context([("a", 0.6)] * 40, by="rules"), _gold(["a"] * 40), roots=ROOTS).examples == 0
    assert _suggest([("a", 0.6)] * 40, ["a"] * 35).examples == 35


def test_adjacent_similarities_are_cut_between_them() -> None:
    suggestion = _suggest([("a", 0.6001)] * 30 + [("a", 0.6)] * 30, ["a"] * 30 + [None] * 30)

    assert suggestion.threshold == 0.60005
    # 0,60007 se guarda como 0,6001 y pasa el corte; 0,60004, como 0,6, y no.
    assert (round(0.60007, 4), round(0.60004, 4)) == (0.6001, 0.6) and 0.60004 < suggestion.threshold < 0.60007


@pytest.mark.asyncio
async def test_the_suggestion_applied_to_build_gives_the_f1_it_says(tmp_path) -> None:
    """De punta a punta con vectores sintéticos: la prueba con umbral 0 trae las propuestas, y construir con lo sugerido da el
    mismo F1 que se anunció."""
    documents = []
    for number in range(36):
        json_path = tmp_path / f"{number}.json"
        json_path.write_text(json.dumps({"title": f"d{number}", "chunks": [{"text": f"documento numero {number}"}]}), encoding="utf-8")
        documents.append(
            ConversionResult(source_path=str(tmp_path / "in" / f"{number}.pdf"), markdown_path="m", json_path=str(json_path), success=True)
        )

    def embed(request) -> list[list[float]]:
        vectors = []
        for text in request.body["input"]:
            if "documento numero" not in text:
                vectors.append([1.0, 0.0, 0.0] if "Uno" in text else [0.0, 1.0, 0.0])
                continue
            number = int(text.rsplit(" ", 1)[1])
            vectors.append([1.0, 0.0, 1.0 + number / 20])  # siempre más cerca de «Uno», cada vez menos
        return vectors

    manifest = two_axis_manifest(
        [TaxonomyEntry(slug="uno", name="Uno"), TaxonomyEntry(slug="dos", name="Dos")], [TaxonomyEntry(slug="t", name="Tres")]
    )
    gold = GoldStandard(labels=[GoldLabel(document=f"{number}.pdf", axes={"domains": ["uno" if number < 20 else "dos"]}) for number in range(36)])
    project = Project(name="p", root_path=str(tmp_path), created_at=datetime.now(UTC).isoformat())
    roots = [str(tmp_path / "in")]
    options = {"taxonomy_manifest": manifest, "semantic": True, "decisions": False}

    trial = await dry_run_classify(project, documents, gold=gold, roots=roots, llm=fake_client(embed=embed), semantic_threshold=0.0, **options)
    suggestion = suggest_semantic_threshold(trial.context, gold, roots=roots)
    built = await ContextBuilder().build(
        project, documents, llm=fake_client(embed=embed), semantic_threshold=suggestion.threshold, scan_roots=roots, persist=False, **options
    )

    assert suggestion.examples == 36 and suggestion.threshold is not None and suggestion.threshold < 0.75
    [uno] = [value for value in evaluate_classification(built, gold, roots=roots).axes["domains"].per_value if value.value == "uno"]
    assert (uno.correct, uno.assigned) == (20, 20)
    assert suggestion.f1 == round(2 * 20 / (20 + 36), 4)
