"""Consumo de IA: líneas, instantáneas y configuración de LiteLLM."""

from typing import Any

from pydantic import BaseModel, Field

from doc_organize.core.models._descriptions import (
    _HTTP_MAX_RETRY_WAIT_DESC,
    _HTTP_RATE_LIMIT_RETRIES_DESC,
    _HTTP_RETRIES_DESC,
    _HTTP_RETRY_BACKOFF_DESC,
    _HTTP_TIMEOUT_DESC,
)
from doc_organize.core.models.enums import UsageSourceName

# ===== Modelos de monitorización de uso/coste de IA (fase 2, `doc_organize.ai`) =====


class UsageLineItem(BaseModel):
    """Una línea de consumo dentro de un `UsageSnapshot`.

    Normaliza la respuesta de spend de un LiteLLM Proxy para listarla de forma
    uniforme, con independencia de la fuente (`UsageSnapshot.source`).
    """

    date: str = Field(..., description="Fecha (ISO 8601) de la línea de consumo")
    product: str = Field(..., description="Producto facturado, p.ej. 'litellm' (2.5.0)")
    sku: str | None = Field(default=None, description="SKU/identificador de tarifa, si la fuente lo reporta")
    quantity: float = Field(..., description="Cantidad consumida (tokens o requests, según `unit_type`)")
    unit_type: str = Field(..., description="Unidad de `quantity`, p.ej. 'tokens', 'requests', 'usd'")
    cost_usd: float | None = Field(default=None, description="Coste en USD, o `None` si la fuente no lo reporta")


class UsageSnapshot(BaseModel):
    """Resultado normalizado de consultar una fuente de uso/coste de IA (`doc_organize.ai`)."""

    source: UsageSourceName = Field(..., description="Fuente que produjo este snapshot")
    period_start: str = Field(..., description="Inicio del periodo consultado (ISO 8601, fecha)")
    period_end: str = Field(..., description="Fin del periodo consultado (ISO 8601, fecha)")
    items: list[UsageLineItem] = Field(default_factory=list, description="Líneas de consumo del periodo")
    raw: dict[str, Any] = Field(default_factory=dict, description="Payload original de la fuente, sin transformar, para depuración")


class LiteLLMUsageConfig(BaseModel):
    """Configuración de acceso a un LiteLLM Proxy externo para consultar spend/uso.

    Ningún campo se lee del entorno aquí (DIP: el llamador decide su origen) —
    usa `litellm_usage_config_from_env()` (`doc_organize.ai`) para resolver
    `DOC_ORGANIZE_LITELLM_BASE_URL`/`DOC_ORGANIZE_LITELLM_VIRTUAL_KEY` explícitamente.
    """

    base_url: str = Field(..., description="URL base del LiteLLM Proxy, p.ej. 'https://litellm.example.com'")
    virtual_key: str = Field(
        ...,
        repr=False,  # 2.4.2: fuera de logs y trazas, como en `AiSettings`; `model_dump()` la sigue incluyendo
        description="Virtual key del proxy: se usa como Bearer de autenticación y, por defecto, como key consultada en `get_usage()`",
    )
    timeout_s: float = Field(default=30.0, description=_HTTP_TIMEOUT_DESC)
    retries: int = Field(default=0, ge=0, description=_HTTP_RETRIES_DESC)
    retry_backoff_s: float = Field(default=0.5, ge=0.0, description=_HTTP_RETRY_BACKOFF_DESC)
    rate_limit_retries: int = Field(default=3, ge=0, description=_HTTP_RATE_LIMIT_RETRIES_DESC)
    max_retry_wait_s: float = Field(default=60.0, ge=0.0, description=_HTTP_MAX_RETRY_WAIT_DESC)
