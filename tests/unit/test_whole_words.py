"""Clasificación por palabra completa en los ejes que organizan: `keyword_match="word"` (4.1.0)."""

import time

from collections import Counter
from datetime import UTC, datetime

import pytest

from doc_organize import ContextBuilder
from doc_organize.context.domain_classifier import DomainClassifier, MaterialTypeClassifier, catalog_scores, score_catalog
from doc_organize.context.taxonomy_check import RulesCorpus, check_taxonomy_rules
from doc_organize.core.models import Project, TaxonomyEntry
from tests.unit.taxonomy_helpers import two_axis_manifest
from tests.unit.test_taxonomy_check import DOCUMENTS, base_manifest, make_documents

MINUTES = "Acta de la junta de la comunidad de vecinos de la localidad"


def test_a_piece_of_a_word_does_not_count() -> None:
    assert score_catalog(["calidad"], MINUTES, "") == ("calidad", 1.0)  # por defecto, como siempre
    assert score_catalog(["calidad"], MINUTES, "", whole_words=True) == (None, 0.0)
    assert score_catalog(["calidad"], "Manual de CALIDAD.", "", whole_words=True) == ("calidad", 1.0)


def test_empty_words_of_the_entry_name_do_not_count() -> None:
    catalog = ["seguridad-de-la-informacion"]

    assert catalog_scores(catalog, MINUTES, "") == [(catalog[0], 0.5)]
    assert catalog_scores(catalog, MINUTES, "", whole_words=True) == [(catalog[0], 0.0)]
    assert catalog_scores(catalog, "seguridad y privacidad", "", whole_words=True) == [(catalog[0], 0.5)]  # 1 de 2, no de 4


def test_a_name_made_only_of_empty_words_keeps_them() -> None:
    assert catalog_scores(["de-la"], "acta de junta", "", whole_words=True) == [("de-la", 0.5)]


@pytest.mark.parametrize(
    ("keyword", "text", "found"),
    [
        ("iso 9001", "conforme a ISO-9001:2015", True),
        ("iso 9001", "iso 90012", False),
        ("gestión", "GESTION integral", True),
        ("gestión", "gestio\u0301n integral", True),  # tilde como carácter aparte, frecuente en PDF
        ("año", "daño", False),
        ("nº 5", "acta nº 5", True),
        ("auditoria", "auditorías", False),  # el precio de la opción: los plurales no encajan
    ],
)
def test_keywords_are_words_or_phrases_without_accents(keyword: str, text: str, found: bool) -> None:
    score = dict(catalog_scores(["zzz"], text, "", {"zzz": [keyword]}, whole_words=True))["zzz"]

    assert score == (0.5 if found else 0.0)


def test_a_keyword_without_letters_or_digits_is_ignored() -> None:
    assert catalog_scores(["calidad"], "calidad", "", {"calidad": ["—", "&"]}, whole_words=True) == [("calidad", 1.0)]


def test_folder_bonus_is_kept() -> None:
    assert catalog_scores(["calidad"], "nada", "calidad", whole_words=True) == [("calidad", 0.25)]


def test_the_classifiers_take_the_option() -> None:
    assert MaterialTypeClassifier(["acta"]).classify_text(title=None, chunks_text="compactas")[0] == "acta"
    assert MaterialTypeClassifier(["acta"], whole_words=True).classify_text(title=None, chunks_text="compactas")[0] is None
    assert DomainClassifier(["calidad"], whole_words=True).whole_words is True


def test_whole_words_is_fast_with_large_documents() -> None:
    text = "Gestión de la documentación técnica número 27001 " * 200_000  # ~10 MB

    start = time.perf_counter()
    catalog_scores(["calidad", "gestion"], text, "", whole_words=True)

    assert time.perf_counter() - start < 15


def _project(tmp_path) -> Project:
    return Project(name="Demo", root_path=str(tmp_path), created_at=datetime.now(UTC).isoformat())


@pytest.mark.parametrize("with_manifest", [True, False])
@pytest.mark.asyncio
async def test_build_applies_it_with_and_without_manifest_and_the_default_does_not_change(tmp_path, with_manifest) -> None:
    documents = make_documents(tmp_path, {"Varios/acta.pdf": ("Acta", MINUTES), "Varios/manual.pdf": ("Manual", "Manual de calidad")})
    entries = [TaxonomyEntry(slug="calidad", name="Calidad")]
    options = {"taxonomy_manifest": two_axis_manifest(entries, [TaxonomyEntry(slug="manual", name="Manual")])} if with_manifest else {}
    if not with_manifest:
        options = {"candidate_domains": ["calidad"]}

    async def in_quality(**extra) -> list[str]:
        context = await ContextBuilder().build(_project(tmp_path), documents, persist=False, **options, **extra)
        return [document.title for domain in context.domains if domain.slug == "calidad" for document in domain.documents]

    assert await in_quality() == await in_quality(keyword_match="substring") == ["Acta", "Manual"]
    assert await in_quality(keyword_match="word") == ["Manual"]


@pytest.mark.asyncio
async def test_build_and_check_reject_an_unknown_value(tmp_path) -> None:
    with pytest.raises(ValueError, match="keyword_match"):
        await ContextBuilder().build(_project(tmp_path), [], keyword_match="words")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="keyword_match"):
        check_taxonomy_rules(base_manifest(), RulesCorpus(), keyword_match="words")  # type: ignore[arg-type]


@pytest.mark.parametrize("keyword_match", ["substring", "word"])
@pytest.mark.asyncio
async def test_check_taxonomy_rules_says_what_the_build_does(tmp_path, keyword_match) -> None:
    documents = make_documents(tmp_path, {**DOCUMENTS, "Otros/vecinos.pdf": ("Compactas", MINUTES)})
    manifest = base_manifest()

    context = await ContextBuilder().build(_project(tmp_path), documents, taxonomy_manifest=manifest, keyword_match=keyword_match, persist=False)
    report = check_taxonomy_rules(manifest, await RulesCorpus.load(documents), keyword_match=keyword_match)

    for axis in manifest.axes:
        counts = Counter(slug for domain in context.domains for document in domain.documents for slug in document.classification.slugs(axis.key))
        result = report.axis(axis.key)
        assert result is not None
        assert {slug: count for slug, count in result.entry_counts.items() if count} == dict(counts)


@pytest.mark.asyncio
async def test_check_explains_terms_with_the_same_criterion(tmp_path) -> None:
    documents = make_documents(tmp_path, {"Otros/vecinos.pdf": ("Vecinos", "localidad e información")})
    manifest = two_axis_manifest(
        [TaxonomyEntry(slug="calidad-de-la-informacion", name="Calidad", keywords=["informe", "calidad"])],
        [TaxonomyEntry(slug="manual", name="Manual")],
    )
    corpus = await RulesCorpus.load(documents)

    whole = check_taxonomy_rules(manifest, corpus, keyword_match="word").axis("domains")
    pieces = check_taxonomy_rules(manifest, corpus).axis("domains")

    assert whole is not None and pieces is not None
    near = whole.near_misses["vecinos.pdf"]
    assert (near.matched, near.missing) == (["informacion"], ["calidad", "informe", "calidad"])
    assert whole.unused_keywords == {"calidad-de-la-informacion": ["informe", "calidad"]}
    assert pieces.unused_keywords == {"calidad-de-la-informacion": ["informe"]}
