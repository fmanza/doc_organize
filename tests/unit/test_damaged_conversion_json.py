"""Un `.json` de conversión dañado deja su documento sin clasificar y no para la construcción (4.1.0)."""

import json

from datetime import UTC, datetime

import pytest

from doc_organize.context.context_builder import ContextBuilder
from doc_organize.context.conversion_document import parse_conversion_document, read_conversion_document
from doc_organize.context.domain_classifier import read_conversion_json
from doc_organize.context.taxonomy_check import RulesCorpus
from doc_organize.core.models import ConversionResult, Project, TaxonomyEntry
from tests.unit.taxonomy_helpers import two_axis_manifest

DAMAGED = {
    "json": b"{roto",
    "bytes": b'{"title": "x", "chunks": [{"text": "\xff\xfe"}]}',
    "lista": b'[{"text": "calidad"}]',
    "chunks_nulo": b'{"title": "x", "chunks": null}',
    "chunks_numero": b'{"title": "x", "chunks": 3}',
    "chunks_objeto": b'{"title": "x", "chunks": {"text": "calidad"}}',
    "anidado": b"[" * 200_000,
    "vacio": b"",
}


@pytest.mark.parametrize("content", DAMAGED.values(), ids=DAMAGED)
@pytest.mark.asyncio
async def test_both_readers_return_none(tmp_path, content) -> None:
    path = tmp_path / "x.json"
    path.write_bytes(content)

    assert await read_conversion_json(str(path)) is None
    assert await read_conversion_document(str(path)) is None


@pytest.mark.asyncio
async def test_wrong_types_inside_a_valid_document_do_not_raise(tmp_path) -> None:
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"title": 7, "chunks": [{"text": None}, {"text": 5}, None, "suelto", {"text": "fin"}]}), encoding="utf-8")

    read = await read_conversion_json(str(path))
    document = await read_conversion_document(str(path))

    assert read is not None and document is not None
    assert read[1] is None and document.title is None
    assert read[0].split() == document.text.split() == ["5", "suelto", "fin"]


def test_a_document_without_chunks_is_valid_and_empty() -> None:
    document = parse_conversion_document({"title": "Plan"})

    assert document is not None and document.chunks == ()


@pytest.mark.parametrize("with_manifest", [True, False])
@pytest.mark.asyncio
async def test_the_build_goes_on_and_reports_the_damaged_documents(tmp_path, with_manifest) -> None:
    folder = tmp_path / "entrada" / "calidad"
    folder.mkdir(parents=True)
    contents = {**DAMAGED, "bueno": json.dumps({"title": "Manual", "chunks": [{"text": "calidad"}]}).encode()}
    documents = []
    for name, content in contents.items():
        (tmp_path / f"{name}.json").write_bytes(content)
        (tmp_path / f"{name}.md").write_text("x", encoding="utf-8")
        documents.append(
            ConversionResult(
                source_path=str(folder / f"{name}.pdf"),
                markdown_path=str(tmp_path / f"{name}.md"),
                json_path=str(tmp_path / f"{name}.json"),
                success=True,
            )
        )
    manifest = two_axis_manifest([TaxonomyEntry(slug="calidad", name="Calidad")], [TaxonomyEntry(slug="manual", name="Manual")])
    project = Project(name="Demo", root_path=str(tmp_path), created_at=datetime.now(UTC).isoformat())

    context = await ContextBuilder().build(project, documents, taxonomy_manifest=manifest if with_manifest else None)
    corpus = await RulesCorpus.load(documents)

    assert [document.source_path for domain in context.domains for document in domain.documents] == [documents[-1].source_path]
    assert {detail.source_path: detail.reason for detail in context.unclassified_details} == {
        document.source_path: "incomplete_artifacts" for document in documents[:-1]
    }
    assert (len(corpus.documents), len(corpus.unreadable)) == (1, len(DAMAGED))
