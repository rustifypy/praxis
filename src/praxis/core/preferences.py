"""What Setup › Assistant stores: the language model, each provider's fields, and the limits.

Stored in the database rather than a file, because they are chosen in the portal and a config
file the portal both writes and reads is two sources. The environment still wins: a setting
named in `config.Settings` that is set there overrides what is stored, and is reported `locked`
so the page shows it read-only rather than letting the two disagree silently. That is what lets
a wiped database, CI and an eval run start from `.env` alone.

The rows are held in memory, loaded at startup and replaced on every write, and resolved
against the environment on every read: one process, and every reader is synchronous and reads
at call time, so a copy replaced on write is exact.
"""

import time
from dataclasses import dataclass, field
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import db
from .config import settings
from .deployenv import CUBE_TIMEOUT_S

# --- the providers ------------------------------------------------------------


@dataclass(frozen=True)
class ProviderField:
    """One field of a provider's form: what the browser draws, what `core.llm` reads, and the
    setting that overrides it — one rule, shipped, never redrawn in the browser."""

    name: str
    label: str
    env: str
    secret: bool = False
    required: bool = False
    kind: Literal["text", "bool"] = "text"
    default: str | bool = ""
    placeholder: str = ""
    hint: str = ""


@dataclass(frozen=True)
class ProviderForm:
    label: str
    # A model name to show as an example, never used as a value.
    example: str
    note: str
    fields: tuple[ProviderField, ...]


def key(env: str, *, required: bool = True, default: str = "", hint: str = "") -> ProviderField:
    return ProviderField(
        "api_key",
        "API key",
        env,
        secret=True,
        required=required,
        default=default,
        hint=hint or "Stored on this machine. No page or route shows it again.",
    )


# Keyed by the prefix of `query_model`; `core.llm.PROVIDERS` holds how each is built.
FORMS: dict[str, ProviderForm] = {
    "openai": ProviderForm(
        "OpenAI",
        "gpt-5.1",
        "Responses API",
        (
            key("OPENAI_API_KEY"),
            ProviderField(
                "base_url",
                "Base URL",
                "OPENAI_BASE_URL",
                placeholder="https://api.openai.com/v1",
                hint="Only for a proxy or a regional endpoint.",
            ),
        ),
    ),
    "azure_openai": ProviderForm(
        "Azure OpenAI",
        "gpt-5.1",
        "Responses API",
        (
            key("AZURE_OPENAI_API_KEY", required=False, hint="Empty uses Azure AD sign-in."),
            ProviderField(
                "endpoint",
                "Endpoint",
                "AZURE_OPENAI_ENDPOINT",
                required=True,
                placeholder="https://<resource>.openai.azure.com",
            ),
            ProviderField(
                "api_version",
                "API version",
                "AZURE_OPENAI_API_VERSION",
                required=True,
                default="2025-04-01-preview",
                hint="Reasoning summaries need 2025-03-01-preview or later.",
            ),
            ProviderField(
                "deployment",
                "Deployment",
                "AZURE_OPENAI_DEPLOYMENT",
                placeholder="Named after the model",
                hint="Only if the deployment is not named after the model.",
            ),
        ),
    ),
    "anthropic": ProviderForm(
        "Anthropic", "claude-sonnet-5-5", "needs an extra", (key("ANTHROPIC_API_KEY"),)
    ),
    "google_genai": ProviderForm(
        "Gemini", "gemini-2.5-pro", "needs an extra", (key("GOOGLE_API_KEY"),)
    ),
    "ollama": ProviderForm(
        "Ollama",
        "qwen3:32b",
        "local · needs an extra",
        (
            ProviderField(
                "base_url",
                "Address",
                "OLLAMA_BASE_URL",
                required=True,
                default="http://localhost:11434",
                hint="Where Ollama answers, as this machine reaches it.",
            ),
            # Ollama answers 400 when asked to think with a model that cannot, so it is opt-in.
            ProviderField(
                "reasoning",
                "The model can think",
                "OLLAMA_REASONING",
                kind="bool",
                default=False,
                hint="Ollama refuses the request when a model that cannot think is asked to.",
            ),
        ),
    ),
    "openai_compatible": ProviderForm(
        "OpenAI-compatible",
        "my-model",
        "vLLM, LM Studio, llama.cpp",
        (
            ProviderField(
                "base_url",
                "Address",
                "OPENAI_COMPATIBLE_BASE_URL",
                required=True,
                placeholder="http://localhost:8000/v1",
                hint="Any server speaking OpenAI's chat completions.",
            ),
            # Most such servers ignore the key, but the OpenAI client refuses to start without one.
            key(
                "OPENAI_COMPATIBLE_API_KEY",
                required=False,
                default="unused",
                hint="Most servers ignore it.",
            ),
        ),
    ),
    "litellm": ProviderForm(
        "LiteLLM",
        "anthropic/claude-sonnet-5-5",
        "needs an extra",
        (
            ProviderField(
                "api_base",
                "API base",
                "LITELLM_API_BASE",
                placeholder="https://litellm.internal",
            ),
            key("LITELLM_API_KEY", required=False),
        ),
    ),
}


