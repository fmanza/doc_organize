"""Ajustes y resultados de las tareas de IA."""

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from doc_organize.core.models._descriptions import (
    _HTTP_MAX_RETRY_WAIT_DESC,
    _HTTP_RATE_LIMIT_RETRIES_DESC,
    _HTTP_RETRIES_DESC,
    _HTTP_RETRY_BACKOFF_DESC,
)
from doc_organize.core.models.taxonomy import ProjectProfile, TaxonomyAxis, TaxonomyEntry, TaxonomyManifest

AiTask = Literal["classify", "enrich", "taxonomy_design", "agent", "embed", "dedup", "answer"]
"""Tareas del cliente único de IA (2.0.0, G1): clasificar ejes, enriquecer, diseñar la taxonomía, agentes, embeddings del
contexto, (2.2.0) embeddings de la búsqueda de duplicados por contenido y (2.16.0) respuestas fundamentadas a preguntas
sobre los documentos (`answer`, el chat de doc_organize_web), cada una con su propio modelo y clave."""

AI_TASKS: Final[tuple[AiTask, ...]] = ("classify", "enrich", "taxonomy_design", "agent", "embed", "dedup", "answer")

#: Tareas que piden vectores a `/embeddings` (no `/chat/completions`).
EMBEDDING_TASKS: Final[frozenset[AiTask]] = frozenset({"embed", "dedup"})


#: Tope de tokens de la respuesta de cada tarea si no se configura otro (`TaskSettings.max_tokens`). Holgado para la
#: respuesta normal (en CALIDAD_VD, `classify` da ~350 de mediana) y suficiente para cortar las que se desbocan.
#: `answer` (2.16.0): una cita de 300 caracteres son ~75-90 tokens; 2048 da para unas 8 afirmaciones con dos citas cada
#: una sin reservar media ventana de un modelo de 8k (como haría 4096); quien necesite más lo sube con `max_tokens`.
DEFAULT_MAX_TOKENS: dict[str, int] = {"classify": 1024, "enrich": 512, "taxonomy_design": 4096, "agent": 4096, "answer": 2048}


def default_model_alias(task: AiTask) -> str:
    """El alias del modelo de `task` en el LiteLLM Proxy si no se configura otro: `doc-organize-<tarea>` (recomendado,
    no obligatorio: U10).

    Example:
        >>> default_model_alias("taxonomy_design")
        'doc-organize-taxonomy-design'
        >>> default_model_alias("answer")
        'doc-organize-answer'
    """
    return f"doc-organize-{task.replace('_', '-')}"


class TaskSettings(BaseModel):
    """Modelo y, si se quiere, clave propia de una tarea de IA (2.0.0, G1; claves por tarea opcionales, D12).

    Attributes:
        model (str): Alias del modelo en el LiteLLM Proxy (o el nombre real del modelo: los alias se recomiendan, no se
            exigen, U10).
        virtual_key (str | None): Clave propia de la tarea (presupuesto y límites aparte en el proxy); `None` = la de
            `AiSettings`.
        max_tokens (int | None): Tope de tokens de la respuesta; `None` = el de la tarea (`DEFAULT_MAX_TOKENS`). Corta
            las respuestas que se desbocan (una respuesta cortada no pasa la validación y cuenta como fallo).
        timeout_s (float | None): Timeout de cada llamada de la tarea; `None` = el de `AiSettings` (un borrador de
            taxonomía o un agente con un modelo local tardan más que una clasificación).
        retries (int | None): Reintentos de transporte de la tarea; `None` = los de `AiSettings`.
        max_documents (int | None): Documentos como mucho por construcción en la fase de la tarea (`classify`,
            `enrich`); se combina con `ContextBuilder.build(ai_max_documents=)` (manda el menor). `None` = sin tope
            propio.
    """

    model_config = ConfigDict(frozen=True)

    model: str = Field(..., min_length=1, description="Alias del modelo en el proxy para esta tarea")
    virtual_key: str | None = Field(default=None, repr=False, description="Clave propia de la tarea; None = la general")
    max_tokens: int | None = Field(default=None, gt=0, description="Tope de tokens de la respuesta; None = el de la tarea")
    timeout_s: float | None = Field(default=None, gt=0, description="Timeout de la tarea, en segundos; None = el general")
    retries: int | None = Field(default=None, ge=0, description="Reintentos de transporte de la tarea; None = los generales")
    max_documents: int | None = Field(default=None, ge=0, description="Documentos como mucho en la fase de la tarea; None = sin tope propio")


