"""Tests unitarios del protocolo UsageSource (fase 2 IA, conformidad estructural ISP)."""

from doc_organize.ai import LiteLLMUsageClient, UsageSource
from doc_organize.core.models import LiteLLMUsageConfig


def test_litellm_usage_client_satisfies_usage_source_protocol() -> None:
    client = LiteLLMUsageClient(LiteLLMUsageConfig(base_url="https://litellm.example.com", virtual_key="sk-test"))
    assert isinstance(client, UsageSource)
