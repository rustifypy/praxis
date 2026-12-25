"""Which keyword arguments each provider is built with — and that its class accepts them.

Building a chat model makes no request, so every provider is constructed for real here: a
misspelt field fails in this file rather than at the first turn against a live source.
"""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from praxis.core import llm, preferences
from praxis.core.config import settings


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    for name, value in {
        "azure_openai_endpoint": "https://example.openai.azure.com",
        "azure_openai_api_version": "2025-04-01-preview",
        "azure_openai_api_key": "azure-key",
        "azure_openai_deployment": "",
        "openai_api_key": "openai-key",
        "openai_compatible_base_url": "http://localhost:8000/v1",
        "anthropic_api_key": "anthropic-key",
        "google_api_key": "google-key",
        "litellm_api_key": "",
        "litellm_api_base": "",
        "ollama_reasoning": False,
        "modelgen_model": "",
        "reasoning_effort": "medium",
        "reasoning_summary": "detailed",
    }.items():
        monkeypatch.setattr(settings, name, value)


def use(monkeypatch, spec: str, setting: str = "query_model"):
    monkeypatch.setattr(settings, setting, spec)


def test_an_azure_env_builds_the_responses_api_with_reasoning_summaries(monkeypatch):
    """The keyword arguments an Azure OpenAI model is built with."""
    kwargs = llm.PROVIDERS["azure_openai"][1](
        "gpt-5.1", preferences.options("azure_openai"), preferences.current()
    )
    assert kwargs == {
        "azure_endpoint": "https://example.openai.azure.com",
        "api_version": "2025-04-01-preview",
        "azure_deployment": "gpt-5.1",
        "api_key": "azure-key",
        "use_responses_api": True,
        "output_version": "responses/v1",
        "reasoning": {"effort": "medium", "summary": "detailed"},
    }
    use(monkeypatch, "azure_openai:gpt-5.1")
    model = llm.build_model()
    assert type(model).__name__ == "AzureChatOpenAI"
    assert model.deployment_name == "gpt-5.1"


def test_openai_uses_the_responses_api_for_its_reasoning_summaries(monkeypatch):
    use(monkeypatch, "openai:gpt-5.1")
    model = llm.build_model()
    assert type(model).__name__ == "ChatOpenAI"
    assert model.use_responses_api
    assert model.reasoning == {"effort": "medium", "summary": "detailed"}


def test_an_openai_compatible_server_is_the_openai_class_at_another_address(monkeypatch):
    use(monkeypatch, "openai_compatible:qwen3-32b")
    model = llm.build_model()
    assert type(model).__name__ == "ChatOpenAI"
    assert model.openai_api_base == "http://localhost:8000/v1"
    assert model.model_name == "qwen3-32b"
    # Chat completions only: these servers have no Responses API to ask for reasoning on.
    assert not model.use_responses_api and model.reasoning is None


def test_anthropic_is_asked_for_effort_not_a_token_budget(monkeypatch):
    """Current Claude models removed `budget_tokens`, so no budget can outgrow `max_tokens`."""
    use(monkeypatch, "anthropic:claude-opus-5-5")
    model = llm.build_model()
    assert type(model).__name__ == "ChatAnthropic"
    assert model.reasoning_effort == "medium"
    assert model.thinking is None
    assert model.anthropic_api_key.get_secret_value() == "anthropic-key"


def test_gemini_is_asked_to_show_its_thoughts(monkeypatch):
    use(monkeypatch, "google_genai:gemini-2.5-pro")
    model = llm.build_model()
    assert type(model).__name__ == "ChatGoogleGenerativeAI"
    assert model.include_thoughts is True
    assert model.google_api_key.get_secret_value() == "google-key"


def test_ollama_thinks_only_when_told_the_model_can(monkeypatch):
    use(monkeypatch, "ollama:qwen3:8b")
    model = llm.build_model()
    assert type(model).__name__ == "ChatOllama"
    # The model name keeps its own colon: only the first one separates the provider.
    assert model.model == "qwen3:8b"
    assert model.reasoning is None

    monkeypatch.setattr(settings, "ollama_reasoning", True)
    assert llm.build_model().reasoning is True


def test_litellm_carries_effort_in_its_request(monkeypatch):
    use(monkeypatch, "litellm:anthropic/claude-sonnet-5")
    monkeypatch.setattr(settings, "litellm_api_key", "litellm-key")
    model = llm.build_model()
    assert type(model).__name__ == "ChatLiteLLM"
    assert model.model == "anthropic/claude-sonnet-5"
    assert model.api_key == "litellm-key"
    assert model.model_kwargs == {"reasoning_effort": "medium"}


@pytest.mark.parametrize("prefix", sorted(llm.PROVIDERS))
def test_an_empty_effort_asks_no_provider_for_reasoning(monkeypatch, prefix):
    """A model that cannot reason refuses the parameter, so emptying the setting must remove it."""
    monkeypatch.setattr(settings, "reasoning_effort", "")
    kwargs = llm.PROVIDERS[prefix][1](
        "some-model", preferences.options(prefix), preferences.current()
    )
    assert not {"reasoning", "reasoning_effort", "include_thoughts", "model_kwargs"} & set(kwargs)


