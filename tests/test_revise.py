"""A connector drawn on the canvas: the input lands in `phase.yml`, everything else in the file
stays, and a connection the contract would refuse is refused before anything is written."""

import textwrap
from pathlib import Path

import pytest
import yaml

from praxis.agents import contract
from praxis.agents.revise import Change, Refused, revise


def folder(root: Path, files: dict[str, str]) -> Path:
    agent = root / "weekly"
    for path, text in {"agent.yml": "title: Weekly\nref: main\n", **files}.items():
        target = agent / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text).lstrip())
    return agent


PULL = """
    # Pulls the week. Kept small on purpose — the digest only needs two cuts.
    review: none
    tools: [query]  # python is not needed here
    inputs:
      - working: brief.md
    outputs:
      - sales.csv   # always rows
      - stores.csv
    may_be_empty:
      - stores.csv
"""
FILES = {
    "phases/01_pull/phase.yml": PULL,
    "phases/01_pull/CONTEXT.md": "# Pull\n",
    "phases/02_compute/phase.yml": """
        inputs:
          - working: 01_pull/output/sales.csv
        outputs: [wow.csv]
    """,
    "phases/02_compute/CONTEXT.md": "# Compute\n",
    "_config/voice.md": "Plain words.\n",
}


def write(agent: Path, dir_name: str, text: str) -> dict:
    (agent / "phases" / dir_name / "phase.yml").write_text(text)
    return contract.PhaseSpec.model_validate(yaml.safe_load(text)).model_dump()


def test_a_connection_appends_its_line_and_every_comment_stays(tmp_path):
    agent = folder(tmp_path, FILES)
    text = revise(agent, "01_pull", Change(connect=[contract.Input(reference="_config/voice.md")]))

    assert "- reference: _config/voice.md" in text
    for comment in ("# Pulls the week", "# python is not needed here", "# always rows"):
        assert comment in text, f"lost {comment!r}"
    assert "tools: [query]" in text, "a one-line list stays on one line"


def test_connecting_an_earlier_output_appends_one_input(tmp_path):
    agent = folder(tmp_path, FILES)
    wanted = contract.Input(working="01_pull/output/stores.csv")
    once = revise(agent, "02_compute", Change(connect=[wanted]))
    spec = write(agent, "02_compute", once)
    assert {"reference": "", "working": "01_pull/output/stores.csv"} in spec["inputs"]
    again = revise(agent, "02_compute", Change(connect=[wanted]))
    assert again.count("stores.csv") == 1, "connecting twice is connecting once"


@pytest.mark.parametrize(
    ("target", "wanted", "refusal"),
    [
        ("01_pull", {"working": "02_compute/output/wow.csv"}, "does not run before this one"),
        ("02_compute", {"working": "01_pull/output/notes.md"}, "is not one of 01_pull's outputs"),
        ("02_compute", {"working": "01_pull/scratch/sales.csv"}, "only a declared output"),
        ("02_compute", {"working": "notes/today.md"}, "names neither brief.md"),
        ("02_compute", {"reference": "_config/tone.md"}, "is not a file in this agent"),
    ],
)
def test_a_connection_the_contract_would_refuse_is_refused(tmp_path, target, wanted, refusal):
    agent = folder(tmp_path, FILES)
    with pytest.raises(Refused) as refused:
        revise(agent, target, Change(connect=[contract.Input(**wanted)]))
    assert refusal in str(refused.value)


def test_the_brief_and_a_reference_connect(tmp_path):
    agent = folder(tmp_path, FILES)
    connected = revise(
        agent,
        "02_compute",
        Change(
            connect=[
                contract.Input(working="brief.md"),
                contract.Input(reference="_config/voice.md"),
            ]
        ),
    )
    spec = write(agent, "02_compute", connected)
    assert [i["working"] or i["reference"] for i in spec["inputs"]] == [
        "01_pull/output/sales.csv",
        "brief.md",
        "_config/voice.md",
    ]


def test_a_file_the_contract_rejects_is_refused_in_its_words(tmp_path):
    broken = PULL.replace("review: none", "review: sometimes")
    agent = folder(tmp_path, FILES | {"phases/01_pull/phase.yml": broken})
    with pytest.raises(Refused) as refused:
        revise(agent, "01_pull", Change(connect=[contract.Input(reference="_config/voice.md")]))
    assert "review" in str(refused.value)


def test_a_file_that_does_not_parse_is_left_to_be_fixed_by_hand(tmp_path):
    agent = folder(tmp_path, FILES | {"phases/01_pull/phase.yml": "review: [none\n"})
    with pytest.raises(Refused, match="does not parse"):
        revise(agent, "01_pull", Change(connect=[contract.Input(working="brief.md")]))


def test_connecting_nothing_is_refused_and_connecting_again_leaves_the_file_as_written(tmp_path):
    agent = folder(tmp_path, FILES)
    with pytest.raises(Refused, match="nothing to connect"):
        revise(agent, "02_compute", Change())
    path = agent / "phases/02_compute/phase.yml"
    again = revise(
        agent, "02_compute", Change(connect=[contract.Input(working="01_pull/output/sales.csv")])
    )
    assert again == path.read_text()


def test_only_connect_is_a_change(tmp_path):
    """Every other field of a Phase changes in the agent chat."""
    with pytest.raises(ValueError):
        Change.model_validate({"review": "none"})


def test_choosing_a_ref_writes_it_into_agent_yml_and_keeps_the_comments(tmp_path):
    from praxis.agents.revise import pin_ref, unpinned

    agent = folder(
        tmp_path, {"agent.yml": "# the Monday digest\ntitle: Weekly  # shown on the card\n"}
    )
    assert unpinned(agent)
    pin_ref(agent, "sales")
    text = (agent / "agent.yml").read_text()
    assert "# the Monday digest" in text and "# shown on the card" in text
    assert yaml.safe_load(text) == {"title": "Weekly", "ref": "sales"}
    assert not unpinned(agent)


def test_choosing_a_ref_leaves_a_long_description_on_its_one_line(tmp_path):
    from praxis.agents.revise import pin_ref

    long = "Pulls the week, " * 12
    agent = folder(tmp_path, {"agent.yml": f"title: Weekly\ndescription: {long.strip()}\n"})
    pin_ref(agent, "main")
    assert (agent / "agent.yml").read_text().splitlines()[1] == f"description: {long.strip()}"


def test_an_agent_yml_naming_another_ref_is_a_move_and_a_new_description_is_not(tmp_path):
    """The rule both writers of agent.yml ask: only a changed `ref:` moves an Agent."""
    from praxis.agents.revise import moved_ref, ref_refusal

    agent = folder(tmp_path, {"agent.yml": "title: Weekly\ndescription: a\nref: main\n"})
    assert moved_ref(agent, "title: Weekly\ndescription: b\nref: main\n") is None
    assert moved_ref(agent, "title: Weekly\nref: finance\n") == ("main", "finance")
    assert moved_ref(agent, "title: Weekly\n") == ("main", "")
    assert moved_ref(agent, "not: [valid") is None
    assert "`main`" in ref_refusal(("main", "finance"))
