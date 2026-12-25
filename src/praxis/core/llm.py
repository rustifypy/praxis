from importlib.util import find_spec

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage

from . import preferences
from .preferences import FORMS, Preferences

TEXT_TYPES = ("text", "output_text")
REASONING_TYPES = ("reasoning", "thinking")

# Which preference names the model for each role.
ROLES = {"query": "query_model", "modelgen": "modelgen_model"}


class NotConfigured(RuntimeError):
    """No model can be built from what is stored: worded for whoever opens Setup › Assistant."""


def _azure(name: str, o: dict, p: Preferences) -> dict:
    kwargs: dict = {
        "azure_endpoint": o["endpoint"],
        "api_version": o["api_version"],
        "azure_deployment": o["deployment"] or name,
    }
    if o["api_key"]:
        kwargs["api_key"] = o["api_key"]
    return kwargs | _responses(p)


def _openai(_name: str, o: dict, p: Preferences) -> dict:
    kwargs: dict = {"api_key": o["api_key"]}
    if o["base_url"]:
        kwargs["base_url"] = o["base_url"]
    return kwargs | _responses(p)


def _responses(p: Preferences) -> dict:
    # Reasoning summaries exist only on the Responses API, so OpenAI and Azure both use it.
    kwargs: dict = {"use_responses_api": True, "output_version": "responses/v1"}
    if p.reasoning_effort:
        kwargs["reasoning"] = {"effort": p.reasoning_effort, "summary": p.reasoning_summary}
    return kwargs


def _compatible(_name: str, o: dict, _p: Preferences) -> dict:
    # Chat completions and nothing else: these servers do not implement the Responses API, and
    # there is no common way to ask one for reasoning.
    return {"base_url": o["base_url"], "api_key": o["api_key"]}


def _anthropic(_name: str, o: dict, p: Preferences) -> dict:
    kwargs: dict = {"api_key": o["api_key"]}
    if p.reasoning_effort:
        # `effort` and not a `budget_tokens`: current Claude models removed the budget. On those,
        # the package turns on adaptive thinking with summarized reasoning by itself.
        kwargs["reasoning_effort"] = p.reasoning_effort
    return kwargs


def _gemini(_name: str, o: dict, p: Preferences) -> dict:
    kwargs: dict = {"api_key": o["api_key"]}
    if p.reasoning_effort:
        # Gemini sets its own thinking budget; this only asks to see the thoughts.
        kwargs["include_thoughts"] = True
    return kwargs


def _ollama(_name: str, o: dict, _p: Preferences) -> dict:
    kwargs: dict = {"base_url": o["base_url"]}
    if o["reasoning"]:
        kwargs["reasoning"] = True
    return kwargs


def _litellm(_name: str, o: dict, p: Preferences) -> dict:
    kwargs: dict = {}
    if o["api_key"]:
        kwargs["api_key"] = o["api_key"]
    if o["api_base"]:
        kwargs["api_base"] = o["api_base"]
    if p.reasoning_effort:
        kwargs["model_kwargs"] = {"reasoning_effort": p.reasoning_effort}
    return kwargs


# prefix → (`init_chat_model` provider, its keyword arguments, the package it imports, the extra
# that installs it). `openai_compatible` is ours, not LangChain's: it is the `openai` class
# pointed at another server. What each one's form holds is `preferences.FORMS`.
PROVIDERS = {
    "azure_openai": ("azure_openai", _azure, "langchain_openai", None),
    "openai": ("openai", _openai, "langchain_openai", None),
    "openai_compatible": ("openai", _compatible, "langchain_openai", None),
    "anthropic": ("anthropic", _anthropic, "langchain_anthropic", "anthropic"),
    "google_genai": ("google_genai", _gemini, "langchain_google_genai", "google"),
    "ollama": ("ollama", _ollama, "langchain_ollama", "ollama"),
    "litellm": ("litellm", _litellm, "langchain_litellm", "litellm"),
}


def model_for(role: str) -> str:
    chosen = preferences.current()
    return getattr(chosen, ROLES[role]) or chosen.query_model


def build(spec: str, options: dict, chosen: Preferences, **overrides) -> BaseChatModel:
    """A model from a form, saved or not — the test call builds one before anything is stored."""
    prefix, _, name = spec.partition(":")
    provider, kwargs, *_ = PROVIDERS[prefix]
    return init_chat_model(
        name, model_provider=provider, **{**kwargs(name, options, chosen), **overrides}
    )


