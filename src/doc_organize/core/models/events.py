"""Eventos de progreso versionados (escaneo, deduplicación y contexto)."""

from typing import Any, Final, Literal

from pydantic import BaseModel, Field

from doc_organize.core.models.enums import ContextBuildEventType, ContextDeleteEventType, DedupEventType, ScanEventType

#: Versión del esquema de los eventos de progreso (L-6b). Sube cuando cambian los campos de `to_dict()` o el
#: significado de un tipo de evento; añadir un tipo de evento nuevo no la cambia.
EVENT_SCHEMA_VERSION: Final = 1


class VersionedEvent(BaseModel):
    """Base de los eventos de progreso con esquema versionado (L-6b, hueco G7 de doc_organize_web).

    `to_dict()` es la forma estable para serializar un evento (JSON, SSE, ficheros): `{"schema_version", "event",
    "data"}`, con `event` como su valor de texto y `data` en tipos JSON.

    Example:
        >>> ScanEvent(event=ScanEventType.STARTED).to_dict()
        {'schema_version': 1, 'event': 'started', 'data': {}}
    """

    schema_version: Literal[1] = Field(default=EVENT_SCHEMA_VERSION, description="Versión del esquema del evento")

    def to_dict(self) -> dict[str, Any]:
        """Representación estable y serializable en JSON."""
        dumped = self.model_dump(mode="json")
        return {"schema_version": dumped["schema_version"], "event": dumped["event"], "data": dumped["data"]}


class ScanEvent(VersionedEvent):
    """Un evento de progreso emitido por `ScanCommand.run_streaming()` (Fase D-2b, §2.7.3).

    Deliberadamente un payload `dict[str, Any]` laxo en vez de un modelo por tipo de
    evento: las formas difieren lo suficiente (contadores del resumen final frente a
    la ruta/éxito de un único fichero) como para que un tipado más estricto supusiera
    un modelo por `ScanEventType` con poco beneficio en esta etapa. Los consumidores
    (CLI, WebSocket) usan `event` para interpretar `data`.
    """

    event: ScanEventType = Field(..., description="Tipo de evento de progreso")
    data: dict[str, Any] = Field(default_factory=dict, description="Payload del evento; su forma depende de `event`")


class DedupEvent(VersionedEvent):
    """Un evento de progreso emitido por `ScanCommand.deduplicate_streaming()`.

    Mismo criterio que `ScanEvent`: payload `dict[str, Any]` laxo en vez de un
    modelo por tipo de evento.
    """

    event: DedupEventType = Field(..., description="Tipo de evento de progreso")
    data: dict[str, Any] = Field(default_factory=dict, description="Payload del evento; su forma depende de `event`")


class ContextBuildEvent(VersionedEvent):
    """Un evento de progreso emitido al construir un contexto.

    Mismo criterio que `ScanEvent`/`DedupEvent`: payload `dict[str, Any]` laxo.
    """

    event: ContextBuildEventType = Field(..., description="Tipo de evento de progreso")
    data: dict[str, Any] = Field(default_factory=dict, description="Payload del evento; su forma depende de `event`")


class ContextDeleteEvent(VersionedEvent):
    """Un evento de progreso emitido al eliminar un contexto.

    Mismo criterio que `ScanEvent`/`DedupEvent`: payload `dict[str, Any]` laxo.
    """

    event: ContextDeleteEventType = Field(..., description="Tipo de evento de progreso")
    data: dict[str, Any] = Field(default_factory=dict, description="Payload del evento; su forma depende de `event`")
