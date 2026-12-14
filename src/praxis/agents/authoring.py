"""The agent chat's toolset: writing an Agent's files, and starting a Run.

**This is the one toolset not in `llm_turn/tools/`,** and the reason is a tier. Every tool here has
to reach `contract` to say whether what it just wrote is an Agent that can run, and `contract` lives
in this package — above `llm_turn/`. Moving it down would split `agents/` in two so that a
tier-2 tool could name half of it, which is the cycle `test_layering` refuses. So the
exception is deliberate and this docstring is where it is written down.

The tools are file tools, not builders. There is no `create_phase(name, kind, tools)`: an Agent is
its folder, and a structured tool would become the real interface with the files as its output —
the two would drift the first time somebody hand-edited one. What keeps that honest is that every
write is validated the same way a route's write is, and the agent is told what is wrong in the
same words.

Two tools read the data model, never data: `search_model` and `check_query`. They exist for a
Phase's prepared queries — written when the Agent is, so a Run does not search for its data each
time — and `check_query` returns the CSV header an extract will write, which is what lets a
prepared script be written against real column names rather than guessed ones.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import httpx
from langchain.tools import tool

from ..core import refs
from ..core.config import settings
from ..llm_turn.retrieval import LexicalRetriever, render
from ..llm_turn.tools.trace import end, start
from ..modelstore import gate
from ..modelstore.client import StoreError, open_store
from ..modelstore.shape import columns_of
from . import contract, layout, revise, runner, state


@dataclass
class AgentContext:
    """Which Agent this chat is about, and where agents live.

    Scoped to one Agent for the reason an edit chat is scoped to one ref: a transcript that
    followed the page's selection would describe edits to an Agent it was not editing. `name` is
    empty only until the chat creates one — a conversation can legitimately start with "make me an
    agent that…" and have nothing to point at yet.
    """

    root: Path
    name: str = ""
    # The chat's ref, taken from its Agent when it opened: what the chat makes is made on it, as
    # a question chat's boards are made on its own.
    ref: str = ""

    @property
    def directory(self) -> Path:
        return layout.agent_dir(self.root, self.name)


def scaffold(root: Path, name: str, title: str, ref: str, description: str = "") -> Path:
    """The folders and two files a new Agent starts as.

    One function for the tool and the route both, because what a new Agent *is* is one rule. The
    two spellings of it drifted within an hour of existing — the route's version wrote a different
    `CONTEXT.md` opening line than the agent's did.

    No phases: an Agent with an invented `01_something` would be a guess at the work, and the whole
    point of the authoring conversation is to ask instead. `ref` is the one it was made on, by
    name: never blank, so moving the default never moves it.
    """
    directory = layout.agent_dir(root, name)
    (directory / layout.PHASES).mkdir(parents=True)
    (directory / layout.CONFIG).mkdir(exist_ok=True)
    (directory / layout.AGENT_YML).write_text(
        f"title: {title}\n"
        + (f"description: {description}\n" if description else "")
        + f"ref: {ref}\n"
    )
    opening = description or "What this agent is for, and how its phases fit."
    (directory / layout.CONTEXT_MD).write_text(f"# {title}\n\n{opening}\n")
    return directory


def clock_relative(query: dict) -> list[str]:
    """A prepared query's date ranges that Cube resolves against the machine clock.

    "Last 14 days" on data ending a week before today holds eight days, so "last week" is one
    day and a digest reports a 650% rise.
    A prepared query runs on every Run, months apart, and the clock moves while the data may not —
    so a window meant as "the latest N days in the data" belongs in the script, from the data's
    own latest date. A range of two fixed dates does not move, and is not flagged.
    """
    found = []
    for td in query.get("timeDimensions") or []:
        window = td.get("dateRange")
        if isinstance(window, str):
            found.append(
                f"{td.get('dimension')} uses dateRange {window!r}, which Cube resolves against "
                "today's clock, not the data's latest date. For 'the latest N days in the data', "
                "leave dateRange out (or use a wide fixed range) and cut the window in the script "
                "from the data's own maximum date."
            )
    return found


def build_agent_tools(context: AgentContext) -> list:
    def said(report: contract.Report) -> str:
        if report.ok and not report.warnings:
            return "The agent is valid."
        lines = [f"- {line}" for line in report.errors]
        lines += [f"- (warning) {line}" for line in report.warnings]
        head = "The agent is valid, with warnings:" if report.ok else "The agent will not run:"
        return "\n".join([head, *lines])

    def scoped() -> str:
        return "" if context.name else "This chat has no agent yet. Call `create_agent` first."

    def model_ref() -> str:
        """The ref this Agent's Runs read, so a query is written against the model it will meet.
        The chat's own before there is an Agent or while its folder does not load."""
        agent, _ = contract.load(context.directory) if context.name else (None, None)
        return agent.spec.ref if agent else context.ref

    @tool
    def list_agents() -> str:
        """Every agent on this machine, and which one this chat is about."""
        start("list_agents", "")
        names = runner.agents()
        end("list_agents", True, note=f"{len(names)} agents")
        if not names:
            return "There are no agents yet. `create_agent` makes one."
        marked = [
            f"- {name}" + ("  <- this chat" if name == context.name else "") for name in names
        ]
        return "\n".join(marked)

    @tool
    def read_agent_file(path: str) -> str:
        """Read one file of this agent. Paths are relative to the agent folder, like
        `phases/01_pull/phase.yml` or `_config/voice.md`."""
        start("read_agent_file", path)
        if refusal := scoped():
            end("read_agent_file", False, errors=[refusal])
            return refusal
        if refusal := layout.writable(path):
            end("read_agent_file", False, errors=[refusal])
            return refusal
        target = context.directory / path
        if not target.is_file():
            end("read_agent_file", False, errors=["not there"])
            return f"{path} is not there. `list_agent_files` shows what is."
        text = target.read_text(errors="replace")
        end("read_agent_file", True, note=f"{len(text)} characters")
        return text

    @tool
    def list_agent_files() -> str:
        """Every file this agent's definition is made of, in path order."""
        start("list_agent_files", context.name)
        if refusal := scoped():
            end("list_agent_files", False, errors=[refusal])
            return refusal
        found = sorted(
            str(p.relative_to(context.directory))
            for p in context.directory.rglob("*")
            if p.is_file() and not layout.writable(str(p.relative_to(context.directory)))
        )
        end("list_agent_files", True, note=f"{len(found)} files")
        return "\n".join(f"- {path}" for path in found) or "(this agent has no files yet)"

    async def leaves_ref(path: str, text: str) -> str:
        """Why writing `text` to `path` would move this Agent off a ref that still exists, or ""."""
        moved = revise.moved_ref(context.directory, text) if path == layout.AGENT_YML else None
        if moved is None:
            return ""
        try:
            async with await open_store() as store:
                await store.rev(moved[0])
        except StoreError as exc:
            if exc.missing:
                return ""
        except httpx.RequestError:
            pass
        return revise.ref_refusal(moved)

    @tool
    async def write_agent_file(path: str, text: str) -> str:
        """Write one file of this agent, creating it if it is not there.

        The whole file, every time — there is no patching. After the write the agent is checked and
        the result comes back, so a `phase.yml` with a bad field says so immediately.
        """
        start("write_agent_file", path)
        if refusal := scoped():
            end("write_agent_file", False, errors=[refusal])
            return refusal
        if refusal := layout.writable(path):
            end("write_agent_file", False, errors=[refusal])
            return refusal
        target = context.directory / path
        # Checked even though `writable` refused `..` already: the string rule and the resolved
        # path are two different questions, and a symlink inside the folder answers them
        # differently.
        if not layout.contained(context.directory, target):
            end("write_agent_file", False, errors=["outside the agent"])
            return f"{path} resolves outside the agent folder."
        if refusal := await leaves_ref(path, text):
            end("write_agent_file", False, errors=["another ref"])
            return refusal
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        _, report = contract.load(context.directory)
        end("write_agent_file", report.ok, note=f"{path}, {len(text)} characters")
        return f"Wrote {path}.\n\n{said(report)}"

    @tool
    def delete_agent_file(path: str) -> str:
        """Delete one file of this agent. Removing a phase means deleting its files."""
        start("delete_agent_file", path)
        if refusal := scoped():
            end("delete_agent_file", False, errors=[refusal])
            return refusal
        if refusal := layout.writable(path):
            end("delete_agent_file", False, errors=[refusal])
            return refusal
        # Every Agent has one, and one rewritten from nothing would name any ref it liked.
        if path == layout.AGENT_YML:
            end("delete_agent_file", False, errors=["agent.yml"])
            return f"{path} is what makes this an agent, so it is rewritten, never deleted."
        target = context.directory / path
        if not target.is_file():
            end("delete_agent_file", False, errors=["not there"])
            return f"{path} is not there, so nothing was deleted."
        target.unlink()
        # The folder goes too when it empties, because an empty `NN_name/` is a phase with no
        # contract and `contract.load` would refuse the whole agent for it.
        if not any(target.parent.iterdir()):
            target.parent.rmdir()
        _, report = contract.load(context.directory)
        end("delete_agent_file", True, note=path)
        return f"Deleted {path}.\n\n{said(report)}"

    @tool
    async def create_agent(name: str, title: str, description: str = "") -> str:
        """Make a new agent folder and point this chat at it.

        `name` is the folder's name and the agent's identity: lower case, digits and hyphens.
        """
        start("create_agent", name)
        if not layout.AGENT_NAME.match(name):
            end("create_agent", False, errors=["bad name"])
            return (
                f"{name!r} cannot be an agent name — lower case letters, digits and hyphens only."
            )
        directory = layout.agent_dir(context.root, name)
        if directory.exists():
            end("create_agent", False, errors=["exists"])
            return f"{name} already exists. Read it with `list_agent_files` before changing it."
        # On this chat's ref, written down by name: what a chat makes is on the chat's ref.
        ref = context.ref or await refs.default()
        scaffold(context.root, name, title, ref, description)
        context.name = name
        end("create_agent", True, note=name)
        return (
            f"Created {name} on ref `{ref}`, this chat's. It has no phases yet, so it cannot "
            "run — add "
            f"`{layout.PHASES}/01_<name>/{layout.PHASE_YML}` and its {layout.CONTEXT_MD}."
        )

    @tool
    async def search_model(question: str) -> str:
        """Find the measures and dimensions in the data model, to write a prepared query with.
        Returns member ids, types and valid filter operators. It reads the model, never data."""
        start("search_model", question)
        try:
            async with await open_store() as store:
                bound = store.at(await store.resolve(model_ref()))
                hits = LexicalRetriever(await bound.catalog()).search(question)
        except (StoreError, httpx.RequestError) as exc:
            end("search_model", False, errors=[str(exc)])
            return f"The data model could not be read: {exc}"
        end("search_model", True, hits=len(hits))
        return render(hits) if hits else "The data model is empty."

    @tool
    async def check_query(query: dict) -> str:
        """Check a Cube query exactly as a run will, without running it: its shape, its members
        and operators, and Cube compiling it. Returns the columns `extract` will write, in order —
        the exact CSV header a prepared script reads. Call it on every prepared query."""
        start("check_query", "")
        try:
            async with await open_store() as store:
                bound = store.at(await store.resolve(model_ref()))
                catalog = await bound.catalog()
                checked = await gate.check(query, catalog, bound, settings.agent_page_rows)
        except (StoreError, httpx.RequestError) as exc:
            end("check_query", False, errors=[str(exc)])
            return f"The query could not be checked — the data model did not answer: {exc}"
        if not checked.ok:
            end("check_query", False, errors=checked.errors)
            return checked.as_message() + "\n\nFix the query and check it again."
        end("check_query", True)
        header = "\n".join(f"- {c.id} ({c.type or c.kind})" for c in columns_of(query, catalog))
        checked.warnings += clock_relative(query)
        warned = f"\n\n{checked.as_message()}" if checked.warnings else ""
        return f"It compiles. `extract` writes these columns, in this order:\n{header}{warned}"

    @tool
    async def validate_agent() -> str:
        """Check this agent without running it: fields, phase numbering, every declared input that
        can be checked before a run exists, and every prepared query against the data model."""
        start("validate_agent", context.name)
        if refusal := scoped():
            end("validate_agent", False, errors=[refusal])
            return refusal
        agent, report = contract.load(context.directory)
        # The half `contract.load` cannot do: whether a prepared query's members exist and Cube
        # compiles it. It needs the served model, so it is asked here and not on every write.
        # And whether the ref `agent.yml` names still exists: a deleted ref leaves the Agent
        # naming it, listed when it went and refused here until it names another.
        if agent is not None and report.ok:
            try:
                async with await open_store() as store:
                    bound = store.at(await store.resolve(agent.spec.ref))
                    catalog = await bound.catalog()
                    for phase in agent.phases:
                        for name in phase.spec.queries:
                            text = (phase.directory / layout.QUERIES / name).read_text()
                            prepared = json.loads(text)
                            checked = await gate.check(
                                prepared, catalog, bound, settings.agent_page_rows
                            )
                            report.warnings += [
                                f"{phase.dir_name}: query {name} — {warning}"
                                for warning in clock_relative(prepared)
                            ]
                            report.errors += [
                                f"{phase.dir_name}: query {name} — {error}"
                                for error in checked.errors
                            ]
            except StoreError as exc:
                if exc.missing and agent.spec.ref:
                    report.errors.append(
                        f"agent.yml names the ref `{agent.spec.ref}`, which was deleted — the "
                        "person chooses another on the agent's page"
                    )
                else:
                    report.warnings.append(f"prepared queries were not checked — {exc}")
            except httpx.RequestError as exc:
                report.warnings.append(f"prepared queries were not checked — {exc}")
            report.ok = not report.errors
        end("validate_agent", report.ok, errors=report.errors)
        return said(report)

    @tool
    def start_run(brief: str) -> str:
        """Start a run of this agent from a brief, and return its id.

        The run does not happen in this conversation — it has its own page and its own log, and it
        pauses at each phase for someone to read what landed. This only starts it.
        """
        start("start_run", brief[:60])
        if refusal := scoped():
            end("start_run", False, errors=[refusal])
            return refusal
        run, report = runner.begin(context.name, brief)
        if run is None:
            end("start_run", False, errors=report.errors)
            return f"Nothing was started.\n\n{said(report)}"
        end("start_run", True, note=run.id)
        return (
            f"Started run {run.id} of {context.name}, waiting at {run.current}. "
            "It runs on the agent's Run tab — open it there to step through the phases."
        )

    @tool
    def read_run_state() -> str:
        """Where this agent's most recent run got to, and which phases are stale."""
        start("read_run_state", context.name)
        if refusal := scoped():
            end("read_run_state", False, errors=[refusal])
            return refusal
        # `layout.run_ids` and not a listing of its own: `runs/latest` is a symlink to a real Run
        # directory, so anything counting `is_dir()` folders finds the newest Run twice.
        found = [
            state.read(layout.run_dir(context.directory, run_id))
            for run_id in layout.run_ids(context.directory)
        ]
        current = next((run for run in found if run is not None), None)
        if current is None:
            end("read_run_state", False, errors=["no runs"])
            return f"{context.name} has not been run yet."
        lines = [
            f"Run {current.id}: {current.status}"
            + (f", waiting on {current.waiting}" if current.waiting else "")
        ]
        lines += [
            f"- {p.dir_name}: {p.status}" + (f" — {p.error}" if p.error else "")
            for p in current.phases
        ]
        end("read_run_state", True, note=current.status)
        return "\n".join(lines)

    return [
        list_agents,
        create_agent,
        list_agent_files,
        read_agent_file,
        write_agent_file,
        delete_agent_file,
        search_model,
        check_query,
        validate_agent,
        start_run,
        read_run_state,
    ]
