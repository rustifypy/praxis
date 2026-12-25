# Layering

Packages under `src/praxis/` are tiered, and **a package may import only its own tier or
below**. This is not a convention: `tests/test_layering.py` parses the import graph and fails the
suite on an upward import. A new top-level package fails until it is given a tier.

| Tier | Package | Why it sits here |
|---|---|---|
| 0 | `core/` | Settings, the sqlite file and every table's accessors (`deployment`, `transcript`, `boards`), the event format, the LLM builder, the job runner, `deployenv`. Imports nothing else in the project |
| 1 | `modelstore/` | The model store client, the served model (`Catalog`), the gate, and everything that generates or edits the model |
| 1 | `sandbox/` | The sandbox client: where the agent runs Python |
| 2 | `llm_turn/` | Everything the LLM touches: prompts, toolsets, one turn (`run_turn`) |
| 3 | `agents/` | Agent folders, the Phase contract, one Run. Above `llm_turn/` because running a Phase *is* `run_turn` |
| 4 | `api/` | HTTP, grouped by what someone is trying to do: `mcp`, `chat`, `chat_management`, `onboarding`, `ide`, `dashboard`, `agents`. May reach anything; nothing reaches it |

Tier 1 is external integrations, and there are exactly two. `core.llm` is an integration too,
but stays at tier 0 because every tier needs it — a builder, not a client. The launcher,
`__main__`, sits above every tier.

## Keeping a feature inside its tier

- **What a lower tier cannot look up, it takes as an argument.** `editing.impact` is *handed*
  the saved dashboard queries it checks against, which is what keeps `modelstore` from knowing
  dashboards exist. `test_layering.FORBIDDEN` asserts `modelstore` never names `core.boards`.
- **A tool is agent vocabulary wherever its state lives.** All toolsets are in `llm_turn/tools/`
  (Agent Phase tools in `agents/tools.py`), and all author their events through
  `llm_turn/tools/trace.py`.
- **`if TYPE_CHECKING:` is a cycle that has not failed yet**, not a fix. Move the thing down a
  tier or pass it in.

Two consequences worth knowing:

- `core/boards.py` holds dashboard rows at tier 0, because the agent (tier 2) creates boards.
- There is no `run_agent` tool: a tool in `llm_turn/` cannot import `agents/`. See
  [the Agent engine](agent-engine.md#no-tool-starts-a-run).

## The LLM builder — `core/llm.py`

`core.llm.build_model` and `core.events.emit` are why the tier rule matters: nearly every package
needs them, so either in a feature package would make that feature a dependency of its peers.

- **A provider is one row of `core.llm.PROVIDERS` and one form in `core.preferences.FORMS`**, and
  its keyword arguments are pure functions of its resolved fields and the preferences, which is
  why `test_llm` builds every provider's class with no network. The provider is the prefix of
  the chosen model (and the build model) before the first `:`. There is
  no proxy: a service in front of the model would be one more thing the portal does not run.
- **`text_of` and `reasoning_of` are the only accessors of a message.** The Responses API makes
  `.content` a list of blocks, and Ollama and LiteLLM put reasoning in `additional_kwargs`.
- **A thread is pinned to the provider that wrote it.** Its history holds that provider's own
  blocks (Responses API reasoning ids, signed thinking), which another refuses. `run_turn`
  compares the last answer's `response_metadata["model_provider"]` with `llm.provider_of` and acts
  on what Setup › Assistant chose for a provider change: `refuse` ends the turn, `new_thread` continues on a thread named by
  provider, so switching back finds the original. The tag is per package — Azure writes `openai`.
- **Structured output is `method="json_schema"` at every call**, because Anthropic's default
  forces a tool call and thinking refuses a forced tool.

## The top of `modelstore/`

Seven modules, picked by one rule — what asking a question needs (`client`, `catalog`, `schema`,
`gate`, `shape`, `charts`) plus what both subpackages share (`definitions`). `modelgen/` builds
the model; `editing/` changes it by hand.

## Naming

- **A name is taken once.** `Catalog`/`Entity`/`MemberDoc`/`Folder` mean the *served* model.
  The generation side is `Introspection`/`Definition`/`MemberDescription`/`FolderDecision`.
- **`catalog` is the served model and nothing else.** The warehouse's tables are an
  `Introspection`.
- **`modelgen`, not `model`**, because "model" is also the LLM.
- Grep before naming; `CONTEXT.md` lists the words to avoid.
