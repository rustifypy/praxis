"""Grounding: what a malformed file means, what reaches the prompt, and that it travels with a ref.

All pure — files in, artefacts and sentences out — plus the two tools that read it, driven with
`emit` left alone so the event payload is real.
"""

import pytest

from praxis.llm_turn.prompts import build_system_prompt, grounding_section
from praxis.llm_turn.retrieval import render_certified
from praxis.llm_turn.session import Session
from praxis.llm_turn.tools import grounding as grounding_tools
from praxis.llm_turn.tools import trace
from praxis.llm_turn.tools.grounding import build_grounding_tools
from praxis.llm_turn.tools.query import build_query_tools
from praxis.modelstore import grounding
from praxis.modelstore.editing import refs, workspace
from praxis.modelstore.grounding import ALWAYS_LIMIT, Grounding
from praxis.modelstore.modelgen import publish

ALWAYS = """---
type: always
---
"Revenue" means `orders.net_revenue`, never gross.
"""

REQUESTED = """---
name: period-comparison
type: agent_requested
description: How to compare two periods.
---
Run one query per period, over whole periods only.
"""

SKILL = """---
description: Use when asked which channels drive revenue.
---
Group by `orders.status` first.
"""

CERTIFIED = """---
name: monthly-net-revenue
user_request: monthly revenue trend, revenue by month
description: Net revenue by month.
---
```json
{"measures": ["orders.net_revenue"]}
```
"""

FILES = {
    "cubes/shop/orders.yml": "cubes: []\n",
    "grounding/rules/revenue.md": ALWAYS,
    "grounding/rules/period-comparison.md": REQUESTED,
    "grounding/skills/channel-mix.md": SKILL,
    "grounding/certified_queries/monthly.md": CERTIFIED,
}


@pytest.fixture
def held() -> Grounding:
    return Grounding(FILES)


# --- reading -----------------------------------------------------------------


def test_each_kind_is_read_and_named(held):
    assert [a.name for a in held.always] == ["revenue"], "the stem names a file with no name"
    assert [a.name for a in held.on_request] == ["period-comparison", "channel-mix"]
    assert [a.name for a in held.certified] == ["monthly-net-revenue"]
    assert held.certified[0].query == {"measures": ["orders.net_revenue"]}
    assert not held.problems()


def test_a_ref_with_no_grounding_is_empty_and_says_nothing():
    empty = Grounding({"cubes/shop/orders.yml": "cubes: []\n"})
    assert not empty and not empty.problems()
    assert grounding_section(empty) == ""


def test_a_rule_with_no_type_is_always():
    held = Grounding({"grounding/rules/x.md": "Plain body, no frontmatter."})
    assert [a.body for a in held.always] == ["Plain body, no frontmatter."]


def test_find_reads_rules_and_skills_by_name_never_certified_queries(held):
    assert held.find("Channel-Mix").kind == "skills", "a name is matched case-blind"
    assert held.find("revenue").kind == "rules"
    assert held.find("monthly-net-revenue") is None, "a certified query is offered, not asked for"


@pytest.mark.parametrize(
    ("path", "text", "said"),
    [
        ("grounding/rules/x.md", "---\ntype: always\nbody with no close", "never closed"),
        ("grounding/rules/x.md", "---\n[unclosed\n---\nbody", "not YAML"),
        ("grounding/rules/x.md", "---\n- a list\n---\nbody", "keys and values"),
        ("grounding/rules/x.md", "---\ntype: sometimes\n---\nbody", "is not one of"),
        ("grounding/rules/x.md", "---\ntype: agent_requested\n---\nbody", "needs a description"),
        ("grounding/skills/x.md", "Body only.", "needs a description"),
        ("grounding/rules/x.md", "---\ntype: always\n---\n", "has no body"),
        ("grounding/certified_queries/x.md", "---\nuser_request: a\n---\nnot json", "not one JSON"),
        ("grounding/certified_queries/x.md", '{"measures": []}', "needs user_request"),
        (
            "grounding/certified_queries/x.md",
            '---\nuser_request: a\n---\n{"measures": "one"}',
            "not a Cube query",
        ),
        ("grounding/notes/x.md", "Body.", "not read"),
        ("grounding/rules/deeper/x.md", "Body.", "not read"),
        ("grounding/rules/x.txt", "Body.", "not read"),
    ],
)
def test_each_problem_is_a_sentence_naming_the_file(path, text, said):
    problems = Grounding({path: text}).problems()
    assert any(said in p and path.split("/")[-1] in p for p in problems), problems


def test_two_readable_artefacts_with_one_name_are_a_problem():
    held = Grounding(
        {
            "grounding/rules/a.md": "---\nname: same\n---\nOne.",
            "grounding/skills/b.md": "---\nname: Same\ndescription: d\n---\nTwo.",
        }
    )
    assert any("load_grounding could not tell them apart" in p for p in held.problems())


