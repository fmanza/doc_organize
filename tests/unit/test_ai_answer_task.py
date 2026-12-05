"""Tarea `answer` (2.16.0, L-20, G63) y capacidades del modelo (`LlmClient.model_info`, L-22, G65)."""

import httpx
import pytest

from doc_organize.ai import LlmClient, PromptRegistry, settings_from_env
from doc_organize.core.exceptions import AiAuthError, AiConfigurationError, AiError, AiResponseError
from doc_organize.core.models import AI_TASKS, DEFAULT_MAX_TOKENS, AiSettings, TaskSettings, default_model_alias

SECRET = "sk-answer-Xq7#9931"

# --- L-20: la tarea ---------------------------------------------------------------------------------------------------


def test_answer_is_a_task_with_its_own_alias_and_max_tokens() -> None:
    settings = AiSettings(base_url="https://proxy.test", virtual_key="sk-general")

    assert "answer" in AI_TASKS
    assert default_model_alias("answer") == "doc-organize-answer"
    assert DEFAULT_MAX_TOKENS["answer"] == 2048
    assert (settings.model_for("answer"), settings.max_tokens_for("answer"), settings.key_for("answer")) == (
        "doc-organize-answer",
        2048,
        "sk-general",
    )


def test_answer_has_its_own_model_key_max_tokens_and_timeout_not_agent() -> None:
    settings = AiSettings(
        base_url="https://proxy.test",
        virtual_key="sk-general",
        timeout_s=60,
        tasks={
            "agent": TaskSettings(model="agente", virtual_key="sk-agent", max_tokens=8000, timeout_s=300),
            "answer": TaskSettings(model="respuestas", virtual_key=SECRET, max_tokens=3000, timeout_s=90),
        },
    )

    assert (settings.model_for("answer"), settings.key_for("answer"), settings.max_tokens_for("answer"), settings.timeout_for("answer")) == (
        "respuestas",
        SECRET,
        3000,
        90,
    )
    assert SECRET not in repr(settings)


def test_settings_from_env_reads_the_answer_model_and_key() -> None:
    settings = settings_from_env(
        {
            "DOC_ORGANIZE_LITELLM_BASE_URL": "https://proxy.test",
            "DOC_ORGANIZE_LITELLM_VIRTUAL_KEY": "sk-general",
            "DOC_ORGANIZE_LITELLM_MODEL_ANSWER": "qwen-respuestas",
            "DOC_ORGANIZE_LITELLM_VIRTUAL_KEY_ANSWER": SECRET,
        }
    )

    assert settings is not None
    assert (settings.model_for("answer"), settings.key_for("answer"), settings.model_for("agent")) == (
        "qwen-respuestas",
        SECRET,
        "doc-organize-agent",
    )


def test_settings_saved_without_answer_use_the_default_alias() -> None:
    saved = {"base_url": "https://proxy.test", "virtual_key": "sk", "tasks": {"classify": {"model": "qwen"}}}

    assert AiSettings.model_validate(saved).model_for("answer") == "doc-organize-answer"


def test_answer_has_no_builtin_prompt_and_says_so() -> None:
    with pytest.raises(AiConfigurationError, match="no trae prompt empaquetado"):
        PromptRegistry().get("answer")


def test_a_project_prompt_for_answer_is_used(tmp_path) -> None:
    prompts = tmp_path / ".doc_organize" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "answer.md").write_text("---\nid: answer\nversion: 1\n---\n## system\nResponde con citas.\n## user\n$question\n", encoding="utf-8")

    template = PromptRegistry(tmp_path).get("answer")

    assert (template.source, template.render(question="¿Plazo?")[1]["content"]) == ("project", "¿Plazo?")


def test_diagnostics_checks_answer_only_when_configured(monkeypatch) -> None:
    from doc_organize import diagnostics

    monkeypatch.setenv("DOC_ORGANIZE_LITELLM_BASE_URL", "https://proxy.test")
    monkeypatch.setenv("DOC_ORGANIZE_LITELLM_VIRTUAL_KEY", "sk-general")
    assert "answer" not in [endpoint.name for endpoint in diagnostics._endpoints_from_env()]

    monkeypatch.setenv("DOC_ORGANIZE_LITELLM_MODEL_ANSWER", "qwen-respuestas")
    endpoint = next(endpoint for endpoint in diagnostics._endpoints_from_env() if endpoint.name == "answer")
    assert (endpoint.model, endpoint.kind) == ("qwen-respuestas", "chat")


