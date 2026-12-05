"""
Respuestas fundamentadas en documentos (2.16.0, L-21): el contrato de la tarea `answer` y la validación de sus citas.

El modelo responde un `GroundedAnswer`: afirmaciones (`Claim`), cada una `documented` o `inference`, con citas
(`Citation`) a las fuentes que se le dieron en el turno (`SourcePassage`, con un `source_id` que asigna quien llama:
`S1…Sn`). `validate_citations` comprueba esas citas de forma **pura y determinista**, sin IA ni E/S, y dice por
afirmación si vale, si pasa a `inference` o si se retira, y qué estado propone para la respuesta. No reintenta ni
compone el texto visible: eso lo decide quien llama (doc_organize_web, §9.2 de su `PROMPT_CHAT_DOCUMENTAL.md`).

Comprueba la **integridad** de las referencias y que la cita está en su fuente, no que la afirmación sea cierta.

Reglas (`CitationIssue` y `ClaimIssue` dan el motivo de cada decisión):

1. Toda cita se refiere a un `source_id` suministrado (`unknown_source`).
2. `quote` aparece en el texto de su fuente tras `normalize_citation_text` (`quote_not_found`): NFC, sin diacríticos y
   en minúsculas carácter a carácter (`fold_text`) y con los espacios colapsados.
3. Una cita sin `quote` (`missing_quote`), vacía o solo con espacios (`empty_quote`) o de más de `MAX_QUOTE_CHARS`
   caracteres (`quote_too_long`) no vale. Excepción: una fuente `aggregate` (recuento, listado) no exige `quote`; si la
   trae, se comprueba igual.
4. En una fuente `table`, la cita debe contener al menos una palabra de tres o más letras (`table_number_only`): un
   número suelto («12,5 %», «12 kg») no dice de qué columna es. Si la tabla está en Markdown (formato de conversión 2,
   2.17.0), esa palabra debe ser de su cabecera o de la primera celda de una fila que abarca la cita
   (`table_without_header_or_row`): «1.003,50 EUR» no dice qué es; «Personal | 1.003,50» o «Importe» sí. Una tabla que
   no está en Markdown (tripletas de los `.json` anteriores) se queda con la primera regla.
5. Una afirmación `documented` se apoya en fuentes `text`, `table` o `aggregate`. Si sus citas válidas son solo de
   `generated` (descripción automática de una imagen), pasa a `inference` (`generated_only`); si son solo de `index` o
   `repeated`, se retira (`index_or_repeated_only`); sin ninguna cita válida, se retira (`no_valid_citation`).
6. Una afirmación `inference` se conserva siempre, con sus citas válidas.
7. Si se retira alguna afirmación de una respuesta `complete` o `partial`, el estado propuesto es `partial`;
   `no_evidence` y `needs_clarification` no cambian.

Example:
    >>> passages = [SourcePassage(source_id="S1", text="El plazo de revisión es de DOCE meses.", kind="text")]
    >>> answer = GroundedAnswer(status="complete", claims=[
    ...     Claim(text="Se revisa cada año.", kind="documented",
    ...           citations=[Citation(source_id="S1", quote="plazo de revision es de doce meses")]),
    ...     Claim(text="Lo aprueba la dirección.", kind="documented",
    ...           citations=[Citation(source_id="S9", quote="aprobado por la dirección")]),
    ... ])
    >>> report = validate_citations(answer, passages)
    >>> report.claims[0].outcome, report.claims[1].outcome, report.claims[1].reason
    ('valid', 'removed', 'no_valid_citation')
    >>> report.status, len(report.answer.claims)
    ('partial', 1)
"""

import re
import unicodedata

from collections.abc import Callable, Sequence
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

#: Longitud máxima de una cita (`Citation.quote`), en caracteres (en NFC).
MAX_QUOTE_CHARS: Final = 300

SourceKind = Literal["text", "table", "generated", "index", "repeated", "aggregate"]
"""Tipo de una fuente del turno: `text` (párrafos), `table` (tabla), `generated` (descripción automática de una imagen),
`index` (índice o tabla de contenidos), `repeated` (texto que se repite en el documento, como cabeceras y pies) y
`aggregate` (recuento o listado que calcula quien llama)."""

CitationIssue = Literal[
    "unknown_source", "missing_quote", "empty_quote", "quote_too_long", "quote_not_found", "table_number_only", "table_without_header_or_row"
]
"""Por qué no vale una cita: fuente desconocida, sin cita, cita vacía, cita demasiado larga, cita que no está en su
fuente, número suelto en una tabla, o cita de una tabla en Markdown sin palabras de su cabecera ni de la primera celda
de su fila (2.17.0)."""