def build_model(role: str = "query", **overrides) -> BaseChatModel:
    spec = model_for(role)
    if refused := problems_of(spec):
        raise NotConfigured(refused[0])
    return build(
        spec, preferences.options(spec.partition(":")[0]), preferences.current(), **overrides
    )


def installed(prefix: str) -> bool:
    return find_spec(PROVIDERS[prefix][2]) is not None


def problems_of(spec: str, typed: dict | None = None) -> list[str]:
    """Every reason a model cannot be built from `spec` and its provider's fields, worded for
    someone looking at the form. Before the first turn rather than at it, because a missing
    package or key otherwise surfaces as one failed chat after another."""
    if not spec:
        return ["No language model is chosen yet. Choose one in Setup › Assistant."]
    prefix = spec.partition(":")[0]
    if prefix not in PROVIDERS or ":" not in spec:
        return [f"{spec} must start with a provider: " + ", ".join(f"{p}:" for p in PROVIDERS)]
    form = FORMS[prefix]
    problems: list[str] = []
    if not installed(prefix):
        problems.append(f"{form.label} needs its package: install praxis[{PROVIDERS[prefix][3]}].")
    resolved = preferences.options(prefix, typed)
    problems += [
        f"{form.label} needs its {field.label.lower()}."
        for field in form.fields
        if field.required and not resolved[field.name]
    ]
    return problems


def problems() -> list[str]:
    """What stops either role's model from being built, each problem once."""
    found: list[str] = []
    for role in ROLES:
        found += [problem for problem in problems_of(model_for(role)) if problem not in found]
    return found


def provider_of(role: str = "query") -> str:
    """The `model_provider` the role's messages are tagged with. Azure and every OpenAI-compatible
    server come from the `openai` package and share its tag."""
    return PROVIDERS[model_for(role).partition(":")[0]][0].removeprefix("azure_")


# What every SDK's transport failure is called. `APITimeoutError` subclasses the first in
# `openai` and `anthropic` both; the httpx names are what a provider without its own wrapper
# lets through.
UNREACHABLE = {"APIConnectionError", "APITimeoutError", "ConnectError", "ConnectTimeout"}


def failure(
    exc: BaseException,
    role: str = "query",
    spec: str = "",
    advice: str = "Check the network and the model's address and key in Setup › Assistant, then "
    "send again.",
) -> str:
    """A failed turn, worded so whoever reads it knows which model, and what to check.

    The SDKs say only "Connection error." when the model cannot be reached — true, and the
    whole of what a person saw. The cause (a name that does not resolve, a refused port, a
    proxy) is on `__cause__`. Matched by class name, so no provider's package is imported.
    `advice` is what to do next, which depends on where it is read: a chat, or the form that
    is testing the model.
    """
    # An HTTP refusal (a wrong key, an unknown model) carries the provider's own sentence inside
    # a JSON body; `str` is that whole body. OpenAI's and Anthropic's both nest it under `error`.
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        body = getattr(exc, "body", None)
        said = body.get("error", body) if isinstance(body, dict) else None
        message = said.get("message") if isinstance(said, dict) else None
        return (
            f"The model refused the request ({status}): {message or getattr(exc, 'message', exc)}"
        )
    if not UNREACHABLE & {cls.__name__ for cls in type(exc).__mro__}:
        return str(exc) or type(exc).__name__
    cause = exc.__cause__ or exc.__context__
    why = f" ({cause})" if cause and str(cause) else ""
    return f"Could not reach the model, {spec or model_for(role)}{why}. {advice}"


def answered_by(messages: list[BaseMessage]) -> str | None:
    """The provider that wrote a thread's last answer, or None when nothing says so.

    A history carries one provider's own blocks — Responses API reasoning ids, signed thinking —
    and another provider refuses them, so a thread is only safe to continue on the provider that
    wrote it.
    """
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            return message.response_metadata.get("model_provider")
    return None


def text_of(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") in TEXT_TYPES
    )


def reasoning_of(message: BaseMessage) -> str:
    content = message.content
    summaries: list[str] = []
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict) or block.get("type") not in REASONING_TYPES:
            continue
        for item in block.get("summary") or []:
            if isinstance(item, dict) and item.get("text"):
                summaries.append(item["text"])
        if block.get("thinking"):
            summaries.append(block["thinking"])
    # Ollama and LiteLLM keep reasoning beside the content rather than in it.
    if not summaries and message.additional_kwargs.get("reasoning_content"):
        summaries.append(message.additional_kwargs["reasoning_content"])
    return "\n\n".join(summaries)