# --- L-22: model_info -------------------------------------------------------------------------------------------------


def _entry(name: str, **info: object) -> dict:
    return {"model_name": name, "litellm_params": {"model": "ollama/qwen2.5"}, "model_info": info}


class _Proxy:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


async def _info(response: httpx.Response, **settings: object):
    proxy = _Proxy(response)
    base = {"base_url": "https://proxy.test", "virtual_key": "sk-general", "rate_limit_retries": 0}
    async with LlmClient(AiSettings(**(base | settings)), transport=httpx.MockTransport(proxy)) as client:  # type: ignore[arg-type]
        return await client.model_info("answer"), proxy


@pytest.mark.asyncio
async def test_model_info_reads_the_configured_alias_with_the_task_key_in_the_header() -> None:
    data = {
        "data": [
            _entry("doc-organize-classify", max_input_tokens=8192),
            _entry(
                "respuestas",
                max_input_tokens=32768,
                max_output_tokens=8192,
                supports_function_calling=True,
                supports_response_schema=False,
                max_tokens=1,
            ),
        ]
    }

    info, proxy = await _info(httpx.Response(200, json=data), tasks={"answer": TaskSettings(model="respuestas", virtual_key=SECRET)})

    request = proxy.requests[0]
    assert (request.method, request.url.path, request.url.query) == ("GET", "/model/info", b"")
    assert request.headers["Authorization"] == f"Bearer {SECRET}"
    assert SECRET not in str(request.url)
    assert (info.task, info.model, info.deployments, info.found) == ("answer", "respuestas", 1, True)
    assert (info.max_input_tokens, info.max_output_tokens, info.supports_function_calling, info.supports_response_schema) == (
        32768,
        8192,
        True,
        False,
    )


@pytest.mark.asyncio
async def test_model_info_fields_are_none_when_the_proxy_does_not_say_them() -> None:
    data = {"data": [_entry("doc-organize-answer", max_input_tokens=None, max_output_tokens="mucho", supports_function_calling=1)]}

    info, _ = await _info(httpx.Response(200, json=data))

    assert info.found
    assert (info.max_input_tokens, info.max_output_tokens, info.supports_function_calling, info.supports_response_schema) == (None, None, None, None)


@pytest.mark.asyncio
async def test_model_info_not_listed_for_the_key() -> None:
    info, _ = await _info(httpx.Response(200, json={"data": [_entry("otro", max_input_tokens=8192)]}))

    assert (info.deployments, info.found, info.max_input_tokens) == (0, False, None)


@pytest.mark.asyncio
async def test_model_info_with_several_deployments_keeps_what_all_of_them_say() -> None:
    data = {
        "data": [
            _entry(
                "doc-organize-answer", max_input_tokens=128000, max_output_tokens=16384, supports_function_calling=True, supports_response_schema=True
            ),
            _entry("doc-organize-answer", max_input_tokens=32768, supports_function_calling=False, supports_response_schema=True),
        ]
    }

    info, _ = await _info(httpx.Response(200, json=data))

    assert info.deployments == 2
    assert (info.max_input_tokens, info.max_output_tokens, info.supports_function_calling, info.supports_response_schema) == (
        32768,
        None,
        False,
        True,
    )


@pytest.mark.asyncio
async def test_model_info_accepts_the_single_model_proxy_object() -> None:
    info, _ = await _info(httpx.Response(200, json={"data": _entry("doc-organize-answer", max_input_tokens=4096)}))

    assert info.max_input_tokens == 4096


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [{"data": "x"}, {"otra": []}, ["lista"]])
async def test_model_info_unexpected_payload_is_a_response_error(body: object) -> None:
    with pytest.raises(AiResponseError, match="data"):
        await _info(httpx.Response(200, json=body))


@pytest.mark.asyncio
async def test_model_info_non_json_is_a_response_error() -> None:
    with pytest.raises(AiResponseError, match="no es JSON"):
        await _info(httpx.Response(200, content=b"<html>"))


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "error"), [(401, AiAuthError), (403, AiAuthError), (404, AiError), (500, AiError)])
async def test_model_info_http_errors_do_not_leak_the_key(status: int, error: type[Exception]) -> None:
    with pytest.raises(error) as excinfo:
        await _info(httpx.Response(status, json={"error": "no"}), tasks={"answer": TaskSettings(model="respuestas", virtual_key=SECRET)})

    assert SECRET not in str(excinfo.value)
    assert "/model/info" in str(excinfo.value)