ClaimIssue = Literal["no_valid_citation", "generated_only", "index_or_repeated_only"]
"""Por qué una afirmación `documented` se retira (sin cita válida; solo índice o texto repetido) o pasa a `inference`
(solo descripciones automáticas)."""

ClaimOutcome = Literal["valid", "downgraded", "removed"]
"""Qué pasa con una afirmación: se conserva, pasa a `inference` o se retira."""

GroundedAnswerStatus = Literal["complete", "partial", "no_evidence", "needs_clarification"]
"""Estado de una respuesta: completa, parcial, sin evidencia en las fuentes o pendiente de una aclaración."""

#: Fuentes en las que puede apoyarse una afirmación `documented`.
_DOCUMENTED_KINDS: Final[frozenset[str]] = frozenset({"text", "table", "aggregate"})
_SPACES: Final = re.compile(r"\s+")
#: Palabra de tres o más letras (sin dígitos ni `_`): la que da sentido a un número en una tabla.
_TABLE_WORD: Final = re.compile(r"[^\W\d_]{3,}")
#: Separador de la cabecera de una tabla en Markdown (`| - | :--: |`).
_TABLE_SEPARATOR: Final = re.compile(r"^\s*\|(\s*:?-+:?\s*\|)+\s*$")


# --- Normalización ----------------------------------------------------------------------------------------------------
# No es `utils.folding.fold` (reglas de los ejes): esa usa `casefold` y NFKD y quita la puntuación, sin conservar la
# longitud. Aquí manda la de doc_organize_web, que conserva la puntuación (las tablas en Markdown llevan `|`) y la
# longitud (para resaltar la cita en el texto original).


def _fold_char(char: str) -> str:
    base = unicodedata.normalize("NFD", char)[0]
    lowered = base.lower()
    return lowered if len(lowered) == 1 else char


def fold_text(text: str) -> str:
    """`text` en NFC, sin diacríticos y en minúsculas carácter a carácter, con la **misma longitud** que su NFC.

    Cada carácter pasa al primer punto de código de su NFD, en minúsculas solo si `lower()` da un único carácter (no
    `casefold`: «ß» se queda como está). Al conservar la longitud, una posición en el texto plegado es la misma en el
    original en NFC (para resaltar lo encontrado). Es el `fold(nfc(text))` de doc_organize_web.

    Example:
        >>> fold_text("Revisión ÁGIL de Ñandú")
        'revision agil de nandu'
        >>> fold_text("Straße"), len(fold_text("e\\u0301")) == len("é")
        ('straße', True)
    """
    return "".join(_fold_char(char) for char in unicodedata.normalize("NFC", text))


def normalize_citation_text(text: str) -> str:
    """La forma en que se comparan una cita y su fuente: `fold_text` con los espacios colapsados y sin los de los
    extremos (saltos de línea, tabuladores y espacios no separables cuentan como espacio).

    Example:
        >>> normalize_citation_text("  Política\\nde  CALIDAD\\u00a02026 ")
        'politica de calidad 2026'
    """
    return _SPACES.sub(" ", fold_text(text)).strip()


# --- Contrato de la respuesta -----------------------------------------------------------------------------------------


class Citation(BaseModel):
    """Una cita: la fuente del turno y el fragmento literal que respalda la afirmación.

    `quote` no se limita en el modelo, para que una sola cita larga no invalide la respuesta entera: la rechaza
    `validate_citations` (`quote_too_long`).

    Attributes:
        source_id (str): Id de la fuente en el turno (`S1…Sn`).
        quote (str | None): Fragmento literal de la fuente, como mucho `MAX_QUOTE_CHARS` caracteres; `None` solo en una
            fuente `aggregate`.

    Example:
        >>> Citation(source_id="S2", quote="Revisión anual")
        Citation(source_id='S2', quote='Revisión anual')
    """

    model_config = ConfigDict(frozen=True)

    source_id: str = Field(..., description="Id de la fuente en el turno (S1…Sn)")
    quote: str | None = Field(default=None, description=f"Fragmento literal de la fuente (≤ {MAX_QUOTE_CHARS} caracteres); None solo en agregaciones")


class Claim(BaseModel):
    """Una afirmación de la respuesta, con sus citas.

    Attributes:
        text (str): La afirmación.
        kind (str): `documented` (está en las fuentes) o `inference` (se deduce de ellas).
        citations (list[Citation]): Citas que la respaldan.

    Example:
        >>> Claim(text="Se revisa cada año.", kind="inference").citations
        []
    """

    model_config = ConfigDict(frozen=True)

    text: str = Field(..., description="La afirmación")
    kind: Literal["documented", "inference"] = Field(..., description="documented (en las fuentes) o inference (deducida)")
    citations: list[Citation] = Field(default_factory=list, description="Citas que la respaldan")


