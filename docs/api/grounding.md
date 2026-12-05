# Respuestas fundamentadas (2.16.0)

Contrato de la tarea de IA `answer` y validación **determinista** de sus citas, para responder preguntas sobre los
documentos con referencias comprobables (el chat documental de doc_organize_web). La librería no compone el prompt, no
llama a la IA por su cuenta ni reintenta. Da el contrato, el esquema para `LlmClient.complete_json` y la comprobación
de lo que responde el modelo.

## 1. Arquitectura y Diseño

```mermaid
flowchart LR
    W[Quien llama: fuentes S1…Sn y su prompt] --> C[LlmClient.complete_json<br/>tarea answer]
    C -->|schema=grounded_answer_schema()<br/>parse=GroundedAnswer.model_validate| G[GroundedAnswer]
    G --> V[validate_citations<br/>pura, sin E/S]
    W -->|las mismas fuentes| V
    V --> R[CitationReport: por afirmación<br/>valid, downgraded o removed;<br/>estado propuesto]
    R --> W2[Quien llama: reintento único,<br/>texto visible]
```

```python
from doc_organize import (
    GroundedAnswer, LlmClient, SourcePassage, grounded_answer_schema, settings_from_env, validate_citations,
)

passages = [SourcePassage(source_id="S1", text=texto_enviado, kind="text"), ...]  # exactamente lo enviado
async with LlmClient(settings_from_env()) as client:
    result = await client.complete_json(
        "answer", mensajes, schema=grounded_answer_schema(), parse=GroundedAnswer.model_validate
    )
report = validate_citations(result.value, passages)
if report.removed:
    ...  # quien llama decide si reintenta una vez; report.answer es la respuesta con lo que queda
```

El contrato no depende de que el proveedor admita salida estructurada: si el proxy rechaza `json_schema`,
`complete_json` cae a `json_object` y la respuesta se valida igual con `GroundedAnswer`.

## 2. API Reference

### Autodoc

::: doc_organize.ai.grounding
    options:
      show_root_heading: false
      members:
        - GroundedAnswer
        - Claim
        - Citation
        - SourcePassage
        - validate_citations
        - CitationReport
        - ClaimCheck
        - InvalidCitation
        - grounded_answer_schema
        - normalize_citation_text
        - fold_text

### Contratos

**Entrada de `validate_citations`**: las fuentes enviadas al modelo **en ese turno** (`source_id` únicos, asignados
por quien llama), con el **mismo texto** que se le envió (si el texto se redactó o se recortó, el de después). Un
`source_id` repetido lanza `ValueError`.

**Salida**: un `CitationReport` con un `ClaimCheck` por afirmación (citas válidas, citas inválidas con su motivo,
resultado y afirmación resultante), el estado propuesto (`status`) y la respuesta resultante (`answer`). La función es
pura: la misma entrada da siempre el mismo informe.

Comprueba la **integridad** de las referencias y que la cita está en su fuente. **No** comprueba que la afirmación sea
cierta: no presentes el resultado como «respuesta verificada».

### Reglas

| Regla | Motivo |
|---|---|
| La cita se refiere a una fuente suministrada | `unknown_source` («fuente desconocida») |
| La cita lleva `quote`, salvo en una fuente `aggregate` | `missing_quote` |
| `quote` no está vacía ni tiene solo espacios | `empty_quote` |
| `quote` tiene como mucho `MAX_QUOTE_CHARS` (300) caracteres en NFC | `quote_too_long` |
| `quote` aparece en el texto de su fuente tras `normalize_citation_text` | `quote_not_found` |
| En una fuente `table`, la cita contiene al menos una palabra de tres o más letras | `table_number_only` |
| En una fuente `table` en Markdown, esa palabra es de la cabecera o de la primera celda de una fila citada (2.17.0) | `table_without_header_or_row` |

Por afirmación `documented`, según las fuentes de sus citas **válidas**:

| Fuentes | Resultado | Motivo |
|---|---|---|
| Alguna `text`, `table` o `aggregate` | `valid` | — |
| Solo `generated` (descripción automática de una imagen) | `downgraded`: pasa a `inference` | `generated_only` («descripción automática») |
| Solo `index` o `repeated` | `removed` | `index_or_repeated_only` |
| Ninguna | `removed` | `no_valid_citation` («sin cita válida») |

