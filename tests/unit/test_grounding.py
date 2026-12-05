"""Respuestas fundamentadas (2.16.0, L-21, G64): normalización, `validate_citations` y contrato `GroundedAnswer`."""

import doctest
import json
import re
import unicodedata

import httpx
import pytest

from doc_organize.ai import grounding
from doc_organize.ai.grounding import (
    MAX_QUOTE_CHARS,
    Citation,
    Claim,
    GroundedAnswer,
    SourcePassage,
    fold_text,
    grounded_answer_schema,
    normalize_citation_text,
    validate_citations,
)
from doc_organize.ai.llm_client import LlmClient
from doc_organize.core.models import AiSettings

# --- Normalización ----------------------------------------------------------------------------------------------------


def _web_normalize(text: str) -> str:
    """Copia de `nfc`, `fold` y `squash` de doc_organize_web (`backend/app/domain/passages/text.py`): la referencia."""

    def fold_char(char: str) -> str:
        base = unicodedata.normalize("NFD", char)[0]
        return base.lower() if len(base.lower()) == 1 else char

    folded = "".join(fold_char(char) for char in unicodedata.normalize("NFC", text))
    return re.sub(r"\s+", " ", folded).strip()


SAMPLES = [
    "Revisión ANUAL",
    "Revisión anual",  # NFD
    "Ñandú, pingüino y CORAZÓN",
    "Straße und STRASSE",
    "ẞ mayúscula",
    "İstanbul",
    "línea\nsiguiente\r\n\ttabulada",
    "espacio no separable",
    "q̃ sin precompuesta",
    "",
    "   ",
]


@pytest.mark.parametrize("text", SAMPLES)
def test_normalization_matches_doc_organize_web(text: str) -> None:
    assert normalize_citation_text(text) == _web_normalize(text)


def test_fold_keeps_the_nfc_length_and_does_not_casefold() -> None:
    nfd = "Revisión ÑANDÚ"

    assert fold_text(nfd) == "revision nandu"
    assert len(fold_text(nfd)) == len(unicodedata.normalize("NFC", nfd))
    assert fold_text("Straße") == "straße"  # casefold daría «strasse» y cambiaría la longitud


def test_nfd_and_nfc_quotes_are_the_same() -> None:
    assert normalize_citation_text("Gestión de cambios") == normalize_citation_text("GESTIÓN de   cambios")


def test_line_breaks_and_non_breaking_spaces_collapse() -> None:
    assert normalize_citation_text(" Plan\n de  calidad\t2026 \n") == "plan de calidad 2026"


# --- validate_citations -----------------------------------------------------------------------------------------------

PASSAGES = [
    SourcePassage(source_id="S1", text="La política de calidad se revisa cada DOCE meses\npor la dirección.", kind="text"),
    SourcePassage(source_id="S2", text="| Indicador | Valor |\n| Satisfacción del cliente | 8,2 |", kind="table"),
    SourcePassage(source_id="S3", text="Diagrama del proceso de compras con tres fases.", kind="generated"),
    SourcePassage(source_id="S4", text="1. Objeto ........ 3\n2. Alcance ........ 4", kind="index"),
    SourcePassage(source_id="S5", text="Documento controlado. Copia no controlada si se imprime.", kind="repeated"),
    SourcePassage(source_id="S6", text="12 procedimientos en el ámbito «Calidad».", kind="aggregate"),
]


def _documented(*citations: Citation) -> Claim:
    return Claim(text="Afirmación", kind="documented", citations=list(citations))


def _check(claim: Claim, status: str = "complete"):
    return validate_citations(GroundedAnswer(status=status, claims=[claim]), PASSAGES)  # type: ignore[arg-type]


def _reasons(report) -> list[str]:
    return [invalid.reason for invalid in report.claims[0].invalid_citations]