class GroundedAnswer(BaseModel):
    """Respuesta fundamentada de la tarea `answer`: sirve de `parse` en `LlmClient.complete_json`, con el esquema de
    `grounded_answer_schema()`.

    Attributes:
        status (str): `complete`, `partial`, `no_evidence` o `needs_clarification`.
        claims (list[Claim]): Afirmaciones.
        gaps (list[str]): Lo que se buscó y no se encontró.
        clarification (str | None): Pregunta al usuario si `needs_clarification`.

    Example:
        >>> GroundedAnswer.model_validate({"status": "no_evidence", "claims": [], "gaps": ["plazo de revisión"],
        ...                                "clarification": None}).gaps
        ['plazo de revisión']
    """

    model_config = ConfigDict(frozen=True)

    status: GroundedAnswerStatus = Field(..., description="complete, partial, no_evidence o needs_clarification")
    claims: list[Claim] = Field(default_factory=list, description="Afirmaciones")
    gaps: list[str] = Field(default_factory=list, description="Lo que se buscó y no se encontró")
    clarification: str | None = Field(default=None, description="Pregunta al usuario si needs_clarification")


def grounded_answer_schema() -> dict[str, Any]:
    """Esquema JSON de `GroundedAnswer` para el `schema` de `LlmClient.complete_json` (un diccionario nuevo cada vez).

    Compatible con la salida `json_schema` estricta: todos los campos obligatorios, `additionalProperties: false` y los
    opcionales como `null`. El límite de `quote` va en su `description`, no en `maxLength`, que la salida estricta de
    algunos proveedores rechaza (y se caería siempre a `json_object`); lo comprueba `validate_citations`.

    Example:
        >>> schema = grounded_answer_schema()
        >>> len(schema["required"]), schema["additionalProperties"]
        (4, False)
    """
    citation = {
        "type": "object",
        "properties": {
            "source_id": {"type": "string", "description": "Id de la fuente (S1…Sn)"},
            "quote": {
                "type": ["string", "null"],
                "description": f"Fragmento literal de la fuente, como mucho {MAX_QUOTE_CHARS} caracteres; null solo en una agregación",
            },
        },
        "required": ["source_id", "quote"],
        "additionalProperties": False,
    }
    claim = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "kind": {"type": "string", "enum": ["documented", "inference"]},
            "citations": {"type": "array", "items": citation},
        },
        "required": ["text", "kind", "citations"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": ["complete", "partial", "no_evidence", "needs_clarification"]},
            "claims": {"type": "array", "items": claim},
            "gaps": {"type": "array", "items": {"type": "string"}},
            "clarification": {"type": ["string", "null"]},
        },
        "required": ["status", "claims", "gaps", "clarification"],
        "additionalProperties": False,
    }


# --- Validación -------------------------------------------------------------------------------------------------------


class SourcePassage(BaseModel):
    """Una fuente suministrada al modelo en el turno, con el **mismo texto** que se le envió.

    Attributes:
        source_id (str): Id en el turno (`S1…Sn`), único.
        text (str): Texto tal como se envió al modelo.
        kind (str): Tipo de fuente (`SourceKind`).

    Example:
        >>> SourcePassage(source_id="S1", text="| Año | Total |", kind="table").kind
        'table'
    """

    model_config = ConfigDict(frozen=True)

    source_id: str = Field(..., min_length=1, description="Id de la fuente en el turno (S1…Sn), único")
    text: str = Field(..., description="Texto tal como se envió al modelo")
    kind: SourceKind = Field(..., description="text, table, generated, index, repeated o aggregate")


class InvalidCitation(BaseModel):
    """Una cita que no vale, con el motivo.

    Attributes:
        citation (Citation): La cita.
        reason (str): Motivo (`CitationIssue`).
    """

    model_config = ConfigDict(frozen=True)

    citation: Citation
    reason: CitationIssue


class ClaimCheck(BaseModel):
    """Resultado de validar una afirmación.

    Attributes:
        index (int): Posición de la afirmación en `GroundedAnswer.claims`.
        claim (Claim): La afirmación original.
        outcome (str): `valid`, `downgraded` (pasa a `inference`) o `removed` (`ClaimOutcome`).
        reason (str | None): Motivo de `downgraded` o `removed` (`ClaimIssue`); `None` si vale.
        valid_citations (list[Citation]): Citas válidas.
        invalid_citations (list[InvalidCitation]): Citas que no valen, con su motivo.
        result (Claim | None): La afirmación resultante (solo con sus citas válidas y, si `downgraded`, como
            `inference`); `None` si se retira.
    """

    model_config = ConfigDict(frozen=True)

    index: int
    claim: Claim
    outcome: ClaimOutcome
    reason: ClaimIssue | None = None
    valid_citations: list[Citation] = Field(default_factory=list)
    invalid_citations: list[InvalidCitation] = Field(default_factory=list)
    result: Claim | None = None


