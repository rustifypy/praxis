"""The canvas's graph: what is drawn is the folder, and the ordering rule is the contract's.

Deterministic like the rest of the Agent tests — a folder on disk in, blocks and connectors out.
Where the canvas could have stated a rule of its own (which block may feed which, whether a
connector is allowed), these tests pin it to the answer `contract.load` gives, because two
statements of one rule are how a canvas comes to draw an Agent that will not run.
"""

import textwrap
from pathlib import Path

from praxis.agents import contract, layout
from praxis.api.agents import canvas


def folder(root: Path, files: dict[str, str]) -> Path:
    agent = root / "weekly"
    for path, text in {"agent.yml": "title: Weekly\n", **files}.items():
        target = agent / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text).lstrip())
    return agent


def drawn(agent: Path) -> dict:
    loaded, report = contract.load(agent)
    return canvas.graph(agent, loaded, report)


PULL = {
    "phases/01_pull/phase.yml": """
        tools: [query]
        inputs:
          - working: brief.md
        outputs: [sales.csv, stores.csv]
        may_be_empty: [stores.csv]
    """,
    "phases/01_pull/CONTEXT.md": "# Phase 01: Pull sales\n\n## Goal\nFetch recent sales.\n",
}
COMPUTE = {
    "phases/02_compute/phase.yml": """
        tools: [python]
        scripts: [wow.py]
        inputs:
          - working: 01_pull/output/sales.csv
        outputs: [wow.csv]
    """,
    "phases/02_compute/wow.py": "print('hi')\n",
    "phases/02_compute/CONTEXT.md": "# Compute week over week\n\nCompare the two weeks.\n",
}
DIGEST = {
    "phases/03_digest/phase.yml": """
        inputs:
          - reference: _config/voice.md
          - working: brief.md
          - working: 02_compute/output/wow.csv
        outputs: [digest.md]
    """,
    "phases/03_digest/CONTEXT.md": "# Write the digest\n\nOne page for a manager.\n",
    "_config/voice.md": "Plain words.\n",
}


def test_every_declared_input_is_one_connector_from_the_port_that_writes_it(tmp_path):
    graph = drawn(folder(tmp_path, PULL | COMPUTE | DIGEST))

    assert [block["id"] for block in graph["phases"]] == ["01_pull", "02_compute", "03_digest"]
    connectors = {(e["source"], e["target"], e["file"], e["kind"]) for e in graph["edges"]}
    assert connectors == {
        ("brief", "01_pull", "brief.md", "working"),
        ("01_pull", "02_compute", "sales.csv", "working"),
        ("ref:_config/voice.md", "03_digest", "_config/voice.md", "reference"),
        ("brief", "03_digest", "brief.md", "working"),
        ("02_compute", "03_digest", "wow.csv", "working"),
    }
    assert not any(edge["problem"] for edge in graph["edges"])

    pull = graph["phases"][0]
    assert pull["outputs"] == [
        {"file": "sales.csv", "may_be_empty": False},
        {"file": "stores.csv", "may_be_empty": True},
    ]
    assert pull["parsed"] and pull["review"] == "required" and pull["tools"] == ["query"]


def test_a_block_feeds_only_the_blocks_the_contract_lets_read_it(tmp_path):
    """`feeds` is what the canvas offers as a drop target, so it is asked of `may_read` — the
    rule `load` refuses with — and never of the browser's idea of "later"."""
    graph = drawn(folder(tmp_path, PULL | COMPUTE | DIGEST))
    feeds = {block["id"]: block["feeds"] for block in graph["phases"]}
    assert feeds == {
        "01_pull": ["02_compute", "03_digest"],
        "02_compute": ["03_digest"],
        "03_digest": [],
    }


