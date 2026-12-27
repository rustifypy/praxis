"""The deterministic half of Agents: the folder, the contract, and a Run's state.

No services and no model here. What is asserted is every refusal an Agent can earn without being
run, the ordering the folder names carry, and the transitions `run.json` records — including
**Stale**, which is the one a person will not notice going wrong.

A real Run needs both a model store and a sandbox, so it is verified by running one.
"""

import asyncio
import json
import textwrap
from pathlib import Path

import pytest

from praxis.agents import contract, layout, state


def build(
    root: Path, phases: dict[str, str], *, agent_yml: str = "title: Weekly\nref: main", **files
) -> Path:
    """An agent folder on disk. `phases` maps `NN_name` to its `phase.yml` body; `files` maps any
    other path in the agent to its contents, so a test names only what it is about."""
    agent = root / "weekly"
    (agent / layout.PHASES).mkdir(parents=True)
    (agent / layout.AGENT_YML).write_text(agent_yml)
    (agent / layout.CONTEXT_MD).write_text("Weekly revenue, start to finish.")
    for dir_name, body in phases.items():
        here = agent / layout.PHASES / dir_name
        here.mkdir(parents=True, exist_ok=True)
        (here / layout.PHASE_YML).write_text(textwrap.dedent(body).strip() + "\n")
    for path, text in files.items():
        target = agent / path.replace("__", "/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return agent


# `output`, `scratch` and the pushed set, for a test that only asks which tools a Phase has.
NOWHERE = (Path("out"), Path("scratch"), set())

MODEL = """
outputs:
  - summary.md
"""


# --- the folder ---------------------------------------------------------------


def test_execution_order_is_the_numbering_not_the_string(tmp_path):
    agent = build(
        tmp_path,
        {"01_pull": MODEL, "02_shape": MODEL, "10_write": MODEL},
        **{
            "phases__01_pull__CONTEXT.md": "Pull it.",
            "phases__02_shape__CONTEXT.md": "Shape it.",
            "phases__10_write__CONTEXT.md": "Write it.",
        },
    )
    assert layout.phase_dirs(agent) == ["01_pull", "02_shape", "10_write"]


def test_numbering_may_have_gaps_so_a_step_can_be_inserted_later(tmp_path):
    """`01, 05, 10` leaves room to add a step without renaming its neighbours. Note what does
    *not* work: `015` is fifteen, so it lands after `02` rather than between `01` and `02`."""
    agent = build(
        tmp_path,
        {"01_pull": MODEL, "05_clean": MODEL, "10_write": MODEL},
        **{
            "phases__01_pull__CONTEXT.md": "Pull.",
            "phases__05_clean__CONTEXT.md": "Clean.",
            "phases__10_write__CONTEXT.md": "Write.",
        },
    )
    assert layout.phase_dirs(agent) == ["01_pull", "05_clean", "10_write"]

    inserted = agent / layout.PHASES / "015_late"
    inserted.mkdir()
    (inserted / layout.PHASE_YML).write_text(MODEL)
    (inserted / layout.CONTEXT_MD).write_text("Late.")
    assert layout.phase_dirs(agent) == ["01_pull", "05_clean", "10_write", "015_late"]


def test_a_folder_that_is_not_a_phase_is_ignored_rather_than_refused(tmp_path):
    agent = build(tmp_path, {"01_pull": MODEL}, **{"phases__01_pull__CONTEXT.md": "Pull."})
    (agent / layout.PHASES / "notes").mkdir()
    assert layout.phase_dirs(agent) == ["01_pull"]


def test_an_input_path_cannot_leave_the_root_it_belongs_to(tmp_path):
    agent, run = tmp_path / "weekly", tmp_path / "weekly" / "runs" / "r1"
    assert layout.resolve_input(agent, run, "reference", "../../etc/passwd") is None
    assert layout.resolve_input(agent, run, "working", "01_pull/../../../x") is None
    resolved = layout.resolve_input(agent, run, "reference", "_config/voice.md")
    assert resolved == agent / "_config" / "voice.md"


def test_the_two_roots_are_different_roots(tmp_path):
    """Reference against the Agent, Working against the Run. The bug this refuses is a Working
    path resolving against the definition, which would read the Agent instead of the work."""
    agent, run = tmp_path / "weekly", tmp_path / "weekly" / "runs" / "r1"
    assert layout.resolve_input(agent, run, "reference", "a.md") == agent / "a.md"
    assert layout.resolve_input(agent, run, "working", "a.md") == run / "a.md"


# --- the contract -------------------------------------------------------------


def test_a_well_formed_agent_loads(tmp_path):
    agent = build(
        tmp_path,
        {
            "01_pull": """
                tools: [query, python]
                outputs:
                  - revenue.csv
                """,
            "02_write": """
                review: none
                inputs:
                  - reference: _config/voice.md
                  - working: 01_pull/output/revenue.csv
                outputs:
                  - summary.md
                """,
        },
        **{
            "phases__01_pull__CONTEXT.md": "Pull revenue.",
            "phases__02_write__CONTEXT.md": "Write it up.",
            "_config__voice.md": "Plain sentences.",
        },
    )
    loaded, report = contract.load(agent)
    assert report.ok, report.errors
    assert loaded is not None
    assert [p.dir_name for p in loaded.phases] == ["01_pull", "02_write"]
    assert loaded.phases[0].spec.review == "required", "the Gate is the default"
    assert loaded.phases[1].spec.inputs[0].kind == "reference"
    assert loaded.phases[1].spec.inputs[1].kind == "working"
    assert loaded.phases[0].prose == "Pull revenue."


def test_a_misspelled_field_names_itself(tmp_path):
    agent = build(
        tmp_path,
        {"01_pull": "revieW: none\n"},
        **{"phases__01_pull__CONTEXT.md": "Pull."},
    )
    _, report = contract.load(agent)
    assert not report.ok
    assert any("revieW" in line for line in report.errors), report.errors


def test_an_unknown_bundle_is_refused(tmp_path):
    agent = build(
        tmp_path,
        {"01_pull": "tools: [query, warehouse]\n"},
        **{"phases__01_pull__CONTEXT.md": "Pull."},
    )
    _, report = contract.load(agent)
    assert not report.ok
    assert any("tools.1" in line for line in report.errors), report.errors


def test_an_input_names_exactly_one_root(tmp_path):
    both = """
        inputs:
          - reference: _config/voice.md
            working: 01_pull/output/x.csv
        """
    agent = build(tmp_path, {"02_write": both}, **{"phases__02_write__CONTEXT.md": "Write."})
    _, report = contract.load(agent)
    assert not report.ok
    assert any("exactly one" in line for line in report.errors), report.errors


def test_a_model_phase_needs_prose_to_run_on(tmp_path):
    agent = build(tmp_path, {"01_pull": MODEL})
    _, report = contract.load(agent)
    assert not report.ok
    assert any(layout.CONTEXT_MD in line for line in report.errors), report.errors


def test_two_phases_cannot_share_a_number(tmp_path):
    agent = build(
        tmp_path,
        {"01_pull": MODEL, "01_fetch": MODEL},
        **{"phases__01_pull__CONTEXT.md": "a", "phases__01_fetch__CONTEXT.md": "b"},
    )
    _, report = contract.load(agent)
    assert not report.ok
    assert any("execution order" in line for line in report.errors), report.errors


@pytest.mark.parametrize(
    ("pull", "refusal"),
    [
        (None, "01_pull, which is not a phase of this agent"),
        ("outputs: [other.csv]\n", "is not one of 01_pull's outputs"),
    ],
)
def test_a_reader_of_a_removed_phase_or_output_is_refused(tmp_path, pull, refusal):
    """A Phase deleted, or an output dropped, while a later Phase still reads it: caught when the
    Agent is checked, not when a Run reaches the reader and finds nothing there."""
    phases = {
        "02_write": """
            inputs:
              - working: 01_pull/output/revenue.csv
            outputs: [summary.md]
            """
    }
    context = {"phases__02_write__CONTEXT.md": "b"}
    if pull is not None:
        phases["01_pull"] = pull
        context["phases__01_pull__CONTEXT.md"] = "a"
    _, report = contract.load(build(tmp_path, phases, **context))
    assert any(refusal in line for line in report.errors), report.errors


def test_a_missing_reference_is_refused_but_a_missing_working_input_is_not(tmp_path):
    """The split that lets this run on every write: a Reference is part of the definition and is
    either there now or the Agent is broken now. A Working input names a file no Run has made yet.
    """
    agent = build(
        tmp_path,
        {
            "01_pull": "outputs: [revenue.csv]\n",
            "02_write": """
                inputs:
                  - working: 01_pull/output/revenue.csv
                outputs: [summary.md]
                """,
        },
        **{"phases__01_pull__CONTEXT.md": "a", "phases__02_write__CONTEXT.md": "b"},
    )
    _, report = contract.load(agent)
    assert report.ok, report.errors

    agent = build(
        tmp_path / "no-ref",
        {"01_pull": "inputs:\n  - reference: _config/gone.md\n"},
        **{"phases__01_pull__CONTEXT.md": "a"},
    )
    _, report = contract.load(agent)
    assert not report.ok
    assert any("gone.md" in line for line in report.errors), report.errors


def test_a_working_input_cannot_come_from_a_later_phase(tmp_path):
    agent = build(
        tmp_path,
        {
            "01_pull": """
                inputs:
                  - working: 02_write/output/summary.md
                """,
            "02_write": MODEL,
        },
        **{"phases__01_pull__CONTEXT.md": "a", "phases__02_write__CONTEXT.md": "b"},
    )
    _, report = contract.load(agent)
    assert not report.ok
    assert any("does not run before" in line for line in report.errors), report.errors


def test_the_brief_is_a_working_input_like_any_other(tmp_path):
    agent = build(
        tmp_path,
        {"01_pull": f"inputs:\n  - working: {layout.BRIEF_MD}\noutputs: [a.md]\n"},
        **{"phases__01_pull__CONTEXT.md": "a"},
    )
    _, report = contract.load(agent)
    assert report.ok, report.errors


def test_an_agent_with_no_phases_has_nothing_to_run(tmp_path):
    agent = build(tmp_path, {})
    _, report = contract.load(agent)
    assert not report.ok
    assert any("nothing to run" in line for line in report.errors), report.errors


def test_declaring_no_outputs_warns_and_does_not_refuse(tmp_path):
    context = {"phases__01_pull__CONTEXT.md": "a"}
    agent = build(tmp_path, {"01_pull": "review: required\n"}, **context)
    _, report = contract.load(agent)
    assert report.ok, report.errors
    assert any("hands nothing" in line for line in report.warnings), report.warnings


# --- a Run's state -----------------------------------------------------------


def test_a_run_begins_at_phase_one_with_everything_pending():
    run = state.begin("r1", "weekly", ["01_pull", "02_write"])
    assert run.status == "paused", "nothing is running until someone advances it"
    assert run.waiting == "", "paused before Phase one, which is not a Gate"
    assert run.current == "01_pull"
    assert [p.status for p in run.phases] == ["pending", "pending"]


def test_run_state_survives_a_round_trip(tmp_path):
    run = state.begin("r1", "weekly", ["01_pull", "02_write"])
    run.status, run.waiting = "paused", "gate"
    state.write(tmp_path, run)
    assert (tmp_path / layout.RUN_JSON).is_file()
    read_back = state.read(tmp_path)
    assert read_back is not None
    assert (read_back.waiting, read_back.current) == ("gate", "01_pull")


def test_an_unreadable_run_folder_reads_as_none_rather_than_raising(tmp_path):
    assert state.read(tmp_path) is None
    (tmp_path / layout.RUN_JSON).write_text("{not json")
    assert state.read(tmp_path) is None


def test_re_running_a_phase_makes_only_later_done_phases_stale():
    run = state.begin("r1", "weekly", ["01_pull", "02_shape", "03_write"])
    for phase in run.phases:
        phase.status = "done"
    changed = state.mark_stale_after(run, "01_pull")
    assert changed == ["02_shape", "03_write"]
    assert run.phase("01_pull").status == "done", "the Phase re-run is not itself stale"
    assert [p.status for p in run.phases] == ["done", "stale", "stale"]


def test_stale_does_not_touch_a_phase_that_produced_nothing():
    run = state.begin("r1", "weekly", ["01_pull", "02_shape", "03_write"])
    run.phase("01_pull").status = "done"
    run.phase("02_shape").status = "failed"
    changed = state.mark_stale_after(run, "01_pull")
    assert changed == []
    assert [p.status for p in run.phases] == ["done", "failed", "pending"]


# --- the event log ------------------------------------------------------------


async def test_a_runs_events_are_a_jsonl_file_and_not_a_row(tmp_path):
    from praxis.agents import events as agent_events
    from praxis.core.events import Event

    append = agent_events.sink(tmp_path)
    await append("01_pull", Event(type="user", data={"text": "go"}))
    await append("01_pull", Event(type="tool_start", data={"tool": "run_query"}))

    lines = agent_events.read(tmp_path)
    assert [line["type"] for line in lines] == ["user", "tool_start"]
    assert [line["seq"] for line in lines] == [1, 2], "seq counted from the file, not memory"
    assert all(line["turn_id"] == "01_pull" for line in lines)


async def test_a_half_written_line_does_not_lose_the_history_above_it(tmp_path):
    """A reader can arrive while a Phase is appending. The Run's history is worth more than
    strictness about its last byte."""
    from praxis.agents import events as agent_events
    from praxis.core.events import Event

    await agent_events.sink(tmp_path)("01_pull", Event(type="user", data={"text": "go"}))
    with (tmp_path / layout.EVENTS_JSONL).open("a") as handle:
        handle.write('{"type": "tool_st')
    assert [line["type"] for line in agent_events.read(tmp_path)] == ["user"]


# --- the Phase's prompt -------------------------------------------------------


def phase_of(dir_name: str, spec: str, prose: str) -> contract.Phase:
    parsed = contract.PhaseSpec.model_validate(__import__("yaml").safe_load(spec))
    return contract.Phase(1, dir_name, Path(dir_name), parsed, prose)


def agent_of() -> contract.Agent:
    return contract.Agent(
        "weekly", Path("weekly"), contract.AgentSpec(title="Weekly", ref="main"), "Revenue, weekly."
    )


def test_reference_material_is_inlined_and_tabular_working_material_is_not():
    from praxis.agents import prompt

    phase = phase_of("02_write", "outputs: [summary.md]\n", "Write it up.")
    material = prompt.Material(
        references=[("_config/voice.md", "Plain sentences. No adjectives.")],
        working_text=[("brief.md", "Focus on the EU region.")],
        working_shapes=["### revenue.csv — 2,100 rows x 3 columns"],
    )
    built = prompt.build(agent_of(), phase, material)

    assert "No adjectives." in built, "a rule half-quoted is a rule changed"
    assert "Focus on the EU region." in built
    assert "### revenue.csv" in built
    # This phase asked for no bundles, so it is told the shape is all it gets — see
    # `test_a_phase_that_cannot_run_code_is_not_told_to_read_the_file`.
    assert "cannot open the files" in built
    assert "summary.md" in built
    assert "Write it up." in built
    assert "Revenue, weekly." in built


def test_an_empty_section_says_so_rather_than_being_omitted():
    """Absence is information: a Phase with no reference material has no rules to follow, which
    is different from rules that went missing on the way to the prompt."""
    from praxis.agents import prompt

    phase = phase_of("01_pull", "review: required\n", "Pull it.")
    built = prompt.build(agent_of(), phase, prompt.Material())
    assert "no reference material" in built
    assert "from its instructions alone" in built
    assert "declares no outputs" in built


def test_a_cut_reference_file_is_declared_in_the_prompt():
    from praxis.agents import prompt

    truncated: list[str] = []
    text = prompt.clip("x" * (prompt.INLINE_LIMIT + 500), "_config/huge.md", truncated)
    assert len(text) == prompt.INLINE_LIMIT
    assert truncated == ["_config/huge.md"]

    phase = phase_of("01_pull", "review: required\n", "Pull.")
    built = prompt.build(
        agent_of(),
        phase,
        prompt.Material(references=[("_config/huge.md", text)], truncated=truncated),
    )
    assert "_config/huge.md was longer" in built


# --- write_output -------------------------------------------------------------


async def test_write_output_refuses_a_filename_the_phase_did_not_declare(tmp_path):
    """The declaration is the contract the next Phase's inputs were written against. A near-miss
    filename would leave the Phase looking successful and the Phase after it reading nothing."""
    from praxis.agents import tools
    from praxis.llm_turn.session import Session

    phase = phase_of("02_write", "outputs: [summary.md]\n", "Write.")
    session = Session(catalog=None, client=None)
    built = tools.build_phase_tools(session, phase, tmp_path, tmp_path / "scratch", set())
    write_output = next(t for t in built if t.name == "write_output")

    said = await write_output.ainvoke({"filename": "summary.markdown", "text": "hi"})
    assert "not one of this Phase's declared outputs" in said
    assert "summary.md" in said
    assert not (tmp_path / "summary.markdown").exists()

    said = await write_output.ainvoke({"filename": "summary.md", "text": "The number went up."})
    assert "Wrote summary.md" in said
    assert (tmp_path / "summary.md").read_text() == "The number went up."


def test_a_phase_gets_only_the_bundles_it_asked_for():
    from praxis.agents import tools
    from praxis.llm_turn.session import Session

    session = Session(catalog=None, client=None)
    prose_only = phase_of("02_write", "outputs: [a.md]\n", "Write.")
    assert [t.name for t in tools.build_phase_tools(session, prose_only, *NOWHERE)] == [
        "write_output",
        "load_grounding",
    ], "write_output and load_grounding are in no Bundle, and every model Phase has both"

    with_python = phase_of("01_pull", "tools: [python]\noutputs: [a.md]\n", "Pull.")
    named = {t.name for t in tools.build_phase_tools(session, with_python, *NOWHERE)}
    assert named == {"write_output", "load_grounding", "run_python"}
    assert "extract" not in named, "a Phase that did not ask for query cannot reach the warehouse"

    with_query = phase_of("01_pull", "tools: [query]\noutputs: [a.csv]\n", "Pull.")
    named = {t.name for t in tools.build_phase_tools(session, with_query, *NOWHERE)}
    assert named == {
        "write_output",
        "load_grounding",
        "search_model",
        "extract",
        "explain_last_query",
    }
    assert "run_query" not in named, "a Phase's query result goes to a file, never into a reply"


# --- one Run at a time -------------------------------------------------------


def test_a_second_run_of_one_agent_is_refused_while_the_first_holds_the_lock(tmp_path):
    from praxis.agents import runner

    with runner.hold(tmp_path):
        try:
            with runner.hold(tmp_path):
                raise AssertionError("two runs of one agent held the lock at once")
        except runner.Busy:
            pass
    # Released, so the next Run proceeds.
    with runner.hold(tmp_path):
        pass


def test_begin_refuses_a_broken_agent_before_making_a_run_folder(tmp_path, monkeypatch):
    from praxis.agents import runner
    from praxis.core.config import settings

    monkeypatch.setattr(settings, "agents_dir", str(tmp_path))
    build(tmp_path, {"01_pull": MODEL})  # no CONTEXT.md, so the model Phase cannot run

    run, report = runner.begin("weekly", "this week")
    assert run is None
    assert not report.ok
    assert not (tmp_path / "weekly" / layout.RUNS).exists(), (
        "no folder for an Agent that cannot run"
    )


def test_begin_writes_the_brief_and_a_run_at_phase_one(tmp_path, monkeypatch):
    from praxis.agents import runner
    from praxis.core.config import settings

    monkeypatch.setattr(settings, "agents_dir", str(tmp_path))
    build(
        tmp_path,
        {"01_pull": MODEL, "02_write": MODEL},
        **{"phases__01_pull__CONTEXT.md": "a", "phases__02_write__CONTEXT.md": "b"},
    )

    run, report = runner.begin("weekly", "Focus on the EU region.")
    assert report.ok, report.errors
    assert run is not None and run.current == "01_pull"

    run_folder = tmp_path / "weekly" / layout.RUNS / run.id
    assert (run_folder / layout.BRIEF_MD).read_text() == "Focus on the EU region."
    assert state.read(run_folder).current == "01_pull"
    assert runner.agents() == ["weekly"]


# --- what a definition file is ------------------------------------------------


def test_only_the_definition_is_writable_and_a_runs_path_never_is():
    """The line between an Agent's definition and the record of what ran. A Run's artifacts *are*
    editable, but at a Gate and through the route that knows which Phase is paused — not as a
    file in the Agent, which would let a Phase's output be rewritten while a later Phase read it.
    """
    assert layout.writable("agent.yml") == ""
    assert layout.writable("CONTEXT.md") == ""
    assert layout.writable("_config/voice.md") == ""
    assert layout.writable("phases/01_pull/phase.yml") == ""
    assert layout.writable("phases/01_pull/CONTEXT.md") == ""
    assert layout.writable("phases/01_pull/fetch.py") == ""
    assert layout.writable("phases/01_pull/references/structure.md") == ""

    assert "record of what ran" in layout.writable("runs/r1/01_pull/output/a.md")
    assert "record of what ran" in layout.writable("chat.json")
    assert "record of what ran" in layout.writable("run.lock")


def test_a_path_that_is_not_part_of_an_agent_says_which_shape_it_wanted():
    assert "'.' or '..'" in layout.writable("phases/01_pull/../../etc/passwd")
    assert "not one of the agent's own files" in layout.writable("notes.md")
    assert "is not part of an agent" in layout.writable("output/a.md")
    assert "NN_name" in layout.writable("phases/pull/phase.yml")
    assert "is a folder, not a file" in layout.writable("phases/01_pull")
    assert "not something a phase holds" in layout.writable("phases/01_pull/notes.txt")
    assert layout.writable("") != ""
    assert layout.writable("/etc/passwd") != ""


# --- which artifact may be edited, and when -----------------------------------


def gated(current: str, statuses: dict[str, str]) -> state.RunState:
    run = state.begin("r1", "weekly", list(statuses))
    for name, status in statuses.items():
        run.phase(name).status = status
    run.current, run.status, run.waiting = current, "paused", "gate"
    return run


def test_only_the_phase_at_the_gate_may_be_edited():
    from praxis.api.agents import controller

    run = gated("02_write", {"01_pull": "done", "02_write": "pending"})
    assert controller.editable_phase(run) == "01_pull"

    run.waiting = ""
    run.status = "running"
    assert controller.editable_phase(run) == "", "nothing is editable while a phase is running"

    done = state.begin("r1", "weekly", ["01_pull"])
    done.status = "done"
    assert controller.editable_phase(done) == "", "a finished run has no gate"


def test_editing_an_artifact_is_refused_unless_the_run_is_paused_at_that_phase(tmp_path):
    from fastapi import HTTPException

    from praxis.api.agents import controller

    run = gated("02_write", {"01_pull": "done", "02_write": "pending"})
    target = controller.artifact(tmp_path, run, "01_pull/output/summary.md", writing=True)
    assert target == tmp_path / "01_pull" / "output" / "summary.md"

    for path, expected in [
        # Two different mistakes, so two different refusals — a later phase has not run, an
        # earlier one has already been read. Saying the wrong one sends a person looking in the
        # wrong place.
        ("02_write/output/a.md", "has not run yet"),
        ("01_pull/scratch/chart.png", "not a phase's output"),
        ("../../etc/passwd", "outside the run folder"),
    ]:
        try:
            controller.artifact(tmp_path, run, path, writing=True)
            raise AssertionError(f"{path} was allowed")
        except HTTPException as exc:
            assert expected in str(exc.detail), (path, exc.detail)

    three = gated("03_ship", {"01_pull": "done", "02_write": "done", "03_ship": "pending"})
    try:
        controller.artifact(tmp_path, three, "01_pull/output/summary.md", writing=True)
        raise AssertionError("edited a phase a later one had already read")
    except HTTPException as exc:
        assert "already been read by the phase after it" in str(exc.detail), exc.detail

    running = gated("02_write", {"01_pull": "done", "02_write": "pending"})
    running.waiting, running.status = "", "running"
    try:
        controller.artifact(tmp_path, running, "01_pull/output/summary.md", writing=True)
        raise AssertionError("edited an artifact while a phase was running")
    except HTTPException as exc:
        assert "not paused at a gate" in str(exc.detail)


def test_the_latest_symlink_does_not_make_a_run_appear_twice(tmp_path, monkeypatch):
    """`runs/latest` points at a real Run directory, so anything counting `is_dir()` folders finds
    the newest Run under both names. Found by a route test asserting a list of one."""
    from praxis.agents import runner
    from praxis.core.config import settings

    monkeypatch.setattr(settings, "agents_dir", str(tmp_path))
    build(tmp_path, {"01_pull": MODEL}, **{"phases__01_pull__CONTEXT.md": "Pull."})

    first, report = runner.begin("weekly", "one")
    assert report.ok, report.errors
    agent = tmp_path / "weekly"
    if not (agent / layout.RUNS / layout.LATEST).is_symlink():
        pytest.skip("this filesystem would not make the symlink")
    assert layout.run_ids(agent) == [first.id]


def test_a_phase_that_cannot_run_code_is_not_told_to_read_the_file():
    """Found on the first real run. A phase with a tabular working input and no `python` bundle
    was told to "read them with run_python" — an instruction it has no tool for, and a model given
    an impossible instruction works around it silently."""
    from praxis.agents import prompt

    material = prompt.Material(working_shapes=["### revenue.csv — 2,100 rows x 3 columns"])
    with_python = phase_of("02_x", "tools: [python]\noutputs: [a.md]\n", "Do it.")
    assert "read them with `run_python`" in prompt.build(agent_of(), with_python, material)

    prose_only = phase_of("02_x", "outputs: [a.md]\n", "Do it.")
    built = prompt.build(agent_of(), prose_only, material)
    assert "cannot open the files" in built
    assert "run_python" not in built, "a phase without the bundle must not be sent to the tool"


async def test_write_output_refuses_an_empty_declared_output(tmp_path):
    """A Phase that writes an empty declared output looks like it succeeded and produced nothing.
    A model told not to re-type a CSV a tool already made may call `write_output` with an empty
    string instead of not calling it. Refused here, so the artifact's correctness does not rest
    on the sandbox's copy overwriting the file.
    """
    from praxis.agents import tools
    from praxis.llm_turn.session import Session

    phase = phase_of("01_pull", "outputs: [revenue.csv]\n", "Pull.")
    built = tools.build_phase_tools(
        Session(catalog=None, client=None), phase, tmp_path, tmp_path / "scratch", set()
    )
    write_output = next(t for t in built if t.name == "write_output")

    for empty in ("", "   \n\t"):
        said = await write_output.ainvoke({"filename": "revenue.csv", "text": empty})
        assert "would be empty" in said
        assert "do not call write_output for it at all" in said
        assert not (tmp_path / "revenue.csv").exists()


# --- extract: a Phase's query goes to a file ----------------------------------


def paged(cube, rows: list[dict]) -> None:
    """Make the fake answer `limit` and `offset` the way Cube does, over a fixed result."""
    from praxis.modelstore.client import LoadResult

    async def load(query):
        cube.loaded.append(query.to_payload())
        window = rows[query.offset : query.offset + query.limit]
        return LoadResult(rows=window, duration_ms=1, resolved_ranges={})

    cube.load = load


STATUSES = [{"orders.status": f"s{i:02}", "orders.count": i} for i in range(25)]
BY_STATUS = {"measures": ["orders.count"], "dimensions": ["orders.status"]}


class FakeSandbox:
    def __init__(self):
        self.uploaded: list[tuple[str, bytes]] = []
        self.read_paths: list[str] = []
        self.files: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def listing(self, workspace):
        return list(self.files), []

    async def delete(self, workspace, path):
        self.files.remove(path)

    async def upload(self, workspace, filename, data):
        body = data if isinstance(data, bytes) else data.read()
        self.uploaded.append((filename, body))
        self.files.append(f"uploads/{filename}")
        profile = {"path": f"uploads/{filename}", "rows": 25, "columns": [], "note": "profiled"}
        return {"path": f"uploads/{filename}", "profile": profile}

    async def read(self, workspace, path):
        self.read_paths.append(path)
        return b"data", path


def with_sandbox(monkeypatch, module, fake: FakeSandbox | None):
    """`fake` stands in for the service; `None` is a sandbox that does not answer."""
    from praxis.sandbox import SandboxError

    async def opened(*args, **kwargs):
        if fake is None:
            raise SandboxError("no sandbox is configured for this deployment")
        return fake

    monkeypatch.setattr(module, "open_sandbox", opened)


def extract_phase(catalog, cube, tmp_path, outputs="[orders.csv]"):
    from praxis.agents import tools
    from praxis.llm_turn.session import Session

    phase = phase_of("01_pull", f"tools: [query]\noutputs: {outputs}\n", "Pull.")
    pushed: set[str] = set()
    built = tools.build_phase_tools(
        Session(catalog=catalog, client=cube),
        phase,
        tmp_path / "output",
        tmp_path / "scratch",
        pushed,
    )
    return {t.name: t for t in built}, pushed


async def test_pages_read_by_offset_under_a_total_order_and_stop_at_a_short_page(catalog, cube):
    """Cube answers at most 50,000 rows to one request, so a larger result is read by offset —
    safe only if no row can move between pages. A measure can tie, so the dimensions follow it."""
    from praxis.modelstore import gate

    paged(cube, STATUSES)
    asked = {**BY_STATUS, "order": {"orders.count": "desc"}}
    checked = await gate.check(asked, catalog, cube, 10)
    got = [page async for page in gate.pages(checked, cube, 10, 1_000)]

    assert [len(page) for page in got] == [10, 10, 5]
    assert [query["offset"] for query in cube.loaded] == [0, 10, 20]
    assert cube.loaded[0]["order"] == {"orders.count": "desc", "orders.status": "asc"}


async def test_pages_stop_at_the_most_asked_for(catalog, cube):
    from praxis.modelstore import gate

    paged(cube, STATUSES)
    checked = await gate.check(BY_STATUS, catalog, cube, 10)
    got = [page async for page in gate.pages(checked, cube, 10, 15)]
    assert [len(page) for page in got] == [10, 5]
    assert cube.loaded[-1]["limit"] == 5


async def test_extract_writes_every_row_and_shows_the_model_only_the_shape(
    catalog, cube, tmp_path, monkeypatch
):
    """The point of the tool: past the chat's 5,000-row cap, and with no rows in the reply
    beyond the few a shape shows."""
    from praxis.agents import tools
    from praxis.modelstore import gate

    monkeypatch.setattr(gate, "PAGE_ROWS", 10)
    with_sandbox(monkeypatch, tools, None)
    paged(cube, STATUSES)
    built, _ = extract_phase(catalog, cube, tmp_path)

    said = await built["extract"].ainvoke({"query": BY_STATUS, "filename": "orders.csv"})

    written = (tmp_path / "output" / "orders.csv").read_text().splitlines()
    assert written[0] == "orders.status,orders.count"
    assert len(written) == 1 + len(STATUSES)
    assert "25 rows" in said
    assert "s00" in said, "the head of the file is part of its shape"
    assert "s24" not in said, "a row past the head reached the model"
    assert "0 distinct" not in said, "the portal's own profile counts nothing it did not count"


async def test_extract_past_the_ceiling_writes_nothing(catalog, cube, tmp_path, monkeypatch):
    """A file cut at the ceiling looks finished, and the next Phase would read it as the whole
    result."""
    from praxis.agents import tools
    from praxis.core.config import settings
    from praxis.modelstore import gate

    monkeypatch.setattr(gate, "PAGE_ROWS", 10)
    monkeypatch.setattr(settings, "agent_max_rows", 20)
    with_sandbox(monkeypatch, tools, None)
    paged(cube, STATUSES)
    built, _ = extract_phase(catalog, cube, tmp_path)

    said = await built["extract"].ainvoke({"query": BY_STATUS, "filename": "orders.csv"})
    assert "more than 20 rows" in said
    assert not (tmp_path / "output" / "orders.csv").exists()


async def test_an_undeclared_extract_lands_in_scratch(catalog, cube, tmp_path, monkeypatch):
    from praxis.agents import tools

    with_sandbox(monkeypatch, tools, None)
    paged(cube, STATUSES)
    built, _ = extract_phase(catalog, cube, tmp_path)

    said = await built["extract"].ainvoke({"query": BY_STATUS, "filename": "detail.csv"})
    assert (tmp_path / "scratch" / "detail.csv").is_file()
    assert not (tmp_path / "output" / "detail.csv").exists()
    assert "not a declared output" in said


async def test_extract_refuses_a_path_for_a_filename(catalog, cube, tmp_path, monkeypatch):
    from praxis.agents import tools

    with_sandbox(monkeypatch, tools, None)
    built, _ = extract_phase(catalog, cube, tmp_path)
    for bad in ("../orders.csv", "out/orders.csv", "orders.txt", ".hidden.csv"):
        said = await built["extract"].ainvoke({"query": BY_STATUS, "filename": bad})
        assert "plain filename" in said
    assert not cube.loaded, "nothing may be queried for a name that will be refused"


async def test_extract_hands_the_file_to_the_sandbox_and_records_the_path(
    catalog, cube, tmp_path, monkeypatch
):
    """The sandbox's profile is the one a later Phase sees for the same file, so the model sees
    one shape for it throughout. The path goes in `pushed` so `_collect` does not copy it back."""
    from praxis.agents import tools

    fake = FakeSandbox()
    fake.files.append("uploads/orders.csv")  # an earlier extract of the same name
    with_sandbox(monkeypatch, tools, fake)
    paged(cube, STATUSES)
    built, pushed = extract_phase(catalog, cube, tmp_path)

    said = await built["extract"].ainvoke({"query": BY_STATUS, "filename": "orders.csv"})
    assert pushed == {"uploads/orders.csv"}
    assert fake.files == ["uploads/orders.csv"], "the old copy must go, or the new one is renamed"
    assert fake.uploaded[0][1] == (tmp_path / "output" / "orders.csv").read_bytes()
    assert "(profiled)" in said


async def test_no_extract_event_carries_a_row(catalog, cube, tmp_path, monkeypatch):
    """The Run's log is not where data is read: no `preview`, so the browser draws no table."""
    from praxis.agents import tools
    from praxis.llm_turn.tools import trace

    captured: list[dict] = []
    monkeypatch.setattr(trace, "emit", lambda event: captured.append(event.model_dump()))
    with_sandbox(monkeypatch, tools, None)
    paged(cube, STATUSES)
    built, _ = extract_phase(catalog, cube, tmp_path)

    await built["extract"].ainvoke({"query": BY_STATUS, "filename": "orders.csv"})
    ends = [e for e in captured if e["type"] == "tool_end" and e["data"]["tool"] == "extract"]
    assert ends and ends[0]["data"]["ok"] and ends[0]["data"]["rows_total"] == 25
    for event in captured:
        extra = set(event["data"]) - tools.EVENT_KEYS
        assert not extra, f"an extract event carried {extra}"
        assert "s07" not in str(event["data"]), "an event carried a row"


async def test_write_output_cannot_replace_an_extract(catalog, cube, tmp_path, monkeypatch):
    """The extract came through Cube. Nothing a model types may take its place."""
    from praxis.agents import tools

    with_sandbox(monkeypatch, tools, None)
    paged(cube, STATUSES)
    built, _ = extract_phase(catalog, cube, tmp_path)

    await built["extract"].ainvoke({"query": BY_STATUS, "filename": "orders.csv"})
    before = (tmp_path / "output" / "orders.csv").read_text()
    said = await built["write_output"].ainvoke({"filename": "orders.csv", "text": "a,b\n1,2\n"})
    assert "written by extract" in said
    assert (tmp_path / "output" / "orders.csv").read_text() == before


async def test_collect_does_not_copy_back_what_the_portal_sent(tmp_path, monkeypatch):
    """An extract is already in `output/`. Downloading it again moves a large file twice."""
    from praxis.agents import runner

    fake = FakeSandbox()
    fake.files = ["uploads/orders.csv", "chart.png"]
    with_sandbox(monkeypatch, runner, fake)
    phase = phase_of("01_pull", "tools: [query]\noutputs: [orders.csv]\n", "Pull.")

    await runner._collect(
        "agent-weekly-1", phase, tmp_path / "output", tmp_path / "scratch", {"uploads/orders.csv"}
    )
    assert fake.read_paths == ["chart.png"]
    assert (tmp_path / "scratch" / "chart.png").is_file()


async def test_a_phase_whose_stream_is_closed_is_failed_not_left_running(tmp_path, monkeypatch):
    """A closed tab cancels the Run's generator from outside. Before this, `run.json` kept saying
    `running` for a Run nobody was running, and the page showed it as still going."""
    from praxis.agents import runner
    from praxis.core.events import Event

    with_sandbox(monkeypatch, runner, None)

    async def endless(*args, **kwargs):
        yield Event(type="thinking", data={"text": "…"})
        await asyncio.sleep(3600)
        yield Event(type="done", data={})

    monkeypatch.setattr(runner, "_model_phase", endless)
    phase = phase_of("01_pull", "outputs: [a.md]\n", "Pull.")
    current = state.begin("r1", "weekly", ["01_pull"])
    stream = runner._one_phase(agent_of(), phase, tmp_path, current, _ignore, None, None)

    await stream.__anext__()
    await stream.aclose()

    written = state.read(tmp_path)
    assert written.status == "failed"
    assert written.phase("01_pull").status == "failed"
    assert "stopped before it finished" in written.phase("01_pull").error


async def _ignore(turn_id, event):
    return None


async def test_a_declared_csv_with_only_a_header_fails_the_phase(tmp_path, monkeypatch):
    """An agent that cannot find its data may write a header-only `routes.csv`; passing it would
    let the next Phase read it as "there are no routes"."""
    from praxis.agents import runner

    with_sandbox(monkeypatch, runner, None)

    async def header_only(agent, phase, output, *args, **kwargs):
        (output / "routes.csv").write_text("route_id,origin,destination\n\n")
        (output / "notes.md").write_text("")
        return
        yield

    monkeypatch.setattr(runner, "_model_phase", header_only)
    phase = phase_of("01_pull", "outputs: [routes.csv, notes.md]\n", "Pull.")
    current = state.begin("r1", "weekly", ["01_pull"])
    said = [
        e
        async for e in runner._one_phase(agent_of(), phase, tmp_path, current, _ignore, None, None)
    ]

    record = state.read(tmp_path).phase("01_pull")
    assert record.status == "failed"
    assert record.error == "declared output has no rows: routes.csv"
    assert said[-1].type == "error", "the failure reaches the stream, not only run.json"


async def test_a_declared_csv_with_one_row_passes(tmp_path, monkeypatch):
    from praxis.agents import runner

    with_sandbox(monkeypatch, runner, None)

    async def one_row(agent, phase, output, *args, **kwargs):
        (output / "routes.csv").write_text("route_id\nR1\n")
        return
        yield

    monkeypatch.setattr(runner, "_model_phase", one_row)
    phase = phase_of("01_pull", "outputs: [routes.csv]\n", "Pull.")
    current = state.begin("r1", "weekly", ["01_pull"])
    [e async for e in runner._one_phase(agent_of(), phase, tmp_path, current, _ignore, None, None)]
    assert state.read(tmp_path).phase("01_pull").status == "done"


def test_may_be_empty_names_only_declared_outputs(tmp_path):
    agent = build(
        tmp_path,
        {"01_plan": "outputs: [plan.csv]\nmay_be_empty: [plan.cvs]\n"},
        **{"phases__01_plan__CONTEXT.md": "Plan."},
    )
    _, report = contract.load(agent)
    assert not report.ok
    assert any("may_be_empty names plan.cvs" in line for line in report.errors)


async def test_an_output_allowed_to_be_empty_passes_with_only_a_header(tmp_path, monkeypatch):
    """A transfer plan when no store is short: no rows is the right answer, declared as such."""
    from praxis.agents import runner

    with_sandbox(monkeypatch, runner, None)

    async def nothing_to_move(agent, phase, output, *args, **kwargs):
        (output / "plan.csv").write_text("origin,destination,units\n")
        return
        yield

    monkeypatch.setattr(runner, "_model_phase", nothing_to_move)
    phase = phase_of("01_plan", "outputs: [plan.csv]\nmay_be_empty: [plan.csv]\n", "Plan.")
    current = state.begin("r1", "weekly", ["01_plan"])
    [e async for e in runner._one_phase(agent_of(), phase, tmp_path, current, _ignore, None, None)]
    assert state.read(tmp_path).phase("01_plan").status == "done"


# --- prepared work: queries and scripts written with the Agent -----------------

PREPARED = """
tools: [query, python]
queries: [by_status.json]
scripts: [shape.py]
outputs: [by_status.csv]
"""
BY_STATUS_JSON = '{"measures": ["orders.count"], "dimensions": ["orders.status"]}'


def prepared_agent(root: Path, **files) -> Path:
    return build(
        root,
        {"01_pull": PREPARED},
        **{
            "phases__01_pull__CONTEXT.md": "Pull orders by status.",
            "phases__01_pull__queries__by_status.json": BY_STATUS_JSON,
            "phases__01_pull__shape.py": "print('shaped')\n",
            **files,
        },
    )


def test_a_phase_with_prepared_work_loads(tmp_path):
    _, report = contract.load(prepared_agent(tmp_path))
    assert report.ok, report.errors


def test_prepared_work_that_is_not_there_is_refused(tmp_path):
    agent = prepared_agent(tmp_path)
    (agent / "phases/01_pull/shape.py").unlink()
    (agent / "phases/01_pull/queries/by_status.json").unlink()
    _, report = contract.load(agent)
    assert any("script shape.py" in line for line in report.errors)
    assert any("query queries/by_status.json is not there" in line for line in report.errors)


def test_a_prepared_query_that_is_not_a_cube_query_is_refused(tmp_path):
    agent = prepared_agent(
        tmp_path, **{"phases__01_pull__queries__by_status.json": '{"measure": 1}'}
    )
    _, report = contract.load(agent)
    assert any("by_status.json is not a Cube query" in line for line in report.errors)


def test_prepared_work_needs_the_bundle_that_runs_it(tmp_path):
    no_python = "tools: [query]\nscripts: [shape.py]\noutputs: [a.csv]\n"
    agent = build(tmp_path, {"01_pull": no_python}, **{"phases__01_pull__CONTEXT.md": "Pull."})
    _, report = contract.load(agent)
    assert any("'scripts:' needs the python Bundle" in line for line in report.errors)


def test_a_prepared_query_is_a_writable_definition_file():
    assert layout.writable("phases/01_pull/queries/by_status.json") == ""
    assert layout.writable("phases/01_pull/queries/notes.txt")
    assert layout.writable("phases/01_pull/queries/deep/a.json")


def test_the_prompt_hands_over_the_prepared_work_whole():
    from praxis.agents import prompt

    phase = phase_of("01_pull", PREPARED, "Pull.")
    material = prompt.Material(
        queries=[("by_status.json", BY_STATUS_JSON)], scripts=[("shape.py", "print('shaped')")]
    )
    built = prompt.build(agent_of(), phase, material)
    assert '`extract_prepared("by_status.json")` writes by_status.csv' in built
    assert '`run_prepared("shape.py")`' in built
    assert "print('shaped')" in built, "the model reads a script to judge that it fits"
    assert "# Prepared work" not in prompt.build(agent_of(), phase, prompt.Material())


async def test_extract_prepared_runs_the_stored_query_into_its_named_file(
    catalog, cube, tmp_path, monkeypatch
):
    from praxis.agents import prompt, tools
    from praxis.llm_turn.session import Session

    with_sandbox(monkeypatch, tools, None)
    paged(cube, STATUSES)
    phase = phase_of("01_pull", PREPARED, "Pull.")
    material = prompt.Material(queries=[("by_status.json", BY_STATUS_JSON)])
    built = {
        t.name: t
        for t in tools.build_phase_tools(
            Session(catalog=catalog, client=cube),
            phase,
            tmp_path / "output",
            tmp_path / "scratch",
            set(),
            material,
        )
    }

    said = await built["extract_prepared"].ainvoke({"name": "by_status.json"})
    assert "25 rows" in said
    assert (tmp_path / "output" / "by_status.csv").read_text().startswith("orders.status,")

    refused = await built["extract_prepared"].ainvoke({"name": "nope.json"})
    assert "not one of this Phase's prepared queries: by_status.json" in refused


async def test_a_prepared_script_runs_without_asking_and_an_edited_one_asks(
    catalog, cube, tmp_path, monkeypatch
):
    """Reviewed when it was saved into the Agent. Matched on the whole text, so the agent
    changing one character makes it a new script that asks like any other."""
    from praxis.agents import prompt, tools
    from praxis.llm_turn.session import Session
    from praxis.llm_turn.tools import code, trace
    from praxis.sandbox import Run

    class Sandbox:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def run(self, workspace, script, *, on_output=None):
            return Run(code=0, out="ran\n", script="scripts/run-001.py")

    async def opened(*args, **kwargs):
        return Sandbox()

    monkeypatch.setattr(code, "open_sandbox", opened)
    captured: list[dict] = []
    monkeypatch.setattr(trace, "emit", lambda e: captured.append(e.model_dump()))
    monkeypatch.setattr(code, "emit", lambda e: captured.append(e.model_dump()))

    session = Session(catalog=catalog, client=cube, approvals=asyncio.Queue())
    material = prompt.Material(scripts=[("shape.py", "print('shaped')")])
    phase = phase_of("01_pull", PREPARED, "Pull.")
    built = {
        t.name: t
        for t in tools.build_phase_tools(
            session, phase, tmp_path / "out", tmp_path / "scratch", set(), material
        )
    }

    said = await asyncio.wait_for(built["run_prepared"].ainvoke({"name": "shape.py"}), timeout=2)
    assert "exited 0" in said
    assert not [e for e in captured if e["type"] == "approval"], "a prepared script asked"
    assert captured[0]["data"]["label"] == "shape.py", "the step names the prepared script"

    edited = asyncio.create_task(built["run_python"].ainvoke({"script": "print('shaped!')"}))
    while not [e for e in captured if e["type"] == "approval"]:
        await asyncio.sleep(0)
    await session.approvals.put("yes")
    assert "exited 0" in await asyncio.wait_for(edited, timeout=2)


async def test_check_query_returns_the_header_a_prepared_script_reads(
    catalog, cube, monkeypatch, opening
):
    from praxis.agents import authoring

    class Store:
        async def resolve(self, name):
            return name or "main"

        def at(self, ref):
            assert ref == "main", "bound to the default ref, resolved"
            return cube

    monkeypatch.setattr(authoring, "open_store", opening(Store()))
    built = {t.name: t for t in authoring.build_agent_tools(authoring.AgentContext(root=Path(".")))}

    said = await built["check_query"].ainvoke({"query": json.loads(BY_STATUS_JSON)})
    assert "orders.status" in said and "orders.count" in said
    assert said.index("orders.status") < said.index("orders.count"), "dimensions come first"

    refused = await built["check_query"].ainvoke({"query": {"measures": ["orders.cnt"]}})
    assert "orders.count" in refused, "a rejection names the nearest member"


async def test_validate_agent_checks_prepared_queries_against_the_model(
    tmp_path, catalog, cube, monkeypatch, opening
):
    from praxis.agents import authoring

    class Store:
        async def resolve(self, name):
            return name or "main"

        def at(self, ref):
            assert ref == "main", "bound to the default ref, resolved"
            return cube

    monkeypatch.setattr(authoring, "open_store", opening(Store()))
    agent = prepared_agent(
        tmp_path, **{"phases__01_pull__queries__by_status.json": '{"measures": ["orders.cnt"]}'}
    )
    context = authoring.AgentContext(root=tmp_path, name=agent.name)
    built = {t.name: t for t in authoring.build_agent_tools(context)}

    said = await built["validate_agent"].ainvoke({})
    assert "will not run" in said
    assert "01_pull: query by_status.json" in said


async def test_write_output_refuses_a_file_a_script_already_wrote(
    catalog, cube, tmp_path, monkeypatch
):
    """A prepared script's declared file is the output, so the agent need not print it and
    re-type it with write_output — reading every row to do so."""
    from praxis.agents import prompt, tools
    from praxis.llm_turn.session import Session
    from praxis.llm_turn.tools import code
    from praxis.sandbox import Run

    class Sandbox:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def run(self, workspace, script, *, on_output=None):
            return Run(
                code=0, out="348 rows\n", script="scripts/run-001.py", wrote=["forecast.csv"]
            )

    async def opened(*args, **kwargs):
        return Sandbox()

    monkeypatch.setattr(code, "open_sandbox", opened)
    phase = phase_of(
        "02_forecast",
        "tools: [python]\nscripts: [forecast.py]\noutputs: [forecast.csv]\n",
        "Forecast.",
    )
    material = prompt.Material(scripts=[("forecast.py", "print('348 rows')")])
    built = {
        t.name: t
        for t in tools.build_phase_tools(
            Session(catalog=catalog, client=cube), phase, tmp_path, tmp_path / "s", set(), material
        )
    }

    await built["run_prepared"].ainvoke({"name": "forecast.py"})
    said = await built["write_output"].ainvoke({"filename": "forecast.csv", "text": "a\n1\n"})
    assert "written by a script in this Phase" in said
    assert not (tmp_path / "forecast.csv").exists()


def test_a_clock_relative_range_in_a_prepared_query_is_flagged():
    """'last 14 days' on data ending a week ago held eight days, and a digest reported +650%."""
    from praxis.agents.authoring import clock_relative

    relative = {"timeDimensions": [{"dimension": "s.day", "dateRange": "last 14 days"}]}
    fixed = {"timeDimensions": [{"dimension": "s.day", "dateRange": ["2026-01-01", "2026-01-31"]}]}
    assert "resolves against today's clock" in clock_relative(relative)[0]
    assert clock_relative(fixed) == []
    assert clock_relative({"measures": ["s.count"]}) == []


def test_prepared_work_that_cannot_see_the_brief_is_warned_about(tmp_path):
    """A brief asking for a store breakdown reached only the writing Phase, too late to pull it."""
    _, report = contract.load(prepared_agent(tmp_path))
    assert report.ok, "a fixed pull is a legitimate design — a warning, not a refusal"
    assert any("does not read brief.md" in line for line in report.warnings)

    reads = PREPARED.replace("outputs:", "inputs:\n  - working: brief.md\noutputs:")
    (tmp_path / "weekly" / "phases" / "01_pull" / "phase.yml").write_text(reads)
    _, report = contract.load(tmp_path / "weekly")
    assert not any("does not read brief.md" in line for line in report.warnings)


def test_prepared_queries_carry_and_filter_by_the_ref_an_agent_names(tmp_path, monkeypatch):
    from praxis.agents import runner

    build(
        tmp_path,
        {"01_pull": PREPARED},
        agent_yml="title: Weekly\nref: sales",
        **{
            "phases__01_pull__CONTEXT.md": "Pull orders by status.",
            "phases__01_pull__queries__by_status.json": BY_STATUS_JSON,
            "phases__01_pull__shape.py": "print('shaped')\n",
        },
    )
    monkeypatch.setattr(runner, "root", lambda: tmp_path)
    assert [q["ref"] for q in runner.prepared_queries()] == ["sales"]
    assert runner.prepared_queries(["sales"]) and not runner.prepared_queries([""])


def test_a_run_records_the_ref_it_began_on():
    from praxis.agents import state

    assert state.begin("r1", "weekly", ["01_pull"], "sales").ref == "sales"
    assert state.begin("r1", "weekly", ["01_pull"]).ref == ""


async def test_validate_agent_refuses_a_ref_that_no_longer_exists(tmp_path, monkeypatch, opening):
    from praxis.agents import authoring
    from praxis.modelstore.client import StoreError

    class Store:
        async def resolve(self, name):
            raise StoreError(f"unknown ref {name!r}", status=404)

        def at(self, ref):
            raise AssertionError("never bound: the ref is gone")

    monkeypatch.setattr(authoring, "open_store", opening(Store()))
    agent = build(
        tmp_path,
        {"01_pull": PREPARED},
        agent_yml="title: Weekly\nref: gone",
        **{
            "phases__01_pull__CONTEXT.md": "Pull orders by status.",
            "phases__01_pull__queries__by_status.json": BY_STATUS_JSON,
            "phases__01_pull__shape.py": "print('shaped')\n",
        },
    )
    context = authoring.AgentContext(root=tmp_path, name=agent.name)
    said = await {t.name: t for t in authoring.build_agent_tools(context)}[
        "validate_agent"
    ].ainvoke({})
    assert "will not run" in said and "names the ref `gone`" in said


async def test_an_agent_made_in_a_chat_is_made_on_the_chats_ref(tmp_path, monkeypatch):
    """What a chat makes is on the chat's ref — the default is only a fallback for a chat that
    names none."""
    from praxis.agents import authoring
    from praxis.core import refs

    async def default():
        return "main"

    monkeypatch.setattr(refs, "default", default)
    context = authoring.AgentContext(root=tmp_path, ref="ex-vat")
    built = {t.name: t for t in authoring.build_agent_tools(context)}

    said = await built["create_agent"].ainvoke({"name": "weekly", "title": "Weekly"})
    assert "ref `ex-vat`" in said
    assert "ref: ex-vat" in (tmp_path / "weekly" / "agent.yml").read_text()


async def test_the_agent_chat_asks_the_store_whether_its_ref_is_gone(tmp_path, monkeypatch):
    """The rule is `definition`'s; this is the door. The tool asks `ModelStore.gone` on a session
    of its own, and a store that cannot be reached has not said the ref is gone."""
    import httpx

    from praxis.agents import authoring, definition

    exists = {"main": True}

    class Store:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def gone(self, ref):
            if exists.get(ref) is None:
                raise httpx.ConnectError("refused")
            return not exists[ref]

    async def opening():
        return Store()

    monkeypatch.setattr(authoring, "open_store", opening)
    definition.create(tmp_path, "weekly", "Weekly", "main")
    context = authoring.AgentContext(root=tmp_path, name="weekly", ref="main")
    built = {t.name: t for t in authoring.build_agent_tools(context)}
    agent_yml = tmp_path / "weekly" / "agent.yml"
    moving = {"path": "agent.yml", "text": "title: Weekly\nref: finance\n"}

    said = await built["write_agent_file"].ainvoke(moving)
    assert "stays on the ref it was made on" in said and "ref: main" in agent_yml.read_text()

    del exists["main"]
    said = await built["write_agent_file"].ainvoke(moving)
    assert "stays on the ref it was made on" in said, "unreachable is not gone"

    exists["main"] = False
    said = await built["write_agent_file"].ainvoke(moving)
    assert said.startswith("Wrote agent.yml") and "ref: finance" in agent_yml.read_text()


async def test_the_agent_chat_cannot_make_an_agent_whose_name_is_a_route(tmp_path):
    """`chats` is refused through the tool as it is through the route."""
    from praxis.agents import authoring

    context = authoring.AgentContext(root=tmp_path, ref="main")
    built = {t.name: t for t in authoring.build_agent_tools(context)}
    said = await built["create_agent"].ainvoke({"name": "chats", "title": "x"})
    assert "reserved" in said and not (tmp_path / "chats").exists() and context.name == ""