class CitationReport(BaseModel):
    """Resultado de `validate_citations`.

    Attributes:
        claims (list[ClaimCheck]): Una comprobación por afirmación, en el orden de la respuesta.
        status (str): Estado propuesto para la respuesta (`partial` si se retiró alguna afirmación de una respuesta
            `complete` o `partial`).
        answer (GroundedAnswer): La respuesta resultante: el estado propuesto y solo las afirmaciones conservadas.
    """

    model_config = ConfigDict(frozen=True)

    claims: list[ClaimCheck]
    status: GroundedAnswerStatus
    answer: GroundedAnswer

    @property
    def removed(self) -> list[ClaimCheck]:
        """Las afirmaciones retiradas."""
        return [check for check in self.claims if check.outcome == "removed"]

    @property
    def downgraded(self) -> list[ClaimCheck]:
        """Las afirmaciones que pasaron a `inference`."""
        return [check for check in self.claims if check.outcome == "downgraded"]


def validate_citations(answer: GroundedAnswer, passages: Sequence[SourcePassage]) -> CitationReport:
    """Comprueba las citas de `answer` contra las fuentes del turno (reglas en la documentación del módulo).

    Pura y determinista: sin IA ni E/S; el mismo par de entradas da siempre el mismo informe.

    Args:
        answer: La respuesta del modelo.
        passages: Exactamente las fuentes enviadas al modelo en ese turno, con el mismo texto.

    Returns:
        `CitationReport` con el resultado de cada afirmación, el estado propuesto y la respuesta resultante.

    Raises:
        ValueError: Dos fuentes con el mismo `source_id`.

    Example:
        >>> passages = [
        ...     SourcePassage(source_id="S1", text="| Indicador | Valor |\\n| Satisfacción | 8,2 |", kind="table"),
        ...     SourcePassage(source_id="S2", text="Diagrama del proceso de compras.", kind="generated"),
        ... ]
        >>> answer = GroundedAnswer(status="complete", claims=[
        ...     Claim(text="La satisfacción es 8,2.", kind="documented", citations=[Citation(source_id="S1", quote="8,2")]),
        ...     Claim(text="Hay un diagrama de compras.", kind="documented",
        ...           citations=[Citation(source_id="S2", quote="diagrama del proceso de compras")]),
        ... ])
        >>> report = validate_citations(answer, passages)
        >>> first, second = report.claims
        >>> first.outcome, first.reason, first.invalid_citations[0].reason
        ('removed', 'no_valid_citation', 'table_number_only')
        >>> second.outcome, second.reason, second.result.kind
        ('downgraded', 'generated_only', 'inference')
    """
    by_id: dict[str, SourcePassage] = {}
    for passage in passages:
        if passage.source_id in by_id:
            raise ValueError(f"Fuente repetida en el turno: '{passage.source_id}'")
        by_id[passage.source_id] = passage
    normalized: dict[str, str] = {}

    def text_of(passage: SourcePassage) -> str:
        if passage.source_id not in normalized:
            normalized[passage.source_id] = normalize_citation_text(passage.text)
        return normalized[passage.source_id]

    checks = [_check_claim(index, claim, by_id, text_of) for index, claim in enumerate(answer.claims)]
    status: GroundedAnswerStatus = answer.status
    if status in ("complete", "partial") and any(check.outcome == "removed" for check in checks):
        status = "partial"
    result = GroundedAnswer(
        status=status,
        claims=[check.result for check in checks if check.result is not None],
        gaps=list(answer.gaps),
        clarification=answer.clarification,
    )
    return CitationReport(claims=checks, status=status, answer=result)