def test_model_generation_uses_the_query_model_unless_given_its_own(monkeypatch):
    use(monkeypatch, "azure_openai:gpt-5.1")
    assert llm.model_for("modelgen") == "azure_openai:gpt-5.1"

    use(monkeypatch, "openai:gpt-5-mini", "modelgen_model")
    assert llm.model_for("modelgen") == "openai:gpt-5-mini"
    assert llm.model_for("query") == "azure_openai:gpt-5.1"
    assert type(llm.build_model("modelgen")).__name__ == "ChatOpenAI"


def test_a_complete_configuration_has_no_problems(monkeypatch):
    use(monkeypatch, "anthropic:claude-opus-5-5")
    assert llm.problems() == []


def test_no_model_chosen_says_where_to_choose_one():
    assert llm.problems() == ["No language model is chosen yet. Choose one in Setup › Assistant."]
    with pytest.raises(llm.NotConfigured):
        llm.build_model()


def test_a_missing_key_names_the_provider_and_the_field(monkeypatch):
    use(monkeypatch, "anthropic:claude-opus-5-5", "modelgen_model")
    use(monkeypatch, "openai:gpt-5.1")
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    assert llm.problems() == ["Anthropic needs its api key."]


def test_a_missing_package_names_the_extra(monkeypatch):
    use(monkeypatch, "google_genai:gemini-2.5-pro")
    monkeypatch.setattr(llm, "find_spec", lambda name: None)
    assert llm.problems() == ["Gemini needs its package: install praxis[google]."]


def test_a_form_not_yet_saved_is_checked_as_typed(monkeypatch):
    """The test call's form: what was typed counts, and a field it leaves blank falls back to
    what is stored, then to the field's default."""
    monkeypatch.setattr(settings, "openai_api_key", None)
    assert llm.problems_of("openai:gpt-5.1", {"api_key": ""}) == ["OpenAI needs its api key."]
    assert llm.problems_of("openai:gpt-5.1", {"api_key": "typed"}) == []
    # Ollama's address has a default, so an empty form still names one.
    assert preferences.options("ollama", {})["base_url"] == "http://localhost:11434"


def test_a_model_without_a_provider_is_refused():
    with pytest.raises(ValueError, match="gpt-5.1 must start with a provider: openai:"):
        preferences.Preferences(query_model="gpt-5.1")


@pytest.mark.parametrize(
    ("spec", "tag"),
    [
        ("azure_openai:gpt-5.1", "openai"),
        ("openai:gpt-5.1", "openai"),
        ("openai_compatible:qwen3-32b", "openai"),
        ("anthropic:claude-opus-5-5", "anthropic"),
        ("google_genai:gemini-2.5-pro", "google_genai"),
        ("ollama:qwen3:8b", "ollama"),
        ("litellm:anthropic/claude-sonnet-5", "litellm"),
    ],
)
def test_the_provider_matches_the_tag_its_package_writes(monkeypatch, spec, tag):
    """The guard compares this against `response_metadata["model_provider"]` on a stored answer,
    so it must be the string each package writes there, not the prefix."""
    use(monkeypatch, spec)
    assert llm.provider_of() == tag


def test_a_thread_is_answered_by_its_last_answer():
    history = [
        HumanMessage("first"),
        AIMessage("a", response_metadata={"model_provider": "openai"}),
        HumanMessage("second"),
        AIMessage("b", response_metadata={"model_provider": "anthropic"}),
        HumanMessage("third"),
    ]
    assert llm.answered_by(history) == "anthropic"
    # Nothing to say whose it is: an empty thread, or an answer with no provider tag.
    assert llm.answered_by([HumanMessage("first")]) is None
    assert llm.answered_by([AIMessage("old")]) is None


def test_an_unreachable_model_is_named_with_its_cause(monkeypatch):
    import httpx
    from openai import APIConnectionError

    monkeypatch.setattr(settings, "query_model", "openai:gpt-5")
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    try:
        try:
            raise httpx.ConnectError("[Errno 8] nodename nor servname provided")
        except httpx.ConnectError as cause:
            raise APIConnectionError(request=request) from cause
    except APIConnectionError as exc:
        said = llm.failure(exc)
    assert said.startswith("Could not reach the model, openai:gpt-5 ([Errno 8] nodename")
    assert "Connection error." not in said


def test_any_other_failure_is_passed_through_as_it_is():
    assert llm.failure(ValueError("this chat was answered by anthropic")) == (
        "this chat was answered by anthropic"
    )
    assert llm.failure(RuntimeError()) == "RuntimeError"


def test_a_refusal_is_the_providers_own_sentence():
    """A wrong key comes back as a JSON body; the person needs the sentence inside it."""
    import httpx
    from openai import AuthenticationError

    response = httpx.Response(401, request=httpx.Request("POST", "https://api.openai.com/v1"))
    body = {"error": {"message": "Incorrect API key provided.", "code": "invalid_api_key"}}
    refused = AuthenticationError("Error code: 401 - {...}", response=response, body=body)
    assert (
        llm.failure(refused) == "The model refused the request (401): Incorrect API key provided."
    )
