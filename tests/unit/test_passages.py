"""Pasajes citables de un documento convertido (2.17.0, L-27, G62): reglas del §8.1 del chat de doc_organize_web."""

import pytest

from doc_organize.context.conversion_document import ConversionChunk, ConversionDocument, ImageDescription, parse_conversion_document
from doc_organize.context.passages import (
    DEFAULT_MAX_CHARS,
    DEFAULT_REPEATED_MIN_CHARS,
    DEFAULT_REPEATED_MIN_COUNT,
    START_SECTION,
    iter_passages,
)


def _doc(*chunks: ConversionChunk) -> ConversionDocument:
    return ConversionDocument(title="doc", chunks=chunks)


def test_defaults_are_the_web_thresholds() -> None:
    """doc_organize_web, `domain/passages/build.py`: `WINDOW_CHARS = 768 * 4`, `REPEATED_MIN_CHARS = 30`, `REPEATED_MIN_COUNT = 5`."""
    assert (DEFAULT_MAX_CHARS, DEFAULT_REPEATED_MIN_CHARS, DEFAULT_REPEATED_MIN_COUNT, START_SECTION) == (3072, 30, 5, "Inicio del documento")


def test_consecutive_text_of_a_section_is_merged_with_its_locator() -> None:
    passages = list(
        iter_passages(
            _doc(
                ConversionChunk("Portada", id="#/texts/0"),
                ConversionChunk("Uno.", ("1. Objeto",), id="#/texts/2", page_numbers=(1,)),
                ConversionChunk("Dos.", ("1. Objeto",), id="#/texts/3", page_numbers=(2,)),
                ConversionChunk("Tres.", ("1. Objeto", "1.1 Alcance"), id="#/texts/5", page_numbers=(2,)),
            )
        )
    )

    assert [(p.kind, p.section, p.text) for p in passages] == [
        ("text", START_SECTION, "Portada"),
        ("text", "1. Objeto", "Uno.\n\nDos."),
        ("text", "1. Objeto › 1.1 Alcance", "Tres."),
    ]
    merged = passages[1].locator
    assert (merged.ordinal, merged.page_numbers, merged.chunk_ids) == (2, (1, 2), ("#/texts/2", "#/texts/3"))


def test_long_text_is_split_by_paragraphs_under_the_cap() -> None:
    text = "\n".join(f"Párrafo {i} " + "palabra " * 20 for i in range(30))

    passages = list(iter_passages(_doc(ConversionChunk(text, ("A",))), max_chars=500))

    assert len(passages) > 1 and all(len(p.text) <= 500 for p in passages)
    assert all(p.kind == "text" for p in passages)


def test_tables_are_own_passages_split_repeating_the_header() -> None:
    table = "| Mes | Importe |\n| - | - |\n" + "\n".join(f"| Mes {i} | {i * 100} |" for i in range(200))
    chunks = (
        ConversionChunk("Antes.", ("Datos",), id="#/texts/1"),
        ConversionChunk(table, ("Datos",), id="#/tables/0", labels=("table",), page_numbers=(3,), table_ordinal=2, sheet="Ingresos"),
        ConversionChunk("Después.", ("Datos",), id="#/texts/2"),
    )

    passages = list(iter_passages(_doc(*chunks), max_chars=400))

    tables = [p for p in passages if p.kind == "table"]
    assert len(tables) > 1
    assert all(p.text.startswith("| Mes | Importe |\n| - | - |\n") and len(p.text) <= 400 for p in tables)
    assert {(p.locator.table_ordinal, p.locator.sheet, p.locator.page_numbers, p.locator.chunk_ids) for p in tables} == {
        (2, "Ingresos", (3,), ("#/tables/0",))
    }
    assert (passages[0].kind, passages[0].text) == ("text", "Antes.") and passages[-1].text == "Después."  # la tabla no se une al texto


def test_generated_descriptions_are_separate_passages_with_their_model() -> None:
    chunks = (
        ConversionChunk("", ("Figuras",), id="#/pictures/0", labels=("picture",), image_descriptions=(ImageDescription("A bar chart.", "SmolVLM"),)),
        ConversionChunk("Texto del documento.", ("Figuras",), id="#/texts/4"),
    )

    passages = list(iter_passages(_doc(*chunks)))

    assert [(p.kind, p.text, p.model) for p in passages] == [("generated", "A bar chart.", "SmolVLM"), ("text", "Texto del documento.", None)]


def test_format_1_descriptions_are_removed_from_text() -> None:
    """En los `.json` anteriores a 2.17.0 la descripción también estaba en `text`: no puede respaldar texto del documento."""
    document = parse_conversion_document(
        {"chunks": [{"text": "Figura 1 A bar chart.", "headings": ["Figuras"], "image_descriptions": ["A bar chart."]}]}
    )
    assert document is not None

    passages = list(iter_passages(document))

    assert [(p.kind, p.text) for p in passages] == [("generated", "A bar chart."), ("text", "Figura 1")]
    assert passages[0].model is None and passages[0].locator.chunk_ids == ()


def test_repeated_text_is_indexed_once() -> None:
    notice = "Documento con licencia de uso restringido para el cliente."
    chunks = [chunk for i in range(5) for chunk in (ConversionChunk(f"Pág {i}.", (f"S{i}",)), ConversionChunk(notice, (f"S{i}",)))]

    passages = list(iter_passages(_doc(*chunks)))

    repeated = [p for p in passages if p.kind == "repeated"]
    assert len(repeated) == 1 and repeated[0].text == notice and repeated[0].section == "S0"
    assert not any(notice in p.text for p in passages if p.kind != "repeated")
    assert all(p.kind == "text" for p in iter_passages(_doc(*chunks), repeated_min_count=6))


def test_short_texts_are_never_repeated() -> None:
    passages = list(iter_passages(_doc(*[ConversionChunk("Aviso breve", (f"S{i}",)) for i in range(6)])))

    assert all(p.kind == "text" for p in passages)


def test_index_by_docling_label_or_dot_leaders_without_labels() -> None:
    toc = "Objeto ........ 3\nAlcance ........ 4\nDefiniciones ........ 7"
    passages = list(
        iter_passages(
            _doc(
                ConversionChunk("Capítulo | Página", ("Índice",), labels=("document_index",)),
                ConversionChunk(toc, ("Índice",)),
                ConversionChunk(toc, ("Índice",), labels=("text",)),  # con etiquetas se confía en Docling
            )
        )
    )

    assert [p.kind for p in passages] == ["index", "index", "text"]


def test_passages_are_deterministic_and_ordinals_consecutive() -> None:
    document = _doc(*[ConversionChunk(f"Texto {i}. " * 50, (f"S{i % 3}",), id=f"#/texts/{i}") for i in range(20)])

    first = list(iter_passages(document, max_chars=300))

    assert first == list(iter_passages(document, max_chars=300))
    assert [p.locator.ordinal for p in first] == list(range(1, len(first) + 1))


@pytest.mark.parametrize("kwargs", [{"max_chars": 0}, {"repeated_min_chars": 0}, {"repeated_min_count": -1}])
def test_invalid_thresholds_raise(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        list(iter_passages(_doc(ConversionChunk("a")), **kwargs))
