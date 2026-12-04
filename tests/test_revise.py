"""Canvas edits to `phase.yml`: the change lands, everything else in the file stays, and a change
the contract would refuse is refused before anything is written."""

import textwrap
from pathlib import Path

import pytest
import yaml

from praxis.agents import contract
from praxis.agents.revise import Change, Refused, revise


def folder(root: Path, files: dict[str, str]) -> Path:
    agent = root / "weekly"
    for path, text in {"agent.yml": "title: Weekly\n", **files}.items():
        target = agent / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text).lstrip())
    return agent


PULL = """
    # Pulls the week. Kept small on purpose — the digest only needs two cuts.
    kind: model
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
        kind: model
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


def test_a_change_touches_its_line_and_every_comment_stays(tmp_path):
    agent = folder(tmp_path, FILES)
    text = revise(agent, "01_pull", Change(review="required"))

    assert "review: required" in text and "review: none" not in text
    for comment in ("# Pulls the week", "# python is not needed here", "# always rows"):
        assert comment in text, f"lost {comment!r}"
    assert "tools: [query]" in text, "a one-line list stays on one line"


def test_tools_keep_the_list_style_the_author_used(tmp_path):
    agent = folder(tmp_path, FILES)
    assert "tools: [query, python]" in revise(agent, "01_pull", Change(tools=["query", "python"]))
    no_tools = revise(agent, "01_pull", Change(tools=[]))
    assert "tools" not in no_tools.split("# python")[0], "an empty list is no key at all"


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


def test_the_brief_and_a_reference_connect_and_disconnect(tmp_path):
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
    write(agent, "02_compute", connected)
    gone = revise(
        agent,
        "02_compute",
        Change(
            disconnect=[
                contract.Input(working="brief.md"),
                contract.Input(reference="_config/voice.md"),
                contract.Input(working="01_pull/output/sales.csv"),
            ]
        ),
    )
    assert "inputs" not in gone, "the last input gone takes the key with it"


def test_an_output_a_later_phase_reads_cannot_be_removed(tmp_path):
    agent = folder(tmp_path, FILES)
    with pytest.raises(Refused) as refused:
        revise(agent, "01_pull", Change(outputs=["stores.csv"]))
    assert "sales.csv is read by 02_compute — disconnect it there first" in str(refused.value)


def test_removing_an_unread_output_takes_its_may_be_empty_with_it(tmp_path):
    agent = folder(tmp_path, FILES)
    text = revise(agent, "01_pull", Change(outputs=["sales.csv"]))
    assert "stores.csv" not in text
    assert "may_be_empty" not in text


def test_switching_to_script_drops_what_only_a_model_uses(tmp_path):
    agent = folder(tmp_path, FILES)
    with pytest.raises(Refused, match="needs the .py file it runs"):
        revise(agent, "01_pull", Change(kind="script"))
    text = revise(agent, "01_pull", Change(kind="script", script="pull.py"))
    spec = write(agent, "01_pull", text)
    assert spec["kind"] == "script" and spec["script"] == "pull.py" and spec["tools"] == []
    back = revise(agent, "01_pull", Change(kind="model"))
    assert "script" not in back


def test_a_result_the_contract_rejects_is_refused_in_its_words(tmp_path):
    agent = folder(tmp_path, FILES)
    with pytest.raises(Refused) as refused:
        revise(agent, "01_pull", Change(may_be_empty=["missing.csv"]))
    assert "may_be_empty names missing.csv" in str(refused.value)


def test_a_broken_kind_can_be_fixed_from_the_canvas(tmp_path):
    """Parsing is the only thing a change needs from the file; a field the contract refuses is
    exactly what someone may be using the canvas to fix."""
    agent = folder(tmp_path, FILES | {"phases/01_pull/phase.yml": PULL.replace("model", "agent")})
    write(agent, "01_pull", revise(agent, "01_pull", Change(kind="model")))


def test_a_file_that_does_not_parse_is_left_to_be_fixed_by_hand(tmp_path):
    agent = folder(tmp_path, FILES | {"phases/01_pull/phase.yml": "kind: [model\n"})
    with pytest.raises(Refused, match="does not parse"):
        revise(agent, "01_pull", Change(review="none"))