# --- the preferences ----------------------------------------------------------


class Preferences(BaseModel):
    """Everything chosen about how praxis answers, with the defaults that apply until someone
    chooses otherwise. A bound here is refused at write time in the validator's own words."""

    model_config = ConfigDict(extra="forbid")

    # `<provider>:<model>`. Empty until setup chooses one.
    query_model: str = ""
    # The model generation's many structured calls, on a cheaper model if wanted. Empty is
    # `query_model`.
    modelgen_model: str = ""
    # Empty asks no provider for reasoning.
    reasoning_effort: str = "medium"
    # "auto" frequently emits nothing on short turns, which shows as an empty thinking panel.
    reasoning_summary: str = "detailed"
    # What an existing chat does when its history came from another provider. `refuse` ends the
    # turn with a message; `new_thread` answers on a thread of the new provider's own, so the
    # agent no longer sees the turns before the switch.
    on_provider_change: Literal["refuse", "new_thread"] = "refuse"
    max_rows: int = Field(5_000, ge=1)
    # Cube-bound, so it must give up before the store's own proxy cap, or a slow query arrives
    # as a 502 instead (`test_timeouts`).
    query_timeout_s: float = Field(60.0, gt=0, lt=CUBE_TIMEOUT_S)
    # A Phase's `extract` writes a file rather than a reply, so `max_rows` does not apply to it.
    # Not a cap but a refusal — past it, `extract` writes nothing rather than a file that looks
    # finished.
    agent_max_rows: int = Field(5_000_000, ge=1)
    # How many distinct values a chat's lookup carries from one result into the next query's
    # filter (`modelstore.lookup`): an `IN` list past this is slow everywhere and refused by some
    # warehouses, and narrowing the first query is the answer.
    lookup_max_values: int = Field(5_000, ge=1)
    approve_scripts: bool = True

    @field_validator("query_model", "modelgen_model")
    @classmethod
    def names_a_provider(cls, spec: str) -> str:
        spec = spec.strip()
        if spec and (":" not in spec or spec.partition(":")[0] not in FORMS):
            raise ValueError(
                f"{spec} must start with a provider: " + ", ".join(f"{p}:" for p in FORMS)
            )
        return spec


DEFAULTS = Preferences()


# --- what is stored ----------------------------------------------------------


@dataclass
class Provider:
    prefix: str
    model: str = ""
    options: dict[str, Any] = field(default_factory=dict)
    api_key: str = ""
    checked_at: float | None = None


@dataclass
class Stored:
    values: dict[str, Any] = field(default_factory=dict)
    providers: dict[str, Provider] = field(default_factory=dict)


_stored = Stored()


async def load() -> None:
    """Read both tables into memory. At startup, and after every write."""
    global _stored
    async with db.connect() as conn:
        row = (await conn.execute(sa.select(db.preferences.c["values"]))).scalar_one_or_none()
        found = (await conn.execute(sa.select(db.providers))).mappings().all()
    _stored = Stored(
        values=row or {},
        providers={
            p["prefix"]: Provider(
                p["prefix"], p["model"], p["options"] or {}, p["api_key"], p["checked_at"]
            )
            for p in found
        },
    )


