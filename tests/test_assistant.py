"""Setup › Assistant over HTTP: a provider is stored only by a test call that answered, a key
goes in and never comes back out, and a setting the environment holds cannot be changed here.

The model is faked at `llm.build`: whether a real provider answers is verified by running one.
"""

import pytest

from praxis.core import llm
from praxis.core.config import settings

KEY = "sk-test-0123456789abcd"


class Answers:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.built: list[tuple[str, dict]] = []

    def __call__(self, spec, options, chosen, **overrides):
        self.built.append((spec, options))
        return self

    async def ainvoke(self, prompt):
        if self.error:
            raise self.error
        return "OK"


@pytest.fixture
def model(monkeypatch):
    fake = Answers()
    monkeypatch.setattr(llm, "build", fake)
    return fake


async def check(api, prefix="openai", model="gpt-5.1", use=True, **values):
    return await api.post(
        f"/api/onboarding/assistant/providers/{prefix}/check",
        json={"model": model, "values": values, "use": use},
    )


async def test_a_provider_that_answers_is_stored_and_answers_from_then_on(api, model):
    before = (await api.get("/api/onboarding/setup")).json()
    assert before["steps"][0] == {"id": "model", "title": "Language model", "done": False}

    answer = await check(api, api_key=KEY)
    body = answer.json()
    assert answer.status_code == 200 and body["ok"]
    assert body["assistant"]["preferences"]["query_model"] == "openai:gpt-5.1"
    assert body["assistant"]["answering"] is True
    assert model.built[0] == ("openai:gpt-5.1", {"api_key": KEY, "base_url": ""})

    after = (await api.get("/api/onboarding/setup")).json()
    assert after["steps"][0]["done"] is True
    assert after["onboarded"] is False, "the other four steps are still owed"


async def test_no_answer_ever_carries_the_key(api, model):
    answered = await check(api, api_key=KEY)
    shown = (await api.get("/api/onboarding/assistant")).text
    assert KEY not in answered.text and KEY not in shown
    openai = next(
        p
        for p in (await api.get("/api/onboarding/assistant")).json()["providers"]
        if p["prefix"] == "openai"
    )
    assert openai["fields"][0]["set"] is True and openai["fields"][0]["last4"] == "abcd"


async def test_a_provider_that_does_not_answer_stores_nothing(api, model):
    model.error = RuntimeError("Error code: 401 - invalid api key")
    body = (await check(api, api_key=KEY)).json()
    assert body == {**body, "ok": False, "detail": "Error code: 401 - invalid api key"}
    assert body["assistant"]["preferences"]["query_model"] == ""
    assert not (await api.get("/api/onboarding/setup")).json()["steps"][0]["done"]


async def test_a_form_missing_a_required_field_is_refused_before_any_call(api, model):
    body = (await check(api, "azure_openai", api_key=KEY)).json()
    assert body["ok"] is False and body["detail"] == "Azure OpenAI needs its endpoint."
    assert model.built == []
    assert (await check(api, model=" ", api_key=KEY)).json()["detail"] == "Name the model to use."


async def test_a_blank_key_on_a_second_test_keeps_the_first(api, model):
    await check(api, api_key=KEY)
    await check(api, model="gpt-5-mini", api_key="")
    assert model.built[-1][1]["api_key"] == KEY


async def test_switching_to_a_provider_needs_it_to_have_answered(api, model):
    refused = await api.put(
        "/api/onboarding/assistant", json={"values": {"query_model": "anthropic:claude-x"}}
    )
    assert refused.status_code == 400 and "test Anthropic" in refused.json()["detail"]

    await check(api, api_key=KEY)
    await check(api, "anthropic", "claude-x", use=False, api_key=KEY)
    assert (await api.get("/api/onboarding/assistant")).json()["in_use"] == "openai"
    moved = await api.put(
        "/api/onboarding/assistant", json={"values": {"query_model": "anthropic:claude-x"}}
    )
    assert moved.json()["in_use"] == "anthropic"


async def test_a_limit_out_of_bounds_is_refused_in_its_own_words(api):
    refused = await api.put("/api/onboarding/assistant", json={"values": {"max_rows": 0}})
    assert refused.status_code == 422 and refused.json()["detail"].startswith("max_rows:")
    reset = await api.put("/api/onboarding/assistant", json={"values": {"max_rows": None}})
    assert reset.json()["preferences"]["max_rows"] == 5_000


async def test_what_the_environment_sets_is_locked(api, monkeypatch):
    monkeypatch.setattr(settings, "max_rows", 50)
    monkeypatch.setattr(settings, "openai_api_key", KEY)
    body = (await api.get("/api/onboarding/assistant")).json()
    assert body["locked"] == {"max_rows": "MAX_ROWS"}
    openai = next(p for p in body["providers"] if p["prefix"] == "openai")
    assert openai["fields"][0]["locked"] is True

    refused = await api.put("/api/onboarding/assistant", json={"values": {"max_rows": 10}})
    assert refused.status_code == 400 and "MAX_ROWS is set in the environment" in refused.text
    cleared = await api.delete("/api/onboarding/assistant/providers/openai/key")
    assert cleared.status_code == 400


async def test_clearing_a_key_reopens_the_first_step(api, model):
    await check(api, api_key=KEY)
    cleared = (await api.delete("/api/onboarding/assistant/providers/openai/key")).json()
    assert cleared["answering"] is False
    openai = next(p for p in cleared["providers"] if p["prefix"] == "openai")
    assert openai["fields"][0]["set"] is False


async def test_an_unknown_provider_is_named(api):
    missing = await api.post(
        "/api/onboarding/assistant/providers/nope/check", json={"model": "x", "values": {}}
    )
    assert missing.status_code == 404 and "one of openai" in missing.json()["detail"]
