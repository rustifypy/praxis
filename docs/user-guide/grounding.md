# Ground the agents

The model says what the data *is*. **Grounding** says how to *read* it: the rules your analysts
would tell a new colleague, how you answer the questions you get every week, and the queries you
have already checked. Every agent answering questions on a ref reads that ref's grounding: a chat,
every Phase of an Agent, and anything connected over MCP.

Grounding lives beside the model, under **Setup → Model → Grounding**, as markdown files on the
ref. It is deployed with the ref, whole, like the YAML, and takes effect from the next question.
Cube never reads it.

## Three kinds

| Kind | What it is for | How the agent gets it |
|---|---|---|
| **Rule** | A statement that holds across members, cubes or warehouses | `type: always`: in every prompt. `type: agent_requested`: listed by its description, read when it fits |
| **Skill** | How to answer one kind of question | Listed by its description, read when it fits |
| **Certified query** | A query someone checked | Offered beside the search results when a question matches its phrasings |

Each is one file at `grounding/<rules|skills|certified_queries>/<name>.md`, starting with YAML
frontmatter. **+ Rule**, **+ Skill** and **+ Certified query** in the file list write a file
with the frontmatter its kind needs.

### A rule

```markdown
---
name: active-fleet
type: always
---
"The fleet", "our units" and "installed base" mean units whose status is `active`. Replaced and
removed units stay in the data for history; include them only when the question asks about
them.
```

Always-rules are in every prompt, so keep them few and short. Together they may be up to 6,000
characters; beyond that, validation warns and suggests making some `agent_requested`.

### A skill

```markdown
---
name: compare-groups
description: Use when asked to compare two groups of units, sites or customers on a total.
---
1. Say who is in each group, and check both groups are drawn from the same population.
2. Fetch how much of the period each member reported, and compare per reporting hour, or
   only members with full coverage.
3. A difference in size between members (capacity, floor area) is normalised before ranking.
4. Say which of these changed the answer.
```

The description is all the agent sees before deciding to read a skill, so write it as the
situation that calls for it.

### A certified query

````markdown
---
name: monthly-revenue
user_request: monthly revenue, revenue by month, revenue trend
description: Net revenue per calendar month.
---
```json
{
  "measures": ["orders.net_revenue"],
  "timeDimensions": [
    {"dimension": "orders.ordered_at", "granularity": "month", "dateRange": "last 12 months"}
  ]
}
```
````

When a question reads like one of the `user_request` phrasings, the agent is shown the query and
told it was checked. It runs it as is or changes only what the question changes.

## Where a note belongs

| The note is about… | Put it in |
|---|---|
| One member: what a column really counts, which measure to prefer | that member's `meta.ai_context` |
| Several members, a cube's relation to another, or a trap across warehouses | a **rule** |
| The steps of answering a kind of question | a **skill** |
| A question you are asked often and want answered the same way every time | a **certified query** |

An `ai_context` note reaches the agent only when a search returns its member. A rule reaches it
before it searches.

## Checking it

Grounding never stops a deploy. **Validate** and **Deploy** warn about:

- a file outside a kind's folder, or frontmatter that is not YAML;
- a rule or skill read on request with no description;
- two rules or skills with the same name;
- a certified query that is not one Cube query, has no `user_request`, or reads a member the
  model no longer serves.

The editor's assistant can write grounding too. Ask it, for example, to *"add a rule that
revenue always means net revenue"*. It proposes the file, which you review and deploy like any
other change.

## Who reads it

- **Chat:** always-rules in the prompt; rules and skills read with `load_grounding`; certified
  queries beside `search_model`'s answer. The step list shows when one was read or offered.
- **Agents:** every Phase reads its Run's ref's grounding, whatever tools it asked for.
- **MCP:** `describe_model` returns the rules, `load_grounding` reads the rest, and
  `search_model` offers certified queries.
