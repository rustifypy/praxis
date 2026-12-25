"""What Setup › Assistant stores, and how the environment sits over it.

The rule under test is the order: a field's default, then what was stored, then the
environment. And that a key goes in and never comes back out of a route's answer.
"""

import pytest
from pydantic import ValidationError

from praxis.core import db, preferences
from praxis.core.config import settings


@pytest.fixture(autouse=True)
async def tables():
    await db.create_tables()
    await preferences.load()


async def test_nothing_stored_is_the_defaults():
    assert preferences.current() == preferences.DEFAULTS
    assert preferences.current().query_model == ""
    assert not preferences.chosen()


async def test_only_what_differs_from_the_default_is_stored():
    await preferences.save({"max_rows": 200, "approve_scripts": True})
    async with db.connect() as conn:
        stored = (await conn.execute(db.preferences.select())).mappings().one()["values"]
    # `approve_scripts` is its default, so a default moved in code would still reach it.
    assert stored == {"max_rows": 200}
    assert preferences.current().max_rows == 200

    await preferences.save({"max_rows": None})
    assert preferences.current().max_rows == preferences.DEFAULTS.max_rows


async def test_a_bound_is_refused_with_nothing_written():
    await preferences.save({"max_rows": 200})
    with pytest.raises(ValidationError, match="query_timeout_s"):
        await preferences.save({"max_rows": 300, "query_timeout_s": 600})
    assert preferences.current().max_rows == 200


async def test_the_environment_wins_and_is_reported_locked(monkeypatch):
    await preferences.save({"max_rows": 200})
    monkeypatch.setattr(settings, "max_rows", 50)
    assert preferences.current().max_rows == 50
    assert preferences.locked() == ["max_rows"]


async def test_a_provider_resolves_default_then_stored_then_environment(monkeypatch):
    assert preferences.options("ollama")["base_url"] == "http://localhost:11434"
    await preferences.save_provider("ollama", "qwen3:8b", {"base_url": "http://gpu:11434"})
    assert preferences.options("ollama")["base_url"] == "http://gpu:11434"
    monkeypatch.setattr(settings, "ollama_base_url", "http://env:11434")
    assert preferences.options("ollama")["base_url"] == "http://env:11434"


async def test_a_blank_key_keeps_the_stored_one():
    await preferences.save_provider("openai", "gpt-5.1", {"api_key": "sk-first"})
    await preferences.save_provider("openai", "gpt-5.1", {"api_key": "", "base_url": ""})
    assert preferences.options("openai")["api_key"] == "sk-first"
    assert preferences.options("openai", {"api_key": ""})["api_key"] == "sk-first"
    assert preferences.options("openai", {"api_key": "sk-typed"})["api_key"] == "sk-typed"


async def test_a_field_the_environment_sets_is_not_stored(monkeypatch):
    monkeypatch.setattr(settings, "openai_base_url", "http://gateway/v1")
    await preferences.save_provider("openai", "gpt-5.1", {"api_key": "k", "base_url": "typed"})
    assert "base_url" not in preferences.stored("openai").options


async def test_the_model_is_chosen_by_a_test_that_answered_or_by_the_environment(monkeypatch):
    await preferences.save({"query_model": "openai:gpt-5.1"})
    assert not preferences.chosen(), "nothing has answered for openai yet"
    await preferences.save_provider("openai", "gpt-5.1", {"api_key": "k"})
    assert preferences.chosen()

    await preferences.clear_key("openai")
    assert preferences.options("openai")["api_key"] == ""
    assert not preferences.chosen(), "a cleared key has to answer again"

    monkeypatch.setattr(settings, "query_model", "anthropic:claude-sonnet-5-5")
    assert preferences.chosen()


async def test_what_is_stored_survives_a_reload():
    await preferences.save({"reasoning_effort": "high"})
    await preferences.save_provider("anthropic", "claude-sonnet-5-5", {"api_key": "k"})
    preferences.forget()
    assert preferences.current().reasoning_effort == "medium"
    await preferences.load()
    assert preferences.current().reasoning_effort == "high"
    assert preferences.stored("anthropic").model == "claude-sonnet-5-5"