class PromptProvenance(BaseModel):
    """Con qué prompt y qué modelo se hizo una tarea de IA en una construcción (2.0.0, G1; `Context.ai_provenance`).

    Attributes:
        task (AiTask): Tarea.
        prompt_id (str): `id` del prompt.
        version (str): `version` del prompt.
        source (str): `builtin` (empaquetado) o `project` (`<raíz>/.doc_organize/prompts/`).
        sha256 (str): Huella del texto del prompt: distingue dos prompts de proyecto con el mismo `id` y `version`.
        model (str): Modelo usado.
    """

    task: AiTask
    prompt_id: str
    version: str
    source: Literal["builtin", "project"]
    sha256: str
    model: str


class AiSettings(BaseModel):
    """Configuración del cliente único de IA (`LlmClient`, 2.0.0): un proxy, una clave y un modelo por tarea.

    Sustituye a las cuatro `LiteLLM*Config` de 1.x (clasificación, clasificación por manifiesto, enriquecimiento y
    borrador). Una tarea sin entrada en `tasks` usa el alias recomendado `doc-organize-<tarea>`.

    Attributes:
        base_url (str): URL del LiteLLM Proxy.
        virtual_key (str): Clave general (las tareas pueden tener la suya).
        tasks (dict[AiTask, TaskSettings]): Modelo (y clave) por tarea.
        timeout_s (float): Timeout de cada llamada; un modelo local en frío puede tardar (M0: 47 s).
        retries, retry_backoff_s, rate_limit_retries, max_retry_wait_s: Reintentos (ver `AiHttpClientBase`).
        redact_credentials (bool): Redactar credenciales de todo lo que sale (D7); por defecto activado.
        tags (list[str]): Etiquetas para el proxy (`metadata.tags`), además de `doc_organize` y `task:<tarea>`.

    Example:
        >>> settings = AiSettings(base_url="http://localhost:4000", virtual_key="sk-x", tasks={"classify": TaskSettings(model="qwen")})
        >>> settings.model_for("classify"), settings.model_for("enrich")
        ('qwen', 'doc-organize-enrich')
    """

    model_config = ConfigDict(frozen=True)

    base_url: str = Field(..., min_length=1, description="URL del LiteLLM Proxy")
    virtual_key: str = Field(..., min_length=1, repr=False, description="Clave general del proxy")
    tasks: dict[AiTask, TaskSettings] = Field(default_factory=dict, description="Modelo y clave por tarea")
    timeout_s: float = Field(default=120.0, gt=0, description="Timeout de cada llamada, en segundos")
    retries: int = Field(default=0, ge=0, description=_HTTP_RETRIES_DESC)
    retry_backoff_s: float = Field(default=0.5, ge=0.0, description=_HTTP_RETRY_BACKOFF_DESC)
    rate_limit_retries: int = Field(default=3, ge=0, description=_HTTP_RATE_LIMIT_RETRIES_DESC)
    max_retry_wait_s: float = Field(default=60.0, ge=0.0, description=_HTTP_MAX_RETRY_WAIT_DESC)
    redact_credentials: bool = Field(default=True, description="Redactar credenciales de todo lo que sale hacia la IA (D7)")
    tags: list[str] = Field(default_factory=list, description="Etiquetas para el proxy (`metadata.tags`)")

    def model_for(self, task: AiTask) -> str:
        """El modelo de `task`: el configurado o el alias recomendado (`default_model_alias`)."""
        configured = self.tasks.get(task)
        return configured.model if configured is not None else default_model_alias(task)

    def timeout_for(self, task: AiTask) -> float:
        """El timeout de `task`: el suyo o el general."""
        configured = self.tasks.get(task)
        return configured.timeout_s if configured is not None and configured.timeout_s is not None else self.timeout_s

    def retries_for(self, task: AiTask) -> int:
        """Los reintentos de transporte de `task`: los suyos o los generales."""
        configured = self.tasks.get(task)
        return configured.retries if configured is not None and configured.retries is not None else self.retries

    def max_documents_for(self, task: AiTask) -> int | None:
        """El tope de documentos propio de la fase de `task`, o `None`."""
        configured = self.tasks.get(task)
        return configured.max_documents if configured is not None else None

    def key_for(self, task: AiTask) -> str:
        """La clave de `task`: la suya si la tiene, si no la general."""
        configured = self.tasks.get(task)
        return configured.virtual_key if configured is not None and configured.virtual_key else self.virtual_key

    def max_tokens_for(self, task: AiTask) -> int | None:
        """El tope de tokens de la respuesta de `task`: el configurado o el de la tarea (`DEFAULT_MAX_TOKENS`).

        Example:
            >>> AiSettings(base_url="http://proxy", virtual_key="sk").max_tokens_for("classify")
            1024
        """
        configured = self.tasks.get(task)
        if configured is not None and configured.max_tokens is not None:
            return configured.max_tokens
        return DEFAULT_MAX_TOKENS.get(task)


