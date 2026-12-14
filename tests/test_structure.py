"""Inserting and moving a Phase: the folders renumber, every mention follows, and an
order the contract would refuse — or one a paused Run depends on — is refused before anything moves.
"""

import textwrap
from pathlib import Path

import pytest

from praxis.agents import contract, layout, state
from praxis.agents.revise import Refused
from praxis.agents.structure import Restructure, apply, propose


def folder(root: Path, files: dict[str, str]) -> Path:
    agent = root / "weekly"
    for path, text in {"agent.yml": "title: Weekly\nref: main\n", **files}.items():
        target = agent / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text).lstrip())
    return agent


FILES = {
    "CONTEXT.md": "Pull, compute, then write it up from 02_compute/output/wow.csv.\n",
    "phases/01_pull/phase.yml": """
        inputs:
          - working: brief.md
        outputs: [sales.csv]  # one cut
    """,
    "phases/01_pull/CONTEXT.md": "# Pull\n",
    "phases/02_compute/phase.yml": """
        tools: [python]
        scripts: [wow.py]
        inputs:
          - working: 01_pull/output/sales.csv
        outputs: [wow.csv]
    """,
    "phases/02_compute/wow.py": "# reads 01_pull/output/sales.csv\n",
    "phases/03_digest/phase.yml": """
        inputs:
          - working: 02_compute/output/wow.csv
        outputs: [digest.md]
    """,
    "phases/03_digest/CONTEXT.md": "# Digest\n\nRead `02_compute/output/wow.csv`.\n",
}


def names(agent: Path) -> list[str]:
    return layout.phase_dirs(agent)


def test_inserting_renumbers_what_follows_and_rewrites_every_mention(tmp_path):
    agent = folder(tmp_path, FILES)
    change = Restructure(op="insert", at=2, name="Clean up")
    proposal = propose(agent, change)
    assert proposal.created == "02_clean_up"
    assert [(r.old, r.new) for r in proposal.renames] == [
        ("02_compute", "03_compute"),
        ("03_digest", "04_digest"),
    ]
    # `wow.py` names only 01_pull, which keeps its number, so it is left alone.
    assert proposal.rewritten == [
        "CONTEXT.md",
        "phases/03_digest/CONTEXT.md",
        "phases/03_digest/phase.yml",
    ]
    assert names(agent) == ["01_pull", "02_compute", "03_digest"], "a proposal moves nothing"

    apply(agent, change)
    assert names(agent) == ["01_pull", "02_clean_up", "03_compute", "04_digest"]
    digest = agent / "phases/04_digest"
    assert "03_compute/output/wow.csv" in (digest / "phase.yml").read_text()
    assert "03_compute/output/wow.csv" in (digest / "CONTEXT.md").read_text()
    assert "03_compute/output/wow.csv" in (agent / "CONTEXT.md").read_text()
    assert "# one cut" in (agent / "phases/01_pull/phase.yml").read_text(), "untouched stays"
    loaded, report = contract.load(agent)
    assert [p.dir_name for p in loaded.phases] == names(agent)
    assert not any("may only read" in line for line in report.errors)


def test_only_files_naming_a_renamed_folder_are_rewritten(tmp_path):
    agent = folder(tmp_path, FILES)
    proposal = propose(agent, Restructure(op="insert", at=3, name="check"))
    assert [(r.old, r.new) for r in proposal.renames] == [("03_digest", "04_digest")]
    assert proposal.rewritten == [], "nothing mentions 03_digest"


def test_moving_swaps_folders_and_keeps_the_order_the_contract_allows(tmp_path):
    files = dict(FILES)
    files["phases/03_digest/phase.yml"] = "outputs: [digest.md]\n"
    agent = folder(tmp_path, files)
    apply(agent, Restructure(op="move", phase="03_digest", at=1))
    assert names(agent) == ["01_digest", "02_pull", "03_compute"]
    assert "02_pull/output/sales.csv" in (agent / "phases/03_compute/phase.yml").read_text()


def test_a_move_that_puts_a_reader_before_what_it_reads_is_refused(tmp_path):
    agent = folder(tmp_path, FILES)
    change = Restructure(op="move", phase="03_digest", at=2)
    proposal = propose(agent, change)
    assert proposal.refused == [
        "03_digest reads 02_compute/output/wow.csv, so it cannot run before 02_compute"
    ]
    with pytest.raises(Refused):
        apply(agent, change)
    assert names(agent) == ["01_pull", "02_compute", "03_digest"]


def test_a_running_or_paused_run_holds_the_order(tmp_path):
    agent = folder(tmp_path, FILES)
    run = layout.run_dir(agent, "20261204T090000-abcdef")
    state.write(run, state.begin(run.name, "weekly", names(agent)))
    proposal = propose(agent, Restructure(op="insert", at=1, name="first"))
    assert proposal.refused and "is paused at 01_pull" in proposal.refused[0]

    finished = state.read(run)
    finished.status, finished.current = "done", ""
    state.write(run, finished)
    assert propose(agent, Restructure(op="insert", at=1, name="first")).refused == []


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (Restructure(op="insert", at=1, name="pull"), "already called pull"),
        (Restructure(op="insert", at=9, name="late"), "outside 1–4"),
        (Restructure(op="insert", at=1, name="Bad/Name"), "cannot name a phase"),
        (Restructure(op="move", phase="09_nothing", at=1), "not a phase of this agent"),
    ],
)
def test_a_change_that_cannot_be_made_is_refused(tmp_path, change, refusal):
    agent = folder(tmp_path, FILES)
    assert any(refusal in line for line in propose(agent, change).refused)


def test_a_new_phase_is_one_that_parses(tmp_path):
    agent = folder(tmp_path, FILES)
    apply(agent, Restructure(op="insert", at=4, name="export"))
    _, report = contract.load(agent)
    assert not any(line.startswith("04_export") for line in report.errors)
    # The default is the Gate, written out so the setting most likely to change is in view.
    assert (agent / "phases/04_export/phase.yml").read_text() == "review: required\n"


def test_deleting_is_not_a_change_this_makes():
    """A Phase is removed in the agent chat, which deletes its files."""
    with pytest.raises(ValueError):
        Restructure.model_validate({"op": "delete", "phase": "01_pull"})