def test_always_rules_past_the_cap_are_a_problem_and_still_all_reach_the_prompt():
    big = "x" * (ALWAYS_LIMIT // 2 + 1)
    held = Grounding({"grounding/rules/a.md": big, "grounding/rules/b.md": big})
    assert any("past the" in p for p in held.problems())
    assert grounding_section(held).count(big) == 2, "nothing is dropped silently"


# --- matching certified queries ----------------------------------------------


def test_a_certified_query_is_offered_for_a_question_like_its_phrasings(held):
    assert [a.name for a in held.matching("show me revenue by month")] == ["monthly-net-revenue"]
    assert held.matching("which technician closed the most visits") == []


def test_at_most_three_certified_queries_are_offered():
    phrased = "---\nuser_request: revenue by month {}\n---\n{{}}"
    files = {f"grounding/certified_queries/q{i}.md": phrased.format(i) for i in range(5)}
    assert len(Grounding(files).matching("revenue by month")) == grounding.MATCH_LIMIT


def test_a_certified_query_that_does_not_parse_is_still_shown_verbatim():
    held = Grounding({"grounding/certified_queries/x.md": "---\nuser_request: a\n---\nnot json"})
    assert "not json" in render_certified(held.certified)
    assert render_certified([]) == ""


# --- the prompt --------------------------------------------------------------


def test_always_rules_are_whole_and_the_rest_only_listed(held):
    section = grounding_section(held)
    assert "## Business rules" in section and "never gross" in section
    assert "- rule `period-comparison`: How to compare two periods." in section
    assert "- skill `channel-mix`: Use when asked which channels drive revenue." in section
    assert "whole periods only" not in section, "a requested rule's body is read on request"
    assert "monthly-net-revenue" not in section, "certified queries ride on search_model"


def test_grounding_follows_the_static_prompt(held):
    """After it, so the cached prefix every turn shares is not split by a ref's rules."""
    prompt = build_system_prompt(grounding=grounding_section(held))
    assert prompt.index("## Business rules") > prompt.index("## Honesty")


# --- the tools ---------------------------------------------------------------


@pytest.fixture
def events(monkeypatch):
    seen: list[dict] = []
    monkeypatch.setattr(trace, "emit", lambda event: seen.append(event.__dict__))
    return seen


async def test_load_grounding_returns_the_body(held, events):
    session = Session(catalog=None, client=None, grounding=held)
    (load,) = build_grounding_tools(session)
    said = await load.ainvoke({"name": "period-comparison"})
    assert said.startswith("# rule: period-comparison") and "whole periods only" in said
    assert events[-1]["data"] | {"call": ""} == {
        "tool": "load_grounding",
        "ok": True,
        "note": "rule period-comparison",
        "call": "",
    }


async def test_load_grounding_of_an_unknown_name_lists_what_exists(held, events):
    session = Session(catalog=None, client=None, grounding=held)
    (load,) = build_grounding_tools(session)
    said = await load.ainvoke({"name": "nope"})
    assert "`period-comparison`, `channel-mix`" in said
    assert events[-1]["data"]["ok"] is False


async def test_load_grounding_events_carry_only_their_keys(held, events):
    session = Session(catalog=None, client=None, grounding=held)
    (load,) = build_grounding_tools(session)
    for name in ("channel-mix", "nope"):
        await load.ainvoke({"name": name})
    for event in events:
        assert set(event["data"]) <= grounding_tools.EVENT_KEYS


async def test_load_grounding_without_emit_patched_is_a_no_op_trace(held):
    """Outside a graph `emit` is a no-op; the tool must still answer."""
    session = Session(catalog=None, client=None, grounding=held)
    (load,) = build_grounding_tools(session)
    assert "Group by" in await load.ainvoke({"name": "channel-mix"})


async def test_search_model_offers_matching_certified_queries(held, cube, catalog):
    session = Session(catalog=catalog, client=cube, grounding=held)
    search = next(t for t in build_query_tools(session) if t.name == "search_model")
    said = await search.ainvoke({"question": "monthly revenue trend"})
    assert "## Certified queries that may fit" in said and '"orders.net_revenue"' in said
    plain = await search.ainvoke({"question": "orders status"})
    assert "Certified queries" not in plain


# --- it travels with the ref -------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "grounding/rules/fleet.md",
        "grounding/skills/compare-groups.md",
        "grounding/certified_queries/monthly.md",
    ],
)
def test_the_editor_may_write_a_grounding_file(path):
    assert workspace.resolve(path) == (path, "")


@pytest.mark.parametrize(
    "path", ["grounding/rules/x.yml", "grounding/notes/x.md", "grounding/rules/a/b.md"]
)
def test_the_editor_is_refused_any_other_grounding_path(path):
    cleaned, why = workspace.resolve(path)
    assert cleaned == "" and "grounding/<rules|skills|certified_queries>/<name>.md" in why


def test_a_ref_made_from_some_warehouses_keeps_all_its_grounding():
    files = {
        "cubes/crm/accounts.yml": "cubes: []\n",
        "cubes/shop/orders.yml": "cubes: []\n",
        "grounding/rules/revenue.md": ALWAYS,
    }
    chosen, refusal = refs.select(files, warehouses=["crm"])
    assert refusal == "" and set(chosen) == {"cubes/crm/accounts.yml", "grounding/rules/revenue.md"}


def test_grounding_alone_is_not_a_model_to_copy():
    _, refusal = refs.select({"grounding/rules/revenue.md": ALWAYS}, warehouses=["crm"])
    assert refusal


def test_a_rebuild_of_one_warehouse_keeps_the_grounding():
    current = {"cubes/shop/orders.yml": "old", "grounding/rules/revenue.md": ALWAYS}
    rebuilt = publish.scoped(current, "shop", {"cubes/shop/orders.yml": "new"})
    assert rebuilt == {"cubes/shop/orders.yml": "new", "grounding/rules/revenue.md": ALWAYS}
