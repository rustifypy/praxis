# Architecture

This section is for contributors. It explains how the code fits together and why. `AGENTS.md` at
the repository root is the fuller, denser version, written for agents and maintainers; this
section is the readable map, and [the glossary](../glossary.md) says what each domain word means.

## The shape

```mermaid
flowchart TB
    subgraph portal["Praxis — one Python process"]
        API["api/ — tier 4<br/>HTTP, SSE, MCP"]
        FL["agents/ — tier 3<br/>Agent folders, Phases, Runs"]
        AG["llm_turn/ — tier 2<br/>prompts, toolsets, one turn"]
        MS["modelstore/ — tier 1<br/>client, catalog, gate, model gen + editing"]
        SB["sandbox/ — tier 1<br/>client"]
        CO["core/ — tier 0<br/>settings, sqlite + accessors, events, LLM builder, jobs, deployenv"]
        API --> FL --> AG --> MS & SB --> CO
    end
    WEB["src/web — React app"] -- "HTTP + one event stream" --> API
    MS -- "/refs/{ref}/query · sql · meta" --> STORE["model store → Cube → warehouses"]
    SB -- "/run · /uploads · /files" --> SBX["sandbox service"]
```

Five ideas carry most of the design:

1. **The agent never writes SQL.** It writes Cube JSON queries that pass a four-tier gate.
   → [The query gate](query-gate.md)
2. **The LLM returns decisions, never YAML, and Cube is the validator.**
   → [The data model](data-model.md)
3. **One flat event stream is the contract between agent and browser, and the event log is the
   transcript.** → [Events and the transcript](events.md)
4. **An Agent is a folder.** Definition, runs and state are files, not rows.
   → [The Agent engine](agent-engine.md)
5. **The portal runs nothing.** It renders compose files and is told addresses.
   → [The two deployments](../operations/deployment.md)

And one rule enforced by a test: **a package may import only its own tier or below.**
→ [Layering](layering.md)