def _check_claim(index: int, claim: Claim, by_id: dict[str, SourcePassage], text_of: Callable[[SourcePassage], str]) -> ClaimCheck:
    valid: list[Citation] = []
    invalid: list[InvalidCitation] = []
    for citation in claim.citations:
        issue = _check_citation(citation, by_id, text_of)
        if issue is None:
            valid.append(citation)
        else:
            invalid.append(InvalidCitation(citation=citation, reason=issue))
    outcome: ClaimOutcome = "valid"
    reason: ClaimIssue | None = None
    kind = claim.kind
    if claim.kind == "documented":
        supports = {by_id[citation.source_id].kind for citation in valid}
        if supports & _DOCUMENTED_KINDS:
            pass
        elif "generated" in supports:
            outcome, reason, kind = "downgraded", "generated_only", "inference"
        elif supports:
            outcome, reason = "removed", "index_or_repeated_only"
        else:
            outcome, reason = "removed", "no_valid_citation"
    result = None if outcome == "removed" else Claim(text=claim.text, kind=kind, citations=valid)
    return ClaimCheck(index=index, claim=claim, outcome=outcome, reason=reason, valid_citations=valid, invalid_citations=invalid, result=result)


def _check_citation(citation: Citation, by_id: dict[str, SourcePassage], text_of: Callable[[SourcePassage], str]) -> CitationIssue | None:
    passage = by_id.get(citation.source_id)
    if passage is None:
        return "unknown_source"
    quote = citation.quote
    if passage.kind == "aggregate" and (quote is None or not quote.strip()):
        return None
    if quote is None:
        return "missing_quote"
    folded = normalize_citation_text(quote)
    if not folded:
        return "empty_quote"
    if len(unicodedata.normalize("NFC", quote)) > MAX_QUOTE_CHARS:
        return "quote_too_long"
    if folded not in text_of(passage):
        return "quote_not_found"
    if passage.kind == "table":
        return _check_table_quote(folded, passage.text)
    return None


def _table_lines(text: str) -> list[tuple[str, frozenset[str]]]:
    """Líneas no vacías de una tabla, normalizadas, cada una con las palabras que dan sentido a un valor en ella: en
    una fila de datos, las de su primera celda; en la cabecera, todas. Vacío si `text` no tiene una tabla en Markdown.

    `" ".join` de las líneas normalizadas es exactamente `normalize_citation_text(text)`.
    """
    raw = [line for line in text.splitlines() if _SPACES.sub("", line)]
    if not any(_TABLE_SEPARATOR.match(line) for line in raw):
        return []
    lines: list[tuple[str, frozenset[str]]] = []
    for index, line in enumerate(raw):
        stripped = line.strip()
        context = ""
        if stripped.startswith("|") and not _TABLE_SEPARATOR.match(stripped):
            after = raw[index + 1 :]
            block_rest = []
            for following in after:
                if not following.strip().startswith("|"):
                    break
                block_rest.append(following)
            is_header = any(_TABLE_SEPARATOR.match(following) for following in block_rest) and not any(
                _TABLE_SEPARATOR.match(previous) for previous in _block_before(raw, index)
            )
            context = stripped if is_header else stripped.strip("|").split("|", 1)[0]
        lines.append((normalize_citation_text(line), frozenset(_TABLE_WORD.findall(normalize_citation_text(context)))))
    return lines


def _block_before(lines: list[str], index: int) -> list[str]:
    """Líneas de tabla (`|…`) seguidas que preceden a `lines[index]`."""
    block: list[str] = []
    for previous in reversed(lines[:index]):
        if not previous.strip().startswith("|"):
            break
        block.append(previous)
    return block


def _check_table_quote(folded_quote: str, table_text: str) -> CitationIssue | None:
    """Regla 4: palabra de tres o más letras y, en una tabla en Markdown, de la cabecera o de la primera celda de una
    fila que abarca la cita (en alguna de sus apariciones)."""
    words = set(_TABLE_WORD.findall(folded_quote))
    if not words:
        return "table_number_only"
    lines = _table_lines(table_text)
    if not lines:
        return None
    spans: list[tuple[int, int, frozenset[str]]] = []
    position = 0
    for normalized, context in lines:
        spans.append((position, position + len(normalized), context))
        position += len(normalized) + 1
    joined = " ".join(normalized for normalized, _ in lines)
    start = joined.find(folded_quote)
    while start != -1:
        end = start + len(folded_quote)
        allowed = set().union(*(context for line_start, line_end, context in spans if line_start < end and start < line_end))
        if words & allowed:
            return None
        start = joined.find(folded_quote, start + 1)
    return "table_without_header_or_row"


__all__ = [
    "MAX_QUOTE_CHARS",
    "Citation",
    "CitationIssue",
    "CitationReport",
    "Claim",
    "ClaimCheck",
    "ClaimIssue",
    "ClaimOutcome",
    "GroundedAnswer",
    "GroundedAnswerStatus",
    "InvalidCitation",
    "SourceKind",
    "SourcePassage",
    "fold_text",
    "grounded_answer_schema",
    "normalize_citation_text",
    "validate_citations",
]
