"""`agents.definition`: every refusal an Agent's definition files have, asked once.

The agent chat's tools and the HTTP routes both write through it, so a refusal tested here holds
for both. `test_agents` and `test_http` keep one test per door that a refusal reaches it.
"""

import httpx
import pytest

from praxis.agents import definition
from praxis.modelstore.client import StoreError


class Store:
    """The store as `definition.write` asks it: which refs it says are gone, and what it was
    asked."""

    def __init__(self):
        self.deleted: set[str] = set()
        self.asked: list[str] = []

    async def resolve(self, ref: str) -> str:
        self.asked.append(ref)
        if ref in self.deleted:
            raise StoreError(f"unknown ref {ref!r}", status=404)
        if ref == "down":
            raise httpx.ConnectError("refused")
        return ref


@pytest.fixture
def store(monkeypatch, opening):
    fake = Store()
    monkeypatch.setattr(definition, "open_store", opening(fake))
    return fake


@pytest.fixture
def agent(tmp_path):
    made = definition.create(tmp_path, "weekly", "Weekly", "main")
    assert not isinstance(made, definition.Refusal)
    return made


def test_a_new_agent_is_made_on_the_ref_it_is_handed_with_no_phases(tmp_path):
    made = definition.create(tmp_path, "weekly", "Weekly", "ex-vat", "Mondays.")
    assert made == tmp_path / "weekly"
    assert (made / "agent.yml").read_text() == "title: Weekly\ndescription: Mondays.\nref: ex-vat\n"
    assert (made / "CONTEXT.md").read_text() == "# Weekly\n\nMondays.\n"
    assert list((made / "phases").iterdir()) == []


@pytest.mark.parametrize(
    ("name", "kind", "said"),
    [
        ("chats", "bad", "reserved"),
        ("Weekly", "bad", "lower case"),
        ("-weekly", "bad", "lower case"),
        ("weekly", "conflict", "already exists"),
    ],
)
def test_a_name_that_cannot_be_an_agent_is_refused(agent, name, kind, said):
    refused = definition.create(agent.parent, name, "x", "main")
    assert isinstance(refused, definition.Refusal)
    assert refused.kind == kind and said in refused.reason


def test_the_files_are_the_definition_and_never_a_record(agent):
    (agent / "runs" / "r1").mkdir(parents=True)
    (agent / "runs" / "r1" / "run.json").write_text("{}")
    (agent / "chat.json").write_text("{}")
    assert definition.files(agent) == ["CONTEXT.md", "agent.yml"]


def test_a_read_outside_the_definition_is_refused(agent, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.txt"
    outside.write_text("not the agent's")
    (agent / "_config" / "voice.md").symlink_to(outside)

    assert definition.read(agent, "CONTEXT.md").startswith("# Weekly")
    for path, kind in [
        ("runs/r1/run.json", "bad"),
        ("../other/agent.yml", "bad"),
        ("_config/missing.md", "missing"),
        ("_config/voice.md", "missing"),
    ]:
        refused = definition.read(agent, path)
        assert isinstance(refused, definition.Refusal), path
        assert refused.kind == kind, path


async def test_a_write_answers_whether_the_agent_still_runs(agent, store):
    report = await definition.write(agent, "phases/01_pull/phase.yml", "outputs: [a.csv]\n")
    assert not isinstance(report, definition.Refusal)
    assert report.ok is False and any("CONTEXT.md" in line for line in report.errors)


async def test_a_write_outside_the_definition_is_refused_and_writes_nothing(
    agent, store, tmp_path_factory
):
    outside = tmp_path_factory.mktemp("elsewhere")
    (agent / "_config" / "linked").symlink_to(outside, target_is_directory=True)

    refused = await definition.write(agent, "runs/r1/run.json", "{}")
    assert isinstance(refused, definition.Refusal) and refused.kind == "bad"
    refused = await definition.write(agent, "_config/linked/x.md", "hi")
    assert isinstance(refused, definition.Refusal) and refused.kind == "bad"
    assert "outside the agent folder" in refused.reason
    assert list(outside.iterdir()) == []


async def test_agent_yml_leaves_its_ref_only_once_that_ref_is_gone(agent, store):
    described = await definition.write(
        agent, "agent.yml", "title: Weekly\ndescription: Mondays\nref: main\n"
    )
    assert not isinstance(described, definition.Refusal)
    assert store.asked == [], "the store is asked only when ref: changes"

    moved = "title: Weekly\nref: finance\n"
    refused = await definition.write(agent, "agent.yml", moved)
    assert isinstance(refused, definition.Refusal) and refused.kind == "conflict"
    assert "stays on the ref it was made on" in refused.reason and store.asked == ["main"]
    assert "ref: main" in (agent / "agent.yml").read_text()

    store.deleted.add("main")
    assert not isinstance(await definition.write(agent, "agent.yml", moved), definition.Refusal)
    assert "ref: finance" in (agent / "agent.yml").read_text()


async def test_agent_yml_stays_on_its_ref_when_no_store_can_say(agent, monkeypatch, opening):
    """No store configured, or one that does not answer, has not said the ref is gone."""

    async def unconfigured():
        raise StoreError("no model store is configured")

    monkeypatch.setattr(definition, "open_store", unconfigured)
    refused = await definition.write(agent, "agent.yml", "title: Weekly\nref: finance\n")
    assert isinstance(refused, definition.Refusal) and refused.kind == "conflict"

    down = Store()
    monkeypatch.setattr(definition, "open_store", opening(down))
    (agent / "agent.yml").write_text("title: Weekly\nref: down\n")
    refused = await definition.write(agent, "agent.yml", "title: Weekly\nref: finance\n")
    assert isinstance(refused, definition.Refusal) and down.asked == ["down"]


def test_agent_yml_is_never_deleted_and_an_emptied_phase_goes_with_its_last_file(agent):
    refused = definition.delete(agent, "agent.yml")
    assert isinstance(refused, definition.Refusal) and refused.kind == "bad"
    assert (agent / "agent.yml").exists()

    missing = definition.delete(agent, "phases/01_pull/CONTEXT.md")
    assert isinstance(missing, definition.Refusal) and missing.kind == "missing"

    (agent / "phases" / "01_pull").mkdir()
    (agent / "phases" / "01_pull" / "CONTEXT.md").write_text("Pull.")
    report = definition.delete(agent, "phases/01_pull/CONTEXT.md")
    assert not isinstance(report, definition.Refusal)
    assert not (agent / "phases" / "01_pull").exists()