def test_quote_found_after_normalizing_is_valid() -> None:
    report = _check(_documented(Citation(source_id="S1", quote="Politica de calidad se revisa cada doce meses por la direccion")))

    assert (report.claims[0].outcome, report.status, report.answer.claims[0].kind) == ("valid", "complete", "documented")


def test_unknown_source_is_invalid() -> None:
    report = _check(_documented(Citation(source_id="S99", quote="la política de calidad")))

    assert _reasons(report) == ["unknown_source"]
    assert (report.claims[0].outcome, report.claims[0].reason) == ("removed", "no_valid_citation")


def test_quote_not_in_its_source_is_invalid() -> None:
    report = _check(_documented(Citation(source_id="S1", quote="se revisa cada seis meses")))

    assert _reasons(report) == ["quote_not_found"]


@pytest.mark.parametrize(
    ("quote", "reason"),
    [(None, "missing_quote"), ("", "empty_quote"), ("   \n ", "empty_quote"), ("a" * (MAX_QUOTE_CHARS + 1), "quote_too_long")],
)
def test_missing_empty_or_long_quotes_are_invalid(quote: str | None, reason: str) -> None:
    report = _check(_documented(Citation(source_id="S1", quote=quote)))

    assert _reasons(report) == [reason]


def test_a_quote_of_exactly_the_limit_is_accepted_if_found() -> None:
    text = "x" * MAX_QUOTE_CHARS
    passages = [SourcePassage(source_id="S1", text=f"Inicio {text} fin", kind="text")]
    answer = GroundedAnswer(status="complete", claims=[_documented(Citation(source_id="S1", quote=text))])

    assert validate_citations(answer, passages).claims[0].outcome == "valid"


def test_quote_length_counts_nfc_characters() -> None:
    quote = "é" * MAX_QUOTE_CHARS  # 600 puntos de código en NFD, 300 en NFC
    passages = [SourcePassage(source_id="S1", text="é" * MAX_QUOTE_CHARS, kind="text")]
    answer = GroundedAnswer(status="complete", claims=[_documented(Citation(source_id="S1", quote=quote))])

    assert validate_citations(answer, passages).claims[0].outcome == "valid"


def test_aggregate_source_does_not_require_a_quote() -> None:
    for quote in (None, "", "  "):
        report = _check(_documented(Citation(source_id="S6", quote=quote)))
        assert report.claims[0].outcome == "valid", quote


def test_aggregate_quote_if_given_must_be_found() -> None:
    assert _reasons(_check(_documented(Citation(source_id="S6", quote="40 procedimientos")))) == ["quote_not_found"]


def test_table_quote_needs_a_word_besides_the_number() -> None:
    number = _check(_documented(Citation(source_id="S2", quote="8,2")))
    with_row = _check(_documented(Citation(source_id="S2", quote="Satisfacción del cliente | 8,2")))

    assert _reasons(number) == ["table_number_only"]
    assert with_row.claims[0].outcome == "valid"


#: Tabla en Markdown como la escribe el conversor en el formato 2 (2.17.0): pie, cabecera, separador y filas.
_MD_TABLE = (
    "Tabla 3. Gasto por partida\n\n"
    "| Partida | Importe | Variación |\n"
    "| - | - | - |\n"
    "| Personal | 1.003,50 EUR | -2 % |\n"
    "| Viajes de empresa | 240,00 EUR | 5 % |"
)


def _table_check(quote: str, text: str = _MD_TABLE) -> list[str]:
    passages = [SourcePassage(source_id="S1", text=text, kind="table")]
    report = validate_citations(GroundedAnswer(status="complete", claims=[_documented(Citation(source_id="S1", quote=quote))]), passages)
    return [invalid.reason for invalid in report.claims[0].invalid_citations]


