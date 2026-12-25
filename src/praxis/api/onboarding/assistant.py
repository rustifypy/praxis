"""Setup › Assistant and the wizard's first step: the language model, its provider, the limits.

Everything the page draws is shipped from here — each provider's fields, which of them the
environment sets, what a key looks like without being the key — so the browser decides nothing
about a provider for itself. A key goes in through `check` and never comes back out: a field
that holds one answers `set` and its last four characters.
"""

import asyncio
import time
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError

from ...core import llm, preferences
from ...core.preferences import FORMS

# A first call to a large model, reasoning included, can take a while; past this it is not going
# to answer a chat either.
CHECK_TIMEOUT_S = 45.0
PROMPT = "Reply with the single word OK."


def view() -> dict:
    chosen = preferences.current()
    problems = llm.problems()
    return {
        "preferences": chosen.model_dump(),
        "defaults": preferences.DEFAULTS.model_dump(),
        # Name → the environment variable that sets it, for the ones it does.
        "locked": {name: name.upper() for name in preferences.locked()},
        "in_use": chosen.query_model.partition(":")[0],
        # Settled, and buildable: the wizard's first step is done when this is true.
        "answering": preferences.chosen() and not problems,
        "problems": problems if chosen.query_model else [],
        "providers": [provider(prefix) for prefix in FORMS],
    }


def provider(prefix: str) -> dict:
    form = FORMS[prefix]
    row = preferences.stored(prefix)
    resolved = preferences.options(prefix)
    fields = []
    for spec in form.fields:
        env = preferences.overridden(spec.env)
        shown: dict[str, Any] = {
            "name": spec.name,
            "label": spec.label,
            "kind": spec.kind,
            "secret": spec.secret,
            "required": spec.required,
            "placeholder": spec.placeholder,
            "hint": spec.hint,
            "env": spec.env,
            "locked": env is not None,
        }
        if spec.secret:
            held = env if env is not None else (row.api_key if row else "")
            shown["set"] = bool(held)
            shown["last4"] = held[-4:] if len(held) >= 12 else ""
        else:
            shown["value"] = resolved[spec.name]
        fields.append(shown)
    return {
        "prefix": prefix,
        "label": form.label,
        "example": form.example,
        "note": form.note,
        "extra": llm.PROVIDERS[prefix][3],
        "installed": llm.installed(prefix),
        "model": row.model if row else "",
        "checked_at": row.checked_at if row else None,
        "fields": fields,
    }


def known(prefix: str) -> None:
    if prefix not in FORMS:
        raise HTTPException(404, f"no such provider {prefix!r} — one of {', '.join(FORMS)}")


async def check(prefix: str, model: str, typed: dict[str, Any], use: bool) -> dict:
    """One short message to the model as typed. Stored only if it answers — a wrong key never
    makes setup look done — and, with `use`, made the model praxis answers with."""
    known(prefix)
    spec = f"{prefix}:{model.strip()}"
    refused = ["Name the model to use."] if not model.strip() else llm.problems_of(spec, typed)
    if refused:
        return {"ok": False, "detail": refused[0], "assistant": view()}
    started = time.monotonic()
    try:
        built = llm.build(spec, preferences.options(prefix, typed), preferences.current())
        await asyncio.wait_for(built.ainvoke(PROMPT), CHECK_TIMEOUT_S)
    except TimeoutError:
        detail = f"{spec} did not answer within {CHECK_TIMEOUT_S:.0f} s."
        return {"ok": False, "detail": detail, "assistant": view()}
    except Exception as exc:  # any SDK's own failure is the answer, worded by `llm.failure`
        return {
            "ok": False,
            "detail": llm.failure(
                exc,
                spec=spec,
                advice="Check the network, the address and the key, then test again.",
            ),
            "assistant": view(),
        }
    seconds = round(time.monotonic() - started, 1)
    await preferences.save_provider(prefix, model.strip(), typed)
    if use and "query_model" not in preferences.locked():
        await preferences.save({"query_model": spec})
    return {"ok": True, "seconds": seconds, "assistant": view()}


async def change(values: dict[str, Any]) -> dict:
    """Set preferences, None meaning "back to the default"."""
    locked = preferences.locked()
    if refused := [name for name in values if name in locked]:
        raise HTTPException(
            400,
            f"{', '.join(name.upper() for name in refused)} is set in the environment, which "
            "wins over anything saved here",
        )
    spec = values.get("query_model")
    if spec:
        prefix = spec.partition(":")[0]
        row = preferences.stored(prefix)
        if prefix in FORMS and not (row and row.checked_at):
            raise HTTPException(400, f"test {FORMS[prefix].label} before answering with it")
    try:
        await preferences.save(values)
    except ValidationError as exc:
        raise HTTPException(
            422,
            "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()),
        ) from None
    return view()


async def forget_key(prefix: str) -> dict:
    known(prefix)
    if any(f.secret and preferences.overridden(f.env) is not None for f in FORMS[prefix].fields):
        raise HTTPException(
            400, "this key is set in the environment, which wins over anything saved here"
        )
    await preferences.clear_key(prefix)
    return view()
