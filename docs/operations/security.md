# Security

## Who holds what

| Secret | Lives in | Who uses it |
|---|---|---|
| Warehouse passwords, tokens and keys | the `.env` beside the semantic compose file — **not** `praxis.db` | Cube only |
| `CUBEJS_API_SECRET` | `praxis.db`, and the semantic compose file | the model store, to sign Cube JWTs. Never leaves that compose file at run time |
| Model store token | `praxis.db`, and the semantic compose file | the portal, to call the store |
| Sandbox token | `praxis.db`, and the sandbox compose file | the portal, to call the sandbox |
| Portal token | memory only, new each start | your browser |
| MCP token | `praxis.db` | external agents calling `/mcp` |

The three deployment secrets are minted with `secrets.token_urlsafe` when you first connect, and
leave the portal only inside the compose files you download.

## Warehouse secrets are not kept

A warehouse's password, token or key is never stored by the portal. When you type one, the answer
shows it once as a line for the `.env` beside the semantic compose file, and the portal keeps
only the variable's name. The compose file names each one as `${CUBEJS_DS_<KEY>_…}`, so
`docker compose up` refuses to start, naming the variable, while one is missing from `.env`.
Everything else about a warehouse — host, port, database, user, a CA certificate — is stored, so
the compose file can always be downloaded again whole.

The value then lives in two places, both yours: the `.env` file, and the `cube-api` container's
environment (visible to anyone who can run `docker inspect`). Keep the `.env` private and out of
version control.

## The database file

`~/.praxis/praxis.db` holds the deployment's own secrets and the MCP tokens, but no warehouse
secret. The portal sets it to mode `600` (readable only by you) every time it starts. Keep
`DATA_DIR` on a disk you trust.

`GET /api/onboarding/deployment/{service}/compose` is the only route that returns secret values
— the deployment's own — and it answers as a download (`Content-Disposition: attachment`).

## What the agents cannot do

- **No agent writes SQL.** Every query is Cube JSON and passes the
  [query gate](../architecture/query-gate.md); only joins and measures the model defines can be
  used.
- **The sandbox holds no credential.** It cannot sign a Cube token and has no warehouse
  password, so the Python the agent runs there can only see rows the gate already let through.
- **Script approval** (`APPROVE_SCRIPTS`) shows each chat script before it runs. In an Agent, an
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

`/mcp` has its own Bearer token, separate from the portal token, and it survives restarts. When
MCP is switched off, `/mcp` answers 404. **Rotate** on the MCP page mints a new token and
breaks every pasted client configuration. MCP tools are read-only: search the model, describe
it, and run a gated query capped at `MAX_ROWS`.