@pytest.mark.parametrize(
    "quote",
    [
        "Personal | 1.003,50 EUR",  # primera celda de su fila
        "viajes de empresa | 240,00",  # sin tildes ni mayúsculas
        "| Partida | Importe |",  # cabecera
        "Importe | Variación | | - | - | - | | Personal | 1.003,50",  # de la cabecera a la fila, varias líneas
        "1.003,50 EUR | -2 % | | Viajes de empresa",  # la fila siguiente da su primera celda
    ],
)
def test_markdown_table_quote_with_header_or_row_label_is_valid(quote: str) -> None:
    assert _table_check(quote) == []


@pytest.mark.parametrize(
    ("quote", "reason"),
    [
        ("1.003,50 EUR", "table_without_header_or_row"),  # «EUR» es la unidad, no dice qué es el valor
        ("240,00 EUR | 5 %", "table_without_header_or_row"),
        ("Gasto por partida", "table_without_header_or_row"),  # el pie no es cabecera ni fila
        ("1.003,50", "table_number_only"),
    ],
)
def test_markdown_table_quote_without_header_or_row_label_is_rejected(quote: str, reason: str) -> None:
    assert _table_check(quote) == [reason]


def test_table_without_markdown_keeps_the_word_rule() -> None:
    """Tripletas de los `.json` anteriores a 2.17.0: basta una palabra de tres o más letras."""
    triplets = "Personal, Importe = 1.003,50 EUR. Viajes, Importe = 240,00 EUR."

    assert _table_check("1.003,50 EUR", triplets) == []
    assert _table_check("1.003,50", triplets) == ["table_number_only"]


def test_number_only_is_fine_outside_tables() -> None:
    passages = [SourcePassage(source_id="S1", text="Importe: 8,2 millones", kind="text")]
    answer = GroundedAnswer(status="complete", claims=[_documented(Citation(source_id="S1", quote="8,2"))])

    assert validate_citations(answer, passages).claims[0].outcome == "valid"


def test_generated_only_downgrades_to_inference() -> None:
    report = _check(_documented(Citation(source_id="S3", quote="diagrama del proceso de compras")))

    check = report.claims[0]
    assert (check.outcome, check.reason, check.result.kind if check.result else None) == ("downgraded", "generated_only", "inference")
    assert report.status == "complete" and report.downgraded == [check]


@pytest.mark.parametrize("source", ["S4", "S5"])
def test_index_or_repeated_alone_is_removed(source: str) -> None:
    quote = {"S4": "2. Alcance", "S5": "Documento controlado"}[source]
    report = _check(_documented(Citation(source_id=source, quote=quote)))

    assert (report.claims[0].outcome, report.claims[0].reason) == ("removed", "index_or_repeated_only")
    assert report.status == "partial"


def test_text_support_wins_over_generated_and_index() -> None:
    claim = _documented(
        Citation(source_id="S3", quote="diagrama del proceso"),
        Citation(source_id="S4", quote="1. Objeto"),
        Citation(source_id="S1", quote="se revisa cada doce meses"),
        Citation(source_id="S1", quote="no está"),
    )

    check = _check(claim).claims[0]

    assert check.outcome == "valid"
    assert [c.source_id for c in check.valid_citations] == ["S3", "S4", "S1"]
    assert check.result is not None and check.result.citations == check.valid_citations  # sin la inválida


def test_aggregate_supports_a_documented_claim() -> None:
    assert _check(_documented(Citation(source_id="S6", quote=None))).claims[0].outcome == "valid"


def test_inference_is_kept_without_valid_citations() -> None:
    claim = Claim(text="Probablemente se audita.", kind="inference", citations=[Citation(source_id="S99", quote="x")])

    report = _check(claim)

    assert (report.claims[0].outcome, report.status) == ("valid", "complete")
    assert report.answer.claims == [Claim(text="Probablemente se audita.", kind="inference", citations=[])]
    assert _reasons(report) == ["unknown_source"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [("complete", "partial"), ("partial", "partial"), ("no_evidence", "no_evidence"), ("needs_clarification", "needs_clarification")],
)
def test_status_becomes_partial_only_when_something_is_removed(status: str, expected: str) -> None:
    removed = _check(_documented(Citation(source_id="S1", quote="inventado")), status=status)

    assert removed.status == expected
    assert removed.answer.status == expected