Una afirmación `inference` se conserva siempre, con sus citas válidas. La afirmación resultante solo lleva las citas
válidas. Si se retira alguna afirmación de una respuesta `complete` o `partial`, el estado propuesto es `partial`;
`no_evidence` y `needs_clarification` no cambian.

**Decisiones**:

- **Agregaciones**: una cita a una fuente `aggregate` (recuento, listado) no exige `quote`: si es `None` o está vacía,
  vale. Si trae una, se comprueba como las demás. Una agregación apoya una afirmación `documented`; si no lo hiciera,
  «hay 12 procedimientos» se retiraría siempre.
- **Tablas**: un número suelto («12,5 %», «12 kg», «| 2024 | 12 |») no dice de qué columna es. La cita debe llevar
  una palabra de tres o más letras («Total 12,5 %» vale). Desde 2.17.0, si el texto de la fuente es una tabla en
  Markdown (línea separadora `| - | - |`, como la escribe el conversor en el formato 2), esa palabra tiene que ser de
  la cabecera o de la primera celda de alguna fila que la cita abarca: «Personal | 1.003,50 EUR» vale; «1.003,50 EUR»,
  no, porque «EUR» es la unidad y no dice de qué fila es (`table_without_header_or_row`). Un pasaje de tabla sin
  Markdown (las tripletas de los `.json` anteriores) sigue con la regla de 2.16.0.
- **Cita larga**: `Citation` no limita `quote`, para que una sola cita larga no invalide la respuesta entera al
  validarla con `GroundedAnswer`. La descarta `validate_citations`.

### Normalización

`normalize_citation_text` es la misma de doc_organize_web (`nfc`, `fold` y `squash` de
`backend/app/domain/passages/text.py`):

1. NFC.
2. `fold_text`: cada carácter pasa al primer punto de código de su NFD, en minúsculas solo si `lower()` da un único
   carácter. No usa `casefold` («ß» se queda como está) y **conserva la longitud** del texto en NFC, así que una
   posición en el texto plegado vale en el original para resaltar la cita.
3. Espacios colapsados (saltos de línea, tabuladores y espacios no separables cuentan como espacio) y sin los de los
   extremos.

No es el `fold` de las reglas de los ejes (`doc_organize.utils.folding`), que quita la puntuación y no conserva la
longitud.

### Esquema para el modelo

`grounded_answer_schema()` devuelve un diccionario nuevo en cada llamada, compatible con `json_schema` estricto: todos
los campos son obligatorios, `additionalProperties: false` y los opcionales van como `null`. El límite de `quote` va en
su `description` y no en `maxLength`, porque la salida estricta de algunos proveedores no admite `maxLength`. Con él,
el proxy rechazaría siempre el esquema y la llamada caería a `json_object`.

## 3. Componentes y Clases

| Nombre | Qué es |
|---|---|
| `GroundedAnswer` | Respuesta: `status`, `claims`, `gaps`, `clarification` |
| `Claim` | Afirmación: `text`, `kind` (`documented` o `inference`), `citations` |
| `Citation` | Cita: `source_id` y `quote` (`None` solo en agregaciones) |
| `SourcePassage` | Fuente del turno: `source_id`, `text`, `kind` (`SourceKind`) |
| `CitationReport` | Resultado: `claims` (`ClaimCheck`), `status`, `answer`; propiedades `removed` y `downgraded` |
| `ClaimCheck` | Por afirmación: `index`, `claim`, `outcome` (`ClaimOutcome`), `reason` (`ClaimIssue`), `valid_citations`, `invalid_citations` (`InvalidCitation`), `result` |
| `GroundedAnswerStatus`, `SourceKind`, `CitationIssue`, `ClaimIssue`, `ClaimOutcome` | Tipos `Literal` de los campos anteriores |
| `MAX_QUOTE_CHARS` | 300 |

## 4. Dependencias y Requisitos

Sin dependencias nuevas: Pydantic v2 y la biblioteca estándar. `validate_citations` no hace E/S ni llama a la IA. Para
la llamada al modelo, la tarea `answer` de [`LlmClient`](llm_client.md) (modelo, clave, `max_tokens` y timeout
propios).

## 5. Ejemplos Relacionados

- [Cliente único de IA](llm_client.md): la tarea `answer` y `LlmClient.model_info` para leer la ventana del modelo
  antes de preparar el contexto.