def test_a_backward_connector_is_drawn_and_carries_the_refusal_load_gives(tmp_path):
    backward = dict(PULL)
    backward["phases/01_pull/phase.yml"] = """
        inputs:
          - working: 02_compute/output/wow.csv
          - working: notes/today.md
        outputs: [sales.csv]
    """
    agent = folder(tmp_path, backward | COMPUTE)
    graph = drawn(agent)
    _, report = contract.load(agent)

    late, nowhere = [e for e in graph["edges"] if e["target"] == "01_pull"]
    assert late["source"] == "02_compute", "the block exists, so the connector reaches it"
    assert f"01_pull: {late['problem']}" in report.errors
    assert nowhere["source"] == "", "a path naming no block leaves the connector dangling"
    assert nowhere["path"] == "notes/today.md", "and keeps the path, so it can be disconnected"
    assert f"01_pull: {nowhere['problem']}" in report.errors
    assert graph["phases"][0]["errors"] == [
        line for line in report.errors if line.startswith("01_pull")
    ]


def test_a_phase_that_does_not_parse_is_still_a_block_with_its_errors(tmp_path):
    """`load` drops it from `Agent.phases`, which is how the sidebar once said 3 phases while the
    header said 2. The block someone just broke is the one they need to see."""
    broken = dict(COMPUTE)
    broken["phases/02_compute/phase.yml"] = "kind: agent\n"
    graph = drawn(folder(tmp_path, PULL | broken | DIGEST))

    middle = graph["phases"][1]
    assert middle["id"] == "02_compute" and middle["parsed"] is False
    assert middle["title"] == "Compute week over week", "named from its CONTEXT.md all the same"
    assert middle["errors"] and all(line.startswith("02_compute") for line in middle["errors"])
    assert not any(edge["target"] == "02_compute" for edge in graph["edges"])
    assert graph["errors"] == [], "every error names its block, so none is left for the agent"


def test_errors_about_the_whole_agent_stay_off_the_blocks(tmp_path):
    graph = drawn(folder(tmp_path, {"agent.yml": "title: Weekly\n"}))
    assert graph["phases"] == []
    assert graph["errors"] == [
        f"{layout.PHASES}/ holds no NN_name folders, so there is nothing to run"
    ]


def test_a_heading_loses_the_folder_and_number_it_repeats_and_nothing_else():
    assert canvas.heading("01_pull", "# Phase 01: Pull sales\n\nFetch.")[0] == "Pull sales"
    assert canvas.heading("01_pull", "# 01_pull — pull sales\n\nFetch.")[0] == "Pull sales"
    assert canvas.heading("01_pull", "# 1984 report\n\nFetch.")[0] == "1984 report"
    assert canvas.heading("02_compute", "# Phase 02 Compute\n")[0] == "Compute"


def test_a_purpose_under_a_subheading_is_found_and_a_numbered_step_is_not():
    prose = "# Pull\n\n## Steps\n1. Read the brief.\n\n2. Inspect it.\n\n## Goal\nFetch sales.\n"
    assert canvas.heading("01_pull", prose) == ("Pull", "Fetch sales.")


def test_a_bulleted_purpose_loses_each_items_glue_and_nothing_else():
    prose = (
        "# Pull\n\nExtract:\n"
        "- stock per store (on-hand units only),\n"
        "- sales by brand, and\n"
        "- **transfers**.\n"
    )
    assert canvas.heading("01_pull", prose)[1] == (
        "Extract: stock per store (on-hand units only); sales by brand; transfers."
    )


def test_a_connector_to_an_output_its_source_no_longer_declares_is_refused(tmp_path):
    """Asked of the same check `load` refuses with, so the red connector and the error agree."""
    dropped = {
        "phases/02_compute/phase.yml": COMPUTE["phases/02_compute/phase.yml"].replace(
            "outputs: [wow.csv]", "outputs: [other.csv]"
        )
    }
    graph = drawn(folder(tmp_path, PULL | COMPUTE | dropped | DIGEST))
    edge = next(e for e in graph["edges"] if e["file"] == "wow.csv")
    assert "is not one of 02_compute's outputs" in edge["problem"]
    digest = graph["phases"][2]
    assert any(edge["problem"] in line for line in digest["errors"])
