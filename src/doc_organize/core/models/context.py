"""Contexto de un proyecto: dominios, clasificación por ejes, decisiones, versiones e histórico, con la migración v1."""

from datetime import UTC, datetime
from typing import Any, Final, Literal

from pydantic import AliasChoices, BaseModel, Field, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator

from doc_organize.core.constants import UNCLASSIFIED_SLUG
from doc_organize.core.models.ai import AiTask, PromptProvenance
from doc_organize.core.models.enums import (
    DomainStatus,
)
from doc_organize.core.models.taxonomy import TaxonomyAxis, TaxonomyEntry

# ===== Modelos de contexto y dominios (organización documental, `doc_organize.context`) =====


DocumentEnrichmentField = Literal["description", "keywords"]
"""Campos de `DomainDocument` que la IA puede rellenar (`DomainDocument.ai_filled`, 1.5.0)."""


AxisClassifiedBy = Literal["rules", "semantic", "ai", "human"]
"""Quién asignó un valor de un eje (`AxisValue.classified_by`, 2.0.0): reglas, semántica (embeddings), IA o una persona."""


class AxisValue(BaseModel):
    """Un valor de un eje asignado a un documento (2.0.0, A3).

    Attributes:
        slug (str): Valor del catálogo del eje (saneado).
        name (str): Nombre legible del valor.
        confidence (float): Confianza 0-1 de quien lo asignó.
        classified_by (str): `rules`, `semantic`, `ai` o `human`.
        evidence (str | None): Cita literal del documento que lo justifica (IA, 2.0.0 M5); `None` si no hay.
        evidence_verified (bool | None): Si la cita aparece en el texto enviado; `None` sin cita.

    Example:
        >>> AxisValue(slug="ens", name="ENS", confidence=0.6, classified_by="rules").evidence is None
        True
    """

    slug: str = Field(..., min_length=1, description="Valor del catálogo del eje")
    name: str = Field(..., description="Nombre legible del valor")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confianza 0-1")
    classified_by: AxisClassifiedBy = Field(..., description="Quién lo asignó")
    evidence: str | None = Field(default=None, description="Cita literal que justifica el valor, si la hay")
    evidence_verified: bool | None = Field(default=None, description="Si la cita aparece en el texto del documento; `None` sin cita")

    @model_serializer(mode="wrap")
    def _omit_missing_evidence(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Sin cita, `evidence` y `evidence_verified` no se escriben: hay un valor por eje y documento, y en un corpus
        grande esos dos `null` pesaban casi un tercio de la clasificación en `index.json`."""
        data: dict[str, Any] = handler(self)
        for key in ("evidence", "evidence_verified"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class DocumentClassification(BaseModel):
    """Clasificación de un documento en todos los ejes de la taxonomía (2.0.0, A3).

    `axes` tiene una clave por eje del contexto (`Context.taxonomy_axes`): una lista vacía significa que el eje se
    evaluó y no se asignó ningún valor (en un eje organizador, el documento queda en «Sin Clasificar»).

    Example:
        >>> classification = DocumentClassification(
        ...     axes={"normative_frameworks": [AxisValue(slug="ens", name="ENS", confidence=0.6, classified_by="rules")]}
        ... )
        >>> classification.slugs("normative_frameworks"), classification.slugs("evidence")
        (['ens'], [])
    """

    axes: dict[str, list[AxisValue]] = Field(default_factory=dict, description="Valores asignados por clave de eje")

    def slugs(self, key: str) -> list[str]:
        """Los slugs asignados en el eje `key` (vacío si ninguno o si el eje no existe)."""
        return [value.slug for value in self.axes.get(key, [])]


class DomainDocument(BaseModel):
    """Un documento clasificado dentro de un `Domain` (Sub-fase A o B, ver `.ai/sessions/2026-09-08-organizacion-documental-contextos/00_REQUEST.md` §2.4-§2.5)."""

    source_path: str = Field(..., description="Ruta del documento original")
    markdown_path: str = Field(..., description="Ruta del `.md` generado por `converter/`")
    json_path: str = Field(..., description="Ruta del `.json` generado por `converter/` (fuente de la clasificación, §2.4)")
    images_dir: str | None = Field(
        default=None,
        description="Carpeta con las imágenes extraídas del documento (`ConversionResult.images_dir`), si las hubo",
    )
    title: str = Field(..., description="Título del documento")
    document_type: str = Field(..., description="Tipo de documento dentro del dominio (extensión original, en minúsculas, sin punto)")
    material_type: str | None = Field(
        default=None,
        description=(
            "Slug del tipo de material de origen (segundo eje de clasificación, catálogo de "
            "eje `subfolder` del `TaxonomyManifest`), o `None` en modo sin manifiesto de taxonomía"
        ),
    )
    material_type_name: str | None = Field(
        default=None,
        description=(
            "Nombre legible de `material_type` (`TaxonomyEntry.name` del eje `subfolder` del manifiesto), o `None` si "
            "`material_type` es el placeholder `sin-clasificar` o no hay manifiesto — el llamador (p. ej. "
            "`SiteGenerator`) recurre entonces a derivar una etiqueta a partir del slug"
        ),
    )
    confidence: float = Field(..., ge=0.0, le=1.0, description="Score de confianza de la clasificación, 0-1")
    classified_by: str = Field(default="rules", description="'rules' (Sub-fase A) o 'ai' (Sub-fase B) según qué clasificó el documento")
    rules_domain: str | None = Field(
        default=None,
        description=(
            "Dominio que propusieron las reglas (Sub-fase A), aunque no alcanzase el umbral y lo decidiera la IA (1.5.0); "
            "None si las reglas no propusieron ninguno o el contexto es anterior"
        ),
    )
    rules_confidence: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Score de las reglas para `rules_domain` (1.5.0); None si el contexto es anterior"
    )
    rules_material_type: str | None = Field(
        default=None,
        description=(
            "Tipo de material que asignaron las reglas (modo manifiesto, 2.7.0), aunque después lo sustituyera la IA "
            '(`ai_scope="all"`); None si las reglas no lo asignaron o el contexto es anterior'
        ),
    )
    rules_material_type_confidence: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Score de las reglas para `rules_material_type` (2.7.0); None si no lo asignaron"
    )
    ai_domain: str | None = Field(
        default=None,
        description=(
            "Dominio que propuso la IA, si se le preguntó (1.5.0). En modo manifiesto puede no coincidir con el dominio "
            "del documento: si las reglas ya lo habían decidido, la propuesta de la IA para ese eje no se aplica"
        ),
    )
    ai_confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Confianza que dio la IA en `ai_domain`, si se le preguntó por este documento (1.5.0); None si no",
    )
    ai_reasoning: str | None = Field(
        default=None, description="Justificación breve que dio la IA al clasificar este documento (1.5.0, hasta 500 caracteres); None si no"
    )
    material_type_confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Score del eje de tipo de material, de las reglas o de la IA según quién lo decidió (1.5.0, modo manifiesto); None si no",
    )
    organized_path: str | None = Field(
        default=None,
        description=(
            "Ruta POSIX del `.md` copiado, relativa a la carpeta reorganizada (`<dominio>/<tipo>/<carpeta>/<stem>.md`), "
            "o `None` si aún no se ha calculado (contextos de antes de 0.14.0). La rellenan `ContextBuilder` y "
            "`Reorganizer` con `resolve_organized_paths` (L-8d); solo informativa: `Reorganizer`/`SiteGenerator` la "
            "recalculan siempre y nunca usan el valor leído de `index.json`"
        ),
    )
    author: str | None = Field(
        default=None, description="Autor declarado en el propio documento (PDF `/Author`, Office `dc:creator`, 1.5.0); nunca la IA"
    )
    description: str | None = Field(
        default=None,
        description="Descripción declarada en el documento (PDF `/Subject`, Office `dc:description` o `dc:subject`), o de la IA si falta (1.5.0)",
    )
    keywords: list[str] = Field(
        default_factory=list,
        description="Palabras clave declaradas en el documento (PDF `/Keywords`, Office `cp:keywords`), o de la IA si faltan (1.5.0)",
    )
    language: str | None = Field(
        default=None,
        description="Idioma principal (ISO 639-1, p. ej. 'es') detectado en el texto convertido con py3langid (1.5.0); None si no es seguro",
    )
    ai_filled: list[DocumentEnrichmentField] = Field(
        default_factory=list, description="Campos que rellenó la IA porque el documento no los declaraba (1.5.0); vacío si ninguno"
    )
    source_sha256: str | None = Field(
        default=None, description="SHA-256 del original al construir el contexto (2.0.0, F4); None si no se conocía o el contexto es anterior"
    )
    version: str | None = Field(default=None, description="Versión del documento en su grupo (`1.2`, 2.0.0 F5); None si no tiene")
    version_group: str | None = Field(default=None, description="Clave de su grupo de versiones (`DocumentVersionGroup.key`)")
    is_current: bool | None = Field(default=None, description="Si es la versión vigente de su grupo; None si no tiene grupo")
    classification: DocumentClassification = Field(
        default_factory=DocumentClassification,
        description=(
            "Valores de cada eje (2.0.0): los organizadores repiten el dominio y `material_type`, con quién los asignó; "
            "los demás ejes solo están aquí"
        ),
    )

    @field_validator("document_type", "material_type")
    @classmethod
    def _validate_folder_segment(cls, value: str | None) -> str | None:
        """3.5.2: son tramos de la ruta reorganizada (`<dominio>/<tipo>/…`); con `..` se copiaría fuera de ella."""
        return None if value is None else _path_segment(value)


def _path_segment(value: str) -> str:
    """`validate_path_segment` como `ValueError` (lo que Pydantic convierte en `ValidationError`)."""
    from doc_organize.core.exceptions import InvalidPathError
    from doc_organize.core.output_folder import validate_path_segment

    try:
        return validate_path_segment(value)
    except InvalidPathError as exc:
        raise ValueError(str(exc)) from exc


UnclassifiedReason = Literal["incomplete_artifacts", "below_threshold"]
"""Por qué un documento quedó sin clasificar (`UnclassifiedDocument.reason`, 1.6.0).

- `"incomplete_artifacts"`: la conversión falló o falta su `.md` o su `.json` (o el `.json` no se puede leer).
- `"below_threshold"`: tiene sus artefactos, pero las reglas no llegaron al umbral y la IA no lo asignó (estaba
  desactivada, se detuvo o no eligió ningún dominio).
"""


class UnclassifiedDocument(BaseModel):
    """Un documento que `ContextBuilder.build()` dejó sin clasificar, con lo que se sabe de él (1.6.0, G42).

    Persistido por `ContextRegistry` en `unclassified.json`, junto a `context.json`. No reutiliza `DomainDocument`:
    puede no tener `.md` ni `.json`, y no tiene dominio ni confianza. La IA no lo enriquece: `description` y `keywords`
    son solo lo que declara el original.

    Example:
        >>> document = UnclassifiedDocument(source_path="/datos/acta.pdf", document_type="pdf", reason="incomplete_artifacts")
        >>> document.reason, document.title, document.keywords
        ('incomplete_artifacts', None, [])
    """

    source_path: str = Field(..., description="Ruta del documento original")
    title: str | None = Field(
        default=None, description="Título del `.json` de conversión o, si no lo da, el nombre del `.md`; None si no hay ninguno"
    )
    document_type: str = Field(..., description="Extensión original en minúsculas, sin punto ('desconocido' si no tiene)")
    markdown_path: str | None = Field(default=None, description="Ruta del `.md` generado, si la conversión lo dejó")
    json_path: str | None = Field(default=None, description="Ruta del `.json` generado, si la conversión lo dejó")
    reason: UnclassifiedReason = Field(..., description="Por qué quedó sin clasificar")
    rules_domain: str | None = Field(
        default=None, description="Dominio que propusieron las reglas por debajo del umbral; None si no propusieron ninguno"
    )
    rules_confidence: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Confianza de `rules_domain`; None si las reglas no puntuaron el documento"
    )
    author: str | None = Field(default=None, description="Autor declarado en el original (como `DomainDocument.author`)")
    description: str | None = Field(default=None, description="Descripción declarada en el original; nunca de la IA")
    keywords: list[str] = Field(default_factory=list, description="Palabras clave declaradas en el original; nunca de la IA")
    language: str | None = Field(default=None, description="Idioma detectado en el texto convertido (ISO 639-1); None sin `.json` o si no es seguro")
    classification: DocumentClassification = Field(
        default_factory=DocumentClassification, description="Valores de los ejes que no organizan carpetas (2.0.0); vacío sin texto"
    )
    source_sha256: str | None = Field(default=None, description="SHA-256 del original al construir el contexto (2.0.0, F4); None si no se conocía")
    version: str | None = Field(default=None, description="Versión del documento en su grupo (`1.2`, 2.0.0 F5); None si no tiene")
    version_group: str | None = Field(default=None, description="Clave de su grupo de versiones (`DocumentVersionGroup.key`)")
    is_current: bool | None = Field(default=None, description="Si es la versión vigente de su grupo; None si no tiene grupo")


class Domain(BaseModel):
    """Un dominio documental dentro del `Context` de un proyecto."""

    slug: str = Field(..., description="Identificador corto del dominio (kebab-case)")
    name: str = Field(..., description="Nombre legible del dominio")
    description: str | None = Field(default=None, description="Descripción del dominio, o `None` si no se ha rellenado todavía")
    status: DomainStatus = Field(default=DomainStatus.DRAFT, description="Estado del dominio")
    predefined: bool = Field(default=False, description="Si el dominio fue predefinido por el usuario (catálogo) o descubierto automáticamente")
    documents: list[DomainDocument] = Field(default_factory=list, description="Documentos clasificados en este dominio")

    @field_validator("slug")
    @classmethod
    def _validate_slug(cls, value: str) -> str:
        """3.5.2: es la carpeta del dominio, que `Reorganizer` borra entera al reconstruir; con `..` sería la del
        proyecto. Un `context.json` manipulado no se carga."""
        return _path_segment(value)

    @property
    def is_placeholder(self) -> bool:
        """Si es el dominio marcador `UNCLASSIFIED_SLUG` («sin-clasificar»): reúne los documentos cuyo eje de carpeta
        no llegó al umbral. No es un dominio del catálogo; desde 2.6.0 nace en `DomainStatus.DRAFT`.

        Example:
            >>> Domain(slug="sin-clasificar", name="Sin Clasificar").is_placeholder
            True
        """
        return self.slug == UNCLASSIFIED_SLUG


AiClassificationStopReason = Literal["auth", "connection", "budget"]
"""Motivo por el que `ContextBuilder.build()` detuvo una fase de IA (`AiPhaseStats.stopped`, L-3a/L-3b)."""

AiScope = Literal["off", "unclassified", "missing_axes", "all", "all_axes"]
"""Qué documentos van a la IA para clasificarse (`ContextBuilder.build(ai_scope=)`, 2.0.0): ninguno; los que las reglas
dejaron sin clasificar en algún eje organizador (`unclassified`, la Sub-fase B de 1.x); además los que tienen vacío
algún eje que solo etiqueta (`missing_axes`, opt-in: más documentos van a la IA); o todos, en los ejes organizadores,
sustituyendo lo que asignaron las reglas (`all`, 2.7.0, solo con manifiesto: todo el corpus va a la IA); o como `all` y
además, en la misma llamada, los ejes que solo etiquetan y estén vacíos, sin sustituir nada en ellos (`all_axes`, 2.8.0)."""


class AiPhaseStats(BaseModel):
    """Recuentos de una fase de IA de una construcción (2.0.0; antes campos sueltos `ai_documents_*` y `ai_enrichment_*`).

    `sent == assigned + failed + enviados sin asignación` siempre.

    Attributes:
        sent (int): Documentos enviados (una llamada por documento).
        assigned (int): Enviados en los que la IA asignó algo (un eje, o un campo al describir).
        failed (int): Enviados cuya llamada falló.
        stopped (str | None): Por qué paró antes de terminar (`auth`, `connection`, `budget`), o `None`.
        prompt_tokens (int): Tokens de entrada, según el proxy.
        completion_tokens (int): Tokens de salida, según el proxy.
        response_format (str | None): `json_schema` o `json_object` (si el modelo no admite el esquema), en la última
            llamada que respondió.
        cached (int): Documentos resueltos con la caché de resultados (`AiResultCache`), sin llamar al modelo; no
            cuentan en `sent` ni consumen `ai_max_documents`.
        replaced (int): Ejes organizadores en los que la IA sustituyó un valor distinto que habían asignado las reglas
            (`ai_scope="all"`, 2.7.0); 0 con los demás alcances.
    """

    sent: int = Field(default=0, ge=0)
    assigned: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    stopped: AiClassificationStopReason | None = None
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    response_format: Literal["json_schema", "json_object"] | None = None
    cached: int = Field(default=0, ge=0, description="Documentos resueltos con la caché de resultados, sin llamar al modelo (2.0.0)")
    replaced: int = Field(default=0, ge=0, description='Ejes en que la IA sustituyó un valor distinto de las reglas (`ai_scope="all"`, 2.7.0)')


class AiStats(BaseModel):
    """Qué hizo la IA en una construcción (2.0.0, `Context.ai_stats`).

    Attributes:
        scope (AiScope): Alcance de la clasificación con IA.
        enrich (bool): Si se pidió describir los documentos que no declaran descripción o palabras clave.
        classification (AiPhaseStats): Clasificación (tarea `classify`).
        enrichment (AiPhaseStats): Descripción (tarea `enrich`).
    """

    scope: AiScope = "off"
    enrich: bool = False
    classification: AiPhaseStats = Field(default_factory=AiPhaseStats)
    enrichment: AiPhaseStats = Field(default_factory=AiPhaseStats)
    semantic: bool = Field(default=False, description="Si se usó la sub-fase semántica (2.0.0, G4)")
    semantic_classification: AiPhaseStats = Field(
        default_factory=AiPhaseStats,
        description="Sub-fase semántica: `sent` = textos embebidos, `cached` = sacados del índice, `assigned` = documentos con algún eje asignado",
    )


class DocumentCredentialFindings(BaseModel):
    """Credenciales redactadas en el texto de un documento antes de enviarlo a la IA (1.7.0), **sin los valores**.

    Attributes:
        source_path (str): Documento, con la misma ruta que su `DomainDocument`/`UnclassifiedDocument`.
        rules (dict[str, int]): Cuántos valores se redactaron por regla (`doc_organize.security.CREDENTIAL_RULES`).
    """

    source_path: str
    rules: dict[str, int] = Field(default_factory=dict)


DecisionAction = Literal["confirm", "set_axis", "exclude", "set_current_version"]
"""Qué decide una persona sobre un documento (2.0.0, F6): confirmar su clasificación (los valores de todos sus ejes en
`ClassificationDecision.axes`), fijar los valores de un eje, sacarlo del contexto, o marcarlo como la versión vigente
de su grupo de versiones (F5)."""

DecisionIssueReason = Literal["source_changed", "unknown_axis", "unknown_value", "missing_document", "no_manifest", "not_versioned"]


class ClassificationDecision(BaseModel):
    """Una decisión de una persona sobre la clasificación de un documento (2.0.0, F6).

    Se aplica en cada construcción **después de las reglas y antes de la IA**: los ejes decididos quedan con
    `classified_by="human"` y ni las reglas ni la IA los cambian. Si el original cambió desde la decisión
    (`source_sha256` distinto), deja de aplicarse y aparece en `Context.stale_decisions` para revisarla. Un `exclude` es la
    excepción (4.1.0): el documento sigue excluido y la decisión aparece igualmente ahí para revisarla.

    Attributes:
        id (str): Identificador único (lo pone `ClassificationDecisionStore.add` si falta).
        document_key (str): Ruta del original relativa a la raíz de escaneo (`document_key`).
        source_sha256 (str | None): Huella del original cuando se decidió; `None` = vale para cualquier versión.
        action (DecisionAction): `confirm`, `set_axis` o `exclude`.
        axes (dict[str, list[str]]): Valores por eje: uno solo en `set_axis`, todos los del documento en `confirm`,
            vacío en `exclude`. En un eje que organiza (carpeta, subcarpeta) va exactamente un valor.
        author (str | None): Quién decidió.
        decided_at (str): Cuándo (ISO 8601).
        reason (str | None): Por qué, si se dijo.
        revoked_at (str | None): Cuándo se revocó o sustituyó (solo en el historial).
        revoked_by (str | None): Quién la revocó.
        revoke_reason (str | None): Por qué (`"replaced"` si la sustituyó otra).

    Example:
        >>> decision = ClassificationDecision(document_key="ENS/plan.pdf", action="set_axis", axes={"domains": ["seguridad"]})
        >>> decision.axis
        'domains'
    """

    id: str = Field(default="", description="Identificador único")
    document_key: str = Field(..., min_length=1, description="Ruta del original relativa a la raíz de escaneo")
    source_sha256: str | None = Field(default=None, description="Huella del original al decidir; None = cualquier versión")
    action: DecisionAction = Field(..., description="confirm, set_axis o exclude")
    axes: dict[str, list[str]] = Field(default_factory=dict, description="Valores decididos por eje")
    author: str | None = Field(default=None, description="Quién decidió")
    decided_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"), description="Cuándo (ISO 8601)")
    reason: str | None = Field(default=None, description="Por qué")
    revoked_at: str | None = Field(default=None, description="Cuándo se revocó (historial)")
    revoked_by: str | None = Field(default=None, description="Quién la revocó")
    revoke_reason: str | None = Field(default=None, description="Por qué se revocó; 'replaced' si la sustituyó otra")

    @model_validator(mode="after")
    def _check_axes(self) -> ClassificationDecision:
        if self.action == "set_axis" and len(self.axes) != 1:
            raise ValueError("set_axis decide exactamente un eje")
        if self.action == "confirm" and not self.axes:
            raise ValueError("confirm necesita los valores de los ejes que se confirman")
        if self.action in ("exclude", "set_current_version") and self.axes:
            raise ValueError(f"{self.action} no lleva valores")
        return self

    @property
    def axis(self) -> str | None:
        """El eje de un `set_axis`; `None` en las demás acciones."""
        return next(iter(self.axes)) if self.action == "set_axis" else None


class DecisionIssue(BaseModel):
    """Una decisión que hay que revisar tras una construcción, y por qué (2.0.0, F6). No se aplicó, salvo un `exclude` con
    `source_changed` (4.1.0): ese documento sigue excluido y `detail` lo dice.

    `reason`: `source_changed` (el original cambió desde la decisión), `unknown_axis`/`unknown_value` (el eje o el
    valor ya no están en el catálogo), `missing_document` (el documento no está en la construcción), `no_manifest`
    (sin manifiesto no se aplican decisiones) o `not_versioned` (`set_current_version` de un documento que no está en
    ningún grupo de versiones).
    """

    decision_id: str
    document_key: str
    reason: DecisionIssueReason
    detail: str | None = None


VersionsMode = Literal["all", "mark", "current_only"]
"""Qué hace la construcción con las versiones de un mismo documento (2.0.0, F5): `all` (como 1.x: cada fichero es un
documento), `mark` (todas se clasifican y llevan su versión y si son la vigente) o `current_only` (solo la vigente se
clasifica, se publica y va a la IA; las demás quedan en `Context.superseded_documents`)."""


class DocumentVersionGroup(BaseModel):
    """Un grupo de versiones de un mismo documento en el contexto (2.0.0, F5).

    Attributes:
        key (str): Carpeta y nombre sin el marcador de versión, normalizados.
        members (list[str]): Originales, de la versión más baja a la más alta.
        versions (list[str]): Versión de cada uno (`1.2`), en el mismo orden.
        current (str): Original vigente: la versión más alta o la que decidió una persona.
        confirmed (bool): Si la vigente la confirmó una persona (`set_current_version`).
    """

    key: str
    members: list[str]
    versions: list[str]
    current: str
    confirmed: bool = False


class Context(BaseModel):
    """Contexto de organización documental de un proyecto: configuración de clasificación + dominios.

    Persistido por `ContextRegistry` en `<project.root_path>/context.json` (metadatos +
    resumen de dominios) más `<project.root_path>/domains/<slug>/{DOMAIN.md,index.json}`
    por dominio (ver §3 del `00_REQUEST.md` de la sesión que originó este modelo).

    Sin `tenant_id` desde 1.0.0 (L-12): un `context.json` antiguo que lo traiga se sigue leyendo y el campo se ignora.
    """

    schema_version: int = Field(
        default=1,
        description=(
            "Versión del formato (2.0.0: 2). Un `context.json` de 1.x (sin el campo) se migra al leerlo: "
            "`taxonomy_axes` y la `classification` de cada documento salen de su dominio y su tipo de material"
        ),
    )
    project_name: str = Field(..., description="Nombre del proyecto propietario de este contexto")
    taxonomy_axes: list[TaxonomyAxis] = Field(
        default_factory=list,
        description="Ejes con los que se clasificó (2.0.0), sin `keywords` ni `examples`; sin manifiesto, solo `domains`",
    )
    output_folder_name: str = Field(default="organizado", description="Nombre de la carpeta de salida reorganizada, relativa a `root_path`")
    ai_fallback_threshold: float = Field(default=0.5, description="Score mínimo de las reglas para clasificar un eje sin IA")
    built_with_version: str | None = Field(
        default=None,
        description=(
            "Versión de doc_organize que construyó el contexto (1.5.0): identifica las reglas de clasificación, que son "
            "código; `None` en contextos anteriores"
        ),
    )
    domains: list[Domain] = Field(default_factory=list, description="Dominios detectados/confirmados")
    unclassified_documents: list[str] = Field(
        default_factory=list,
        description="`source_path` de documentos sin clasificar (score insuficiente, artefactos incompletos, o IA deshabilitada)",
    )
    unclassified_details: list[UnclassifiedDocument] = Field(
        default_factory=list,
        description=(
            "Los mismos documentos que `unclassified_documents`, en el mismo orden, con motivo, título, autor, descripción, "
            "palabras clave e idioma (1.6.0, G42). Se guarda aparte, en `unclassified.json`; vacía en contextos anteriores"
        ),
    )
    reorganized: bool = Field(
        default=False,
        description="Si `Reorganizer.reorganize()` terminó con éxito para esta versión del contexto — `False` si nunca se intentó o si falló a medias (AUDIT_CODE sesión 2026-09-08)",
    )
    reorganize_failed_documents: list[str] = Field(
        default_factory=list,
        description=(
            "`source_path` de los documentos que `Reorganizer.reorganize()` no pudo copiar en la última reorganización "
            "(p. ej. algún tramo es un enlace simbólico, L-8a); el resto sí se copió"
        ),
    )
    site_generated: bool = Field(
        default=False,
        validation_alias=AliasChoices("site_generated", "mkdocs_generated"),
        description="Si `SiteGenerator.generate()` escribió la configuración del sitio (`zensical.toml` + `index.md`) para esta versión del contexto",
    )
    site_built: bool = Field(
        default=False,
        validation_alias=AliasChoices("site_built", "mkdocs_site_built"),
        description="Si `zensical build` terminó con éxito sobre la configuración generada (sitio navegable en `site/`)",
    )
    taxonomy_manifest_used: bool = Field(
        default=False,
        description=(
            "Si esta construcción usó un manifiesto de taxonomía (`taxonomy_manifest.md`, "
            "clasificación de 2 ejes: dominio + tipo de material) en vez de `candidate_domains`/"
            "descubrimiento (1 eje) — determina si `Reorganizer`/`SiteGenerator` agrupan también "
            "por `DomainDocument.material_type`"
        ),
    )
    taxonomy_template_name: str | None = Field(
        default=None,
        description=(
            "Nombre de la plantilla de taxonomía compartida (`TaxonomyTemplateRegistry`) usada en "
            "esta construcción, o `None` si se usó un `taxonomy_manifest.md` local, o ningún "
            "manifiesto — solo informativo (no afecta la reconstrucción, que exige repetir la "
            "elección en cada `POST`, igual que `candidate_domains`)"
        ),
    )
    ai_stats: AiStats = Field(default_factory=AiStats, description="Qué hizo la IA en esta construcción (2.0.0): alcance, recuentos y tokens")
    decisions_applied: int = Field(default=0, description="Decisiones de personas aplicadas en esta construcción (2.0.0, F6)")
    stale_decisions: list[DecisionIssue] = Field(
        default_factory=list,
        description="Decisiones por revisar porque el original o el catálogo cambiaron; no se aplicaron, salvo los `exclude` (2.0.0, F6)",
    )
    orphan_decisions: list[DecisionIssue] = Field(
        default_factory=list, description="Decisiones de documentos que no están en esta construcción (2.0.0, F6)"
    )
    excluded_documents: list[str] = Field(default_factory=list, description="Originales que una persona sacó del contexto (`exclude`, 2.0.0 F6)")
    versions_mode: VersionsMode = Field(default="all", description="Qué se hizo con las versiones de un documento (2.0.0, F5)")
    versions_across_extensions: bool = Field(
        default=False, description="Si las versiones se agruparon también entre formatos (`version_across_extensions`, 2.5.0)"
    )
    version_groups: list[DocumentVersionGroup] = Field(
        default_factory=list, description="Grupos de versiones detectados (con `versions` `mark` o `current_only`, 2.0.0 F5)"
    )
    superseded_documents: list[str] = Field(
        default_factory=list, description='Versiones antiguas que no entraron en el contexto (`versions="current_only"`)'
    )
    ai_provenance: list[PromptProvenance] = Field(
        default_factory=list, description="Prompt y modelo de cada tarea de IA que llegó a enviar algo (2.0.0, G1)"
    )
    ai_redact_credentials: bool = Field(
        default=False,
        description=(
            "Si el texto enviado a la IA se redactó antes (`AiSettings.redact_credentials`; en 1.7, `ContextBuilder(ai_redact_credentials=True)`). `False` en "
            "contextos anteriores a la 1.7.0"
        ),
    )
    credential_findings: list[DocumentCredentialFindings] = Field(
        default_factory=list,
        description=(
            "Documentos enviados a la IA en los que se redactaron credenciales, con el recuento por regla y nunca el "
            "valor (1.7.0). Vacío sin IA o con la redacción desactivada"
        ),
    )
    created_at: str = Field(
        ...,
        description=(
            "Timestamp ISO 8601 de creación del contexto. `ContextBuilder` lo conserva al reconstruir desde 1.6.0 (antes "
            "era la hora de cada construcción); vuelve a empezar si el contexto se borra o el anterior no se puede leer"
        ),
    )
    updated_at: str = Field(..., description="Timestamp ISO 8601 de la última reconstrucción del contexto")

    @field_validator("output_folder_name")
    @classmethod
    def _validate_output_folder_name(cls, value: str) -> str:
        """L-8f (G32): mismo criterio que `validate_output_folder_name`; un `context.json` manipulado ("..", una ruta
        absoluta, un nombre reservado) no se carga en vez de usarse para copiar y borrar."""
        from doc_organize.core.exceptions import InvalidPathError
        from doc_organize.core.output_folder import validate_output_folder_name

        try:
            return validate_output_folder_name(value)
        except InvalidPathError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="before")
    @classmethod
    def _migrate_v1_ai_fields(cls, data: Any) -> Any:
        """Los recuentos de IA de 1.x (`ai_documents_*`, `ai_enrichment_*`...) pasan a `ai_stats` (2.0.0)."""
        if not isinstance(data, dict) or "ai_stats" in data:
            return data
        data = dict(data)
        legacy = {key: data.pop(key) for key in list(data) if key in _LEGACY_AI_FIELDS}
        if legacy:
            data["ai_stats"] = {
                "scope": "unclassified" if legacy.get("ai_classification_enabled") else "off",
                "enrich": bool(legacy.get("ai_enrichment_enabled")),
                "classification": {
                    "sent": legacy.get("ai_documents_sent") or 0,
                    "assigned": legacy.get("ai_documents_classified") or 0,
                    "failed": legacy.get("ai_documents_failed") or 0,
                    "stopped": legacy.get("ai_classification_stopped"),
                },
                "enrichment": {
                    "sent": legacy.get("ai_enrichment_sent") or 0,
                    "assigned": legacy.get("ai_enrichment_applied") or 0,
                    "failed": legacy.get("ai_enrichment_failed") or 0,
                    "stopped": legacy.get("ai_enrichment_stopped"),
                },
            }
            # El modelo de cada fase, con el prompt marcado como de 1.x (no se guardaba cuál).
            data.setdefault(
                "ai_provenance",
                [
                    {"task": task, "prompt_id": "1.x", "version": "1.x", "source": "builtin", "sha256": "", "model": legacy[key]}
                    for task, key in (("classify", "ai_classification_model"), ("enrich", "ai_enrichment_model"))
                    if legacy.get(key)
                ],
            )
        return data

    def model_for_task(self, task: AiTask) -> str | None:
        """Modelo con el que se hizo `task` en esta construcción (de `ai_provenance`), o `None`."""
        return next((item.model for item in self.ai_provenance if item.task == task), None)

    @model_validator(mode="after")
    def _migrate_v1(self) -> Context:
        """Un contexto de 1.x (o creado a mano sin `schema_version`) pasa a 2: ejes y clasificación desde sus campos."""
        if self.schema_version >= CONTEXT_SCHEMA_VERSION:
            return self
        _migrate_context_v1(self)
        self.schema_version = CONTEXT_SCHEMA_VERSION
        return self


#: Campos de IA de un `context.json` de 1.x que pasan a `Context.ai_stats`.
_LEGACY_AI_FIELDS = frozenset(
    {
        "ai_classification_enabled",
        "ai_classification_model",
        "ai_enrichment_model",
        "ai_classification_stopped",
        "ai_documents_sent",
        "ai_documents_classified",
        "ai_documents_failed",
        "ai_enrichment_enabled",
        "ai_enrichment_stopped",
        "ai_enrichment_sent",
        "ai_enrichment_applied",
        "ai_enrichment_failed",
    }
)
#: Versión de `context.json` que escribe esta versión de doc_organize.
CONTEXT_SCHEMA_VERSION: Final = 2
#: Claves de los ejes organizadores de un contexto de 1.x (y del modo sin manifiesto).
LEGACY_FOLDER_AXIS_KEY: Final = "domains"
LEGACY_SUBFOLDER_AXIS_KEY: Final = "material_types"


def _migrate_context_v1(context: Context) -> None:
    """Rellena `taxonomy_axes` y la clasificación de los ejes organizadores de un contexto de 1.x.

    De quién vino cada eje solo se sabe a medias en 1.x (`classified_by` era del documento): el dominio es de la IA si
    ella lo propuso y las reglas no lo habían decidido; el tipo de material, si la IA intervino y el dominio no era
    suyo. Es una aproximación, solo para contextos antiguos.
    """
    folder_entries = [
        TaxonomyEntry(slug=domain.slug, name=domain.name, description=domain.description)
        for domain in context.domains
        if domain.slug != UNCLASSIFIED_SLUG
    ]
    material_names: dict[str, str] = {}
    for domain in context.domains:
        for document in domain.documents:
            if document.material_type and document.material_type != UNCLASSIFIED_SLUG:
                material_names.setdefault(document.material_type, document.material_type_name or document.material_type.replace("-", " ").title())
    if not context.taxonomy_axes and folder_entries:
        axes = [TaxonomyAxis(key=LEGACY_FOLDER_AXIS_KEY, name="Dominios", organizes="folder", entries=folder_entries)]
        if context.taxonomy_manifest_used and material_names:
            entries = [TaxonomyEntry(slug=slug, name=name) for slug, name in material_names.items()]
            axes.append(TaxonomyAxis(key=LEGACY_SUBFOLDER_AXIS_KEY, name="Tipos de material", organizes="subfolder", entries=entries))
        context.taxonomy_axes = axes
    threshold = context.ai_fallback_threshold
    for domain in context.domains:
        for document in domain.documents:
            if document.classification.axes:
                continue
            folder_by_ai = (
                document.classified_by == "ai"
                and document.ai_domain == domain.slug
                and (document.rules_domain != domain.slug or (document.rules_confidence or 0.0) < threshold)
            )
            axes_values: dict[str, list[AxisValue]] = {LEGACY_FOLDER_AXIS_KEY: []}
            if domain.slug != UNCLASSIFIED_SLUG:
                axes_values[LEGACY_FOLDER_AXIS_KEY] = [
                    AxisValue(slug=domain.slug, name=domain.name, confidence=document.confidence, classified_by="ai" if folder_by_ai else "rules")
                ]
            if context.taxonomy_manifest_used:
                material = document.material_type
                axes_values[LEGACY_SUBFOLDER_AXIS_KEY] = (
                    [
                        AxisValue(
                            slug=material,
                            name=material_names.get(material, material),
                            confidence=document.material_type_confidence if document.material_type_confidence is not None else document.confidence,
                            classified_by="ai" if document.classified_by == "ai" and not folder_by_ai else "rules",
                        )
                    ]
                    if material and material != UNCLASSIFIED_SLUG
                    else []
                )
            document.classification = DocumentClassification(axes=axes_values)


ContextChangeKind = Literal["added", "removed", "reclassified", "superseded", "excluded"]
"""Tipo de cambio de un documento entre dos construcciones del contexto (`ContextChange.change`, 1.5.0). Desde 2.0.0, un
documento que sale porque hay una versión más nueva es `superseded` y uno que excluyó una persona, `excluded` (no
`removed`)."""


class ContextChange(BaseModel):
    """Un documento que entró, salió o cambió de sitio entre la construcción anterior del contexto y esta (1.5.0).

    `domain`/`material_type` en `None` significa «sin clasificar» (o sin manifiesto, para el tipo de material). Un
    documento que pasa de clasificado a sin clasificar, o al revés, es `reclassified`; `added`/`removed` es que no
    estaba o que ya no está en ninguno de los dos.
    """

    source_path: str = Field(..., description="Ruta del documento original")
    change: ContextChangeKind = Field(..., description="`added`, `removed`, `reclassified`, `superseded` o `excluded`")
    previous_domain: str | None = Field(default=None, description="Dominio en la construcción anterior; None si sin clasificar o `added`")
    domain: str | None = Field(default=None, description="Dominio en esta construcción; None si sin clasificar o `removed`")
    previous_material_type: str | None = Field(default=None, description="Tipo de material en la construcción anterior")
    material_type: str | None = Field(default=None, description="Tipo de material en esta construcción")
    classified_by: str | None = Field(default=None, description="'rules' o 'ai' en esta construcción; None si no quedó clasificado")


class ContextBuildRecord(BaseModel):
    """Una construcción del contexto en el histórico `CONTEXT_HISTORY.jsonl` (1.5.0).

    Escrito por `ContextBuilder.build()` tras persistir el contexto; leído con
    `context.context_history.list_context_builds` y exportado con `export.write_context_history_xlsx`.
    """

    built_at: str = Field(..., description="Timestamp ISO 8601 de la construcción (`Context.updated_at`)")
    previous_built_at: str | None = Field(
        default=None,
        description=(
            "`updated_at` de la construcción con la que se compara; None si es la primera o la anterior no se pudo "
            "leer (entonces todos los documentos cuentan como `added`)"
        ),
    )
    project_name: str = Field(..., description="Proyecto del contexto")
    built_with_version: str | None = Field(default=None, description="Versión de doc_organize que construyó el contexto")
    taxonomy_manifest_used: bool = Field(default=False, description="Si se clasificó con manifiesto de taxonomía")
    ai_classification_model: str | None = Field(default=None, description="Modelo con el que se ejecutó la Sub-fase B, si se ejecutó")
    ai_enrichment_model: str | None = Field(default=None, description="Modelo con el que se ejecutó el enriquecimiento, si se ejecutó")
    classified: int = Field(..., ge=0, description="Documentos clasificados en algún dominio")
    unclassified: int = Field(..., ge=0, description="Documentos sin clasificar")
    changes: list[ContextChange] = Field(default_factory=list, description="Documentos que entraron, salieron o cambiaron de sitio")


Context.model_rebuild()  # `taxonomy_axes` y `ai_provenance` usan modelos definidos después
