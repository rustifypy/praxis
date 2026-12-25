# Security

## Who holds what

| Secret | Lives in | Who uses it |
|---|---|---|
| Warehouse passwords, tokens and keys | the semantic compose file you run — **not** `praxis.db` | Cube only |
| `CUBEJS_API_SECRET` | `praxis.db`, and the semantic compose file | the model store, to sign Cube JWTs. Never leaves that compose file at run time |
| Model store token | `praxis.db`, and the semantic compose file | the portal, to call the store |
| Sandbox token | `praxis.db`, and the sandbox compose file | the portal, to call the sandbox |
| Portal token | memory only, new each start | your browser |
| MCP tokens, one per ref | `praxis.db` | external agents calling `/mcp` |
| Language-model keys, one per provider | `praxis.db`, or the environment when set there | the portal, to call the model |

The three deployment secrets are minted with `secrets.token_urlsafe` when you first connect, and
leave the portal only inside the compose files you download.

## Warehouse secrets are not kept

A warehouse's password, token or key is never stored by the portal. It is written once, into the
answer to the request you typed it in, and the portal keeps only the variable's name:

- **The first warehouse** comes with the whole semantic compose file, password written in. That
  download is the only copy with it.
- **A later warehouse, or a changed setting,** is shown as the lines to add or change in the
  file already running, password written in.
- **Downloading the file again** (for a lost one) gives every password as `""  # fill in`.
  Everything else about a warehouse — host, port, database, user, a CA certificate — is stored,
  so the rest of the file is complete.

The value then lives in two places, both yours: the compose file, and the `cube-api` container's
environment (visible to anyone who can run `docker inspect`). Keep the file private and out of
version control.

## Language-model keys are kept, and never shown again

Unlike a warehouse password, which only Cube needs, a model's key is needed by the portal itself
on every turn, so it is stored: in `praxis.db`, in plain text, one per provider. Encrypting it
with a key kept on the same disk would protect nothing the file mode does not.

It goes in through **Test and save** and never comes back out. No route returns it: Setup shows
`set · ••••` and its last four characters, with **Replace** and **Clear**. A key set in the
environment or `.env` is used instead and is not stored. The portal's settings object keeps keys
out of its printed form, so a traceback does not carry one.

## The database file

`~/.praxis/praxis.db` holds the deployment's own secrets, the MCP tokens and the language-model
keys, but no warehouse secret. The portal sets it to mode `600` (readable only by you) every time it starts. Keep
`DATA_DIR` on a disk you trust.

`GET /api/onboarding/deployment/{service}/compose` is the only route that returns secret values
— the deployment's own — and it answers as a download (`Content-Disposition: attachment`).

## What the agents cannot do

- **No agent writes SQL.** Every query is Cube JSON and passes the
  [query gate](../architecture/query-gate.md); only joins and measures the model defines can be
  used.
- **The sandbox holds no credential.** It cannot sign a Cube token and has no warehouse
  password, so the Python the agent runs there can only see rows the gate already let through.
- **Script approval** (Setup › Assistant, or `APPROVE_SCRIPTS`) shows each chat script before it runs. In an Agent, an
  unchanged prepared script runs without approval because it was reviewed when it was saved;
  any other script asks.
- **The question chat cannot start an Agent run**, and no agent can refresh a dashboard. Both are
  buttons, so an instruction like "tidy up this board" cannot turn into a dozen warehouse
  queries.

## What is exposed on the network

Every published port binds to `127.0.0.1` by default: the portal (`8420`), the model store
(`8000`) and the sandbox (`8600`). Cube's port is not published at all. To expose a service
beyond the machine, change the left-hand side of its compose `ports:` line deliberately — and note
that the sandbox can reach the network, which is why its token is mandatory.

## MCP

Each ref has its own MCP connection, with its own Bearer token, separate from the portal token
and surviving restarts. The token names the ref, so a client reads that ref's model and no other.
When every connection is switched off, `/mcp` answers 404; a token for a connection switched off,
or for a deleted ref, is refused at its next call. **Rotate** in **Setup → Access** mints a new
token for one connection and breaks every client configured with the old one. MCP tools are
read-only: `search_model`, `describe_model`, and `run_query`, a gated query capped at `MAX_ROWS`.
