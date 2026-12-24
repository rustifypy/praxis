# MCP

The portal is an MCP server named `praxis`, over **streamable HTTP** at `/mcp`. Setup from the
browser is in [Setup → Access](../user-guide/mcp.md).

## Auth

`Authorization: Bearer <MCP token>`. There is one connection per ref, each with its own token,
stored in `praxis.db`; it survives restarts and is separate from the portal's browser token. The
token decides which ref every tool call reads, and is checked on every call, so a connection
switched off, rotated or whose ref is deleted is refused from the next one. A missing, wrong or
switched-off token gets `401`. When every connection is off, `/mcp` answers `404`.

## Server instructions

> Query the warehouses behind a Cube semantic layer.
>
> `describe_model` lists the warehouses and every cube and view in each; every name starts with
> its warehouse's key. One query reads one warehouse: a query whose members come from two is
> refused, so ask each separately and combine the answers yourself.
>
> Call `search_model` first: it returns the measure and dimension ids a question can reach, and
> queries are written against those ids rather than against table or column names. `run_query`
> takes Cube JSON and returns rows with the SQL that produced them. There is no SQL entry point —
> a query that does not pass the gate comes back as an explanation of what to fix.

## Tools

All three are read-only and use the served model on the ref the token names; the default's
connection follows the default ref.

### `search_model(question: str)`

Lexical search over the served model. Returns member ids, types, descriptions, agent notes and
valid filter operators.

### `describe_model()`

A heading per warehouse (`## Warehouse \`key\` — label: description`), then one line per cube
and view in it: `- name (cube|view, N members) — description`. Files outside every warehouse's
folders come last, under their own heading.
After them comes the ref's [grounding](../user-guide/grounding.md): every `always` rule in full,
then the names and descriptions of the rules and skills to read when they fit.

### `run_query(query: dict)`

A Cube JSON query — `measures`, `dimensions`, `timeDimensions`, `filters`, `segments`, `order`,
`limit`, `offset` — run through the full [query gate](../architecture/query-gate.md), capped at
`MAX_ROWS`.

On success it returns JSON:

```json
{
  "columns": [{"id": "orders.status", "label": "Status", "kind": "dimension"}],
  "rows": [{"orders.status": "paid", "orders.count": 1204}],
  "rows_returned": 3,
  "rows_total": 3,
  "sql": "SELECT ..."
}
```

`rows` holds at most the first 30; `rows_total` is how many the query returned. Gate warnings
follow the JSON. A rejected query returns the gate's explanation — with closest member names —
instead, so the calling agent can correct it.

### `load_grounding(name: str)`

One rule or skill of the ref's grounding, by the name `describe_model` lists it under, as
`# rule: name` or `# skill: name` and its text. An unknown name returns the names that can be read.

## Clients

```bash
# Claude Code
claude mcp add --transport http praxis http://127.0.0.1:8420/mcp \
  --header "Authorization: Bearer <token>"
```

Every connection uses the same `/mcp` URL; the token is what says which ref. The configurations
the page shows name the server `praxis` for the default's connection and `praxis-<ref>` for any
other, so connections to two refs can sit side by side in one client. The URL in them is the
address the page was opened on, so a portal reached over a LAN address or a tunnel hands out that
address rather than `127.0.0.1`.

Claude Desktop connects through `mcp-remote`, because its connectors expect OAuth; the MCP
page shows the exact `claude_desktop_config.json` block.
