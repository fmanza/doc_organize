"""Monitorización de uso/coste de IA multi-fuente y cliente único de IA (2.0.0): configuración, prompts y servicios."""

from doc_organize.ai.agents import AgentLimits, AgentRun, AgentRunner, AgentTool
from doc_organize.ai.cache import AiResultCache, prune_ai_cache
from doc_organize.ai.embeddings import EmbeddingIndex
from doc_organize.ai.grounding import Citation, CitationReport, Claim, GroundedAnswer, SourcePassage, validate_citations
from doc_organize.ai.litellm_usage_client import LiteLLMUsageClient, litellm_usage_config_from_env
from doc_organize.ai.llm_client import (
    EmbeddingResult,
    LlmClient,
    LlmJsonEnd,
    LlmJsonStreamEvent,
    LlmResult,
    LlmStreamEnd,
    LlmStreamEvent,
    LlmTextDelta,
    LlmUsage,
    ModelInfo,
    TokenCount,
)
from doc_organize.ai.partial_json import parse_partial_json
from doc_organize.ai.prompts import PromptRegistry, PromptTemplate
from doc_organize.ai.services import (
    AxisAnswer,
    AxisRequest,
    ClassificationAnswer,
    SampledDocument,
    classify_document,
    draft_taxonomy,
    enrich_document,
)
from doc_organize.ai.settings import legacy_variables, settings_from_env
from doc_organize.ai.usage_source import UsageSource

__all__ = [
    "AgentLimits",
    "AgentRun",
    "AgentRunner",
    "AgentTool",
    "AiResultCache",
    "AxisAnswer",
    "AxisRequest",
    "Citation",
    "CitationReport",
    "Claim",
    "ClassificationAnswer",
    "EmbeddingIndex",
    "EmbeddingResult",
    "GroundedAnswer",
    "LiteLLMUsageClient",
    "LlmClient",
    "LlmJsonEnd",
    "LlmJsonStreamEvent",
    "LlmResult",
    "LlmStreamEnd",
    "LlmStreamEvent",
    "LlmTextDelta",
    "LlmUsage",
    "ModelInfo",
    "PromptRegistry",
    "PromptTemplate",
    "SampledDocument",
    "SourcePassage",
    "TokenCount",
    "UsageSource",
    "classify_document",
    "draft_taxonomy",
    "enrich_document",
    "legacy_variables",
    "litellm_usage_config_from_env",
    "parse_partial_json",
    "prune_ai_cache",
    "settings_from_env",
    "validate_citations",
]