class TaxonomyManifestDraftResult(BaseModel):
    """Resultado de pedir a la IA un borrador de manifiesto de taxonomía (dominios + tipos de
    material) a partir de una muestra de documentos ya convertidos (`doc_organize.ai.draft_taxonomy`).

    A diferencia de la clasificación (`classify_document`, elige DENTRO de un catálogo ya
    confirmado), aquí el catálogo mismo es la propuesta — nunca se aplica directamente, el
    usuario lo revisa/edita antes de guardarlo como `taxonomy_manifest.md`.
    """

    domains: list[TaxonomyEntry] = Field(..., min_length=1, description="Catálogo de dominios propuesto por la IA")
    material_types: list[TaxonomyEntry] = Field(..., min_length=1, description="Catálogo de tipos de material propuesto por la IA")
    profile: ProjectProfile | None = Field(default=None, description="Perfil inicial del proyecto propuesto por la IA (2.0.0)")
    reasoning: str | None = Field(default=None, description="Justificación breve devuelta por el modelo, si la reporta")

    def to_manifest(self) -> TaxonomyManifest:
        """El borrador como manifiesto v2: eje `domains` (carpeta), eje `material_types` (subcarpeta) y su perfil.

        Example:
            >>> draft = TaxonomyManifestDraftResult(
            ...     domains=[TaxonomyEntry(slug="calidad", name="Calidad")],
            ...     material_types=[TaxonomyEntry(slug="procedimiento", name="Procedimiento")],
            ... )
            >>> tuple(axis.key for axis in draft.to_manifest().axes)
            ('domains', 'material_types')
        """
        return TaxonomyManifest(
            axes=[
                TaxonomyAxis(key="domains", name="Dominios", organizes="folder", entries=self.domains),
                TaxonomyAxis(key="material_types", name="Tipos de material", organizes="subfolder", entries=self.material_types),
            ],
            profile=self.profile,
        )


class DocumentEnrichmentResult(BaseModel):
    """Descripción y palabras clave que propone la IA para un documento (`doc_organize.ai.enrich_document`).

    Ya saneadas por el cliente: una línea, longitud acotada y sin repetidos; `None`/lista vacía si el modelo no dio
    un valor utilizable.
    """

    description: str | None = Field(default=None, description="Descripción de 1-2 frases, o `None`")
    keywords: list[str] = Field(default_factory=list, description="Palabras clave, o lista vacía")