def forget() -> None:
    """Drop what is held, for a test that swaps the database underneath."""
    global _stored
    _stored = Stored()


# --- reading ------------------------------------------------------------------


def overridden(name: str) -> Any:
    """The environment's value for a setting, or None when it does not set one."""
    return getattr(settings, name.lower(), None)


def locked() -> list[str]:
    """The preferences the environment sets, which Setup shows read-only."""
    return [name for name in Preferences.model_fields if overridden(name) is not None]


def current() -> Preferences:
    """What applies now: the defaults, what was stored over them, the environment over both."""
    env = {
        name: value for name in Preferences.model_fields if (value := overridden(name)) is not None
    }
    return Preferences.model_validate({**_stored.values, **env})


def stored(prefix: str) -> Provider | None:
    return _stored.providers.get(prefix)


def options(prefix: str, typed: dict[str, Any] | None = None) -> dict[str, Any]:
    """A provider's fields as they apply: the environment over what was typed over what was
    stored over the field's default. `typed` is a form not yet saved — the test call's — where
    a blank secret means "keep the stored one", so the form is never sent the key back."""
    row = stored(prefix) or Provider(prefix)
    typed = typed or {}
    resolved: dict[str, Any] = {}
    for spec in FORMS[prefix].fields:
        kept = row.api_key if spec.secret else row.options.get(spec.name)
        value = typed.get(spec.name)
        if value is None or (spec.secret and value == ""):
            value = kept
        if value is None or value == "":
            value = spec.default
        env = overridden(spec.env)
        resolved[spec.name] = env if env is not None else value
    return resolved


def chosen() -> bool:
    """Whether the model is settled: chosen in the environment, or its provider stored by a test
    call that answered. Whether it can be built is `core.llm.problems`."""
    spec = current().query_model
    if not spec:
        return False
    if overridden("query_model") is not None:
        return True
    row = stored(spec.partition(":")[0])
    return bool(row and row.checked_at)


# --- writing ------------------------------------------------------------------


async def save(changes: dict[str, Any]) -> Preferences:
    """Set or reset preferences: a value is stored, None goes back to the default. Validated as a
    whole before anything is written, so a bound is refused with nothing half-saved; a value
    equal to its default is removed rather than stored."""
    values = {**_stored.values}
    for name, value in changes.items():
        if value is None:
            values.pop(name, None)
        else:
            values[name] = value
    checked = Preferences.model_validate(values)
    kept = {
        name: getattr(checked, name)
        for name in values
        if getattr(checked, name) != getattr(DEFAULTS, name)
    }
    now = time.time()
    async with db.connect() as conn:
        await conn.execute(
            sa.insert(db.preferences)
            .prefix_with("OR REPLACE")
            .values(id=1, values=kept, updated_at=now)
        )
    await load()
    return current()


async def save_provider(prefix: str, model: str, typed: dict[str, Any]) -> None:
    """Store a provider whose test call answered. A blank secret keeps the stored key; a field
    the environment sets is not stored, since it is not what was used."""
    row = stored(prefix) or Provider(prefix)
    kept: dict[str, Any] = {}
    api_key = row.api_key
    for spec in FORMS[prefix].fields:
        value = typed.get(spec.name)
        if overridden(spec.env) is not None or value is None:
            if not spec.secret and spec.name in row.options:
                kept[spec.name] = row.options[spec.name]
            continue
        if spec.secret:
            api_key = value or api_key
        else:
            kept[spec.name] = value
    now = time.time()
    async with db.connect() as conn:
        await conn.execute(
            sa.insert(db.providers)
            .prefix_with("OR REPLACE")
            .values(
                prefix=prefix,
                model=model,
                options=kept,
                api_key=api_key,
                checked_at=now,
                updated_at=now,
            )
        )
    await load()


async def clear_key(prefix: str) -> None:
    async with db.connect() as conn:
        await conn.execute(
            sa.update(db.providers)
            .where(db.providers.c.prefix == prefix)
            .values(api_key="", checked_at=None, updated_at=time.time())
        )
    await load()