def test_result_keeps_order_gaps_and_clarification() -> None:
    answer = GroundedAnswer(
        status="complete",
        claims=[
            _documented(Citation(source_id="S1", quote="por la dirección")),
            _documented(Citation(source_id="S1", quote="inventado")),
            Claim(text="Inferencia", kind="inference"),
        ],
        gaps=["fecha de aprobación"],
        clarification=None,
    )

    report = validate_citations(answer, PASSAGES)

    assert [check.index for check in report.claims] == [0, 1, 2]
    assert [check.index for check in report.removed] == [1]
    assert [claim.kind for claim in report.answer.claims] == ["documented", "inference"]
    assert report.answer.gaps == ["fecha de aprobación"]


def test_duplicate_source_ids_are_rejected() -> None:
    with pytest.raises(ValueError, match="S1"):
        validate_citations(GroundedAnswer(status="complete"), [PASSAGES[0], PASSAGES[0]])


def test_validation_is_deterministic_and_does_not_change_the_input() -> None:
    answer = GroundedAnswer(status="complete", claims=[_documented(Citation(source_id="S1", quote="inventado"))])
    before = answer.model_dump()

    first, second = validate_citations(answer, PASSAGES), validate_citations(answer, PASSAGES)

    assert first == second
    assert answer.model_dump() == before


def test_module_examples_run() -> None:
    assert doctest.testmod(grounding).failed == 0


# --- Contrato con el modelo -------------------------------------------------------------------------------------------


def _objects(schema: dict) -> list[dict]:
    found = [schema] if schema.get("type") == "object" else []
    for value in schema.get("properties", {}).values():
        found += _objects(value)
    if "items" in schema:
        found += _objects(schema["items"])
    return found


def test_schema_is_strict_compatible() -> None:
    schema = grounded_answer_schema()

    for node in _objects(schema):
        assert node["additionalProperties"] is False
        assert set(node["required"]) == set(node["properties"])
    assert "maxLength" not in json.dumps(schema)
    assert grounded_answer_schema() is not schema  # uno nuevo cada vez: quien lo modifique no cambia el de otros


def test_long_quote_does_not_invalidate_the_whole_answer() -> None:
    data = {
        "status": "complete",
        "claims": [{"text": "t", "kind": "documented", "citations": [{"source_id": "S1", "quote": "x" * 999}]}],
        "gaps": [],
        "clarification": None,
    }

    assert GroundedAnswer.model_validate(data).claims[0].citations[0].quote == "x" * 999


@pytest.mark.asyncio
@pytest.mark.parametrize("fallback", [False, True])
async def test_grounded_answer_works_with_complete_json(fallback: bool) -> None:
    content = {
        "status": "complete",
        "claims": [{"text": "Revisión anual", "kind": "documented", "citations": [{"source_id": "S1", "quote": "cada doce meses"}]}],
        "gaps": [],
        "clarification": None,
    }
    bodies: list[dict] = []

    def proxy(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if fallback and bodies[-1]["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": "response_format no admitido"})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})

    settings = AiSettings(base_url="https://proxy.test", virtual_key="sk-x", rate_limit_retries=0)
    async with LlmClient(settings, transport=httpx.MockTransport(proxy)) as client:
        result = await client.complete_json(
            "answer", [{"role": "user", "content": "¿Cada cuánto?"}], schema=grounded_answer_schema(), parse=GroundedAnswer.model_validate
        )

    assert bodies[0]["model"] == "doc-organize-answer" and bodies[0]["max_tokens"] == 2048
    assert result.response_format == ("json_object" if fallback else "json_schema")
    assert validate_citations(result.value, PASSAGES).claims[0].outcome == "valid"
