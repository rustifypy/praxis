# Troubleshooting

Find the words you see, then read the fix.

## Starting the portal

| You see | Cause | Fix |
|---|---|---|
| `The frontend has not been built. Run make web.` (503) | Fresh clone or clean checkout | `make web-build` |
| `Unauthorized. Open the URL printed by praxis.` (401) | No token, or a token from before a restart | Use the URL printed at the last start |
| `Praxis cannot start:` … `QUERY_MODEL: … must start with a provider` | `QUERY_MODEL` (or `MODELGEN_MODEL`) in the environment has no known `<provider>:` prefix | Use one of the providers in [Configuration](configuration.md#model) |
| `Praxis cannot start:` … `MAX_ROWS: Input should be greater than or equal to 1` | A setting in the environment is out of bounds | Fix or remove it; the bound is in the message |
| `… needs its package: install praxis[anthropic].` | The provider's package is not installed | Install the extra it names, or `make install` in a checkout, then restart |
| `… needs its api key.` | The chosen provider has no key | Type it in Setup › Assistant and click **Test** |
| The setup wizard is back on its first step | The model's key was cleared, or no longer answers | Test a provider again in the first step |
| `Praxis cannot start:` … `was made by another version of praxis (schema …)` | `praxis.db` was made by a portal with another schema version | Follow the steps printed with it — see [Upgrading](upgrading.md#the-database) |
| An empty thinking panel | Reasoning summary `auto`, or API version earlier than `2025-03-01-preview` | In Setup › Assistant, choose the `detailed` summary, and test Azure with a newer API version |

## Connecting

| You see | Cause | Fix |
|---|---|---|
| `pick the kind of database this is` | No warehouse type chosen | Choose one |
| `still needs a host, a database, …` | A required setting is blank | Fill it in — see [Warehouses](deployment.md#warehouses) |
| `'X' is not a connection setting` | A setting without the `CUBEJS_DB_`/`CUBEJS_AWS_` prefix | Use the warehouse's Cube setting name |
| `no warehouse has been added yet` | Downloading a compose file before adding a warehouse | Add one first |
| `no matching manifest` at `docker compose up` | Cube Store image for the wrong CPU architecture | Add or remove the `-arm64v8` suffix on the `cubestore` image line |
| `nothing listening on …` | The container is not running, or the port is different | `docker compose ps`; check the address |
| `no response from … in Ns` | Firewall, or the service is hung | `docker compose logs` |
| `ReadError reaching …` | The container is still starting | Wait a few seconds and try again |
| `… answered, but not as the model store` (or sandbox) | Another program is on that port, or the two addresses are swapped | Check which address is which |
| `the store rejected the portal's token — this deployment was run from a file rendered for a different connection` | The services were started from an old compose file | Download the file again and `docker compose up -d` |
| `Cube is not ready behind the store` | Cube is still compiling, or cannot reach Cube Store or the warehouse | `docker compose logs cube-api` |
| `the model store has nothing saved to main yet` | Normal before the first model is built | Run the four build steps |
| `this sandbox speaks contract … and the portal expects 1` | Sandbox image does not match the portal | Re-run it from a freshly downloaded file |

A wrong **warehouse password** passes both address checks. **Test connection** on the warehouse's
page finds it: *warehouse 'retail' refused the connection: …*. Fix the password in the semantic
compose file (praxis keeps none), then `docker compose up -d` beside it.

*warehouse 'retail' is not in the running deployment yet* means Cube was started from a file
rendered before the warehouse was added. **Setup → Warehouses → Apply the change…** lists the
lines to add; then `docker compose up -d`.

A database on the same machine as Docker is `host.docker.internal`, not `localhost`.

## Building and editing the model

| You see | Cause | Fix |
|---|---|---|
| `a job is already running` (409) | Only one build step runs at a time, across the whole machine | Wait for it, or cancel it |
| `schema '…' has not been read` | Building cubes before reading tables | Run **Read the database** first |
| Cube reports zero cubes | A stray `.yml` outside `cubes/`/`views/` — Cube compiles every YAML under the model | The editor refuses such paths; remove any added by hand |
| `ambiguous column` once a join is involved | A multi-column `sql:` expression without `{CUBE}.` | Qualify each column with `{CUBE}.` |
| A deploy offered as **Deploy anyway** because it would break dashboard tiles | The change removes or renames members a saved tile uses | Fix the tiles, or **Deploy anyway** |
| `… changed since you opened it` (409) | Someone deployed the ref, or a build rewrote it, after the draft was opened | Your edit is kept: copy what you need, **Discard**, and re-apply it |
| `… is busy` (409) | Another deploy of the same ref is in progress | Try again in a moment |
| `the ref '…' does not exist; it was deleted` (410) | The ref was deleted | Choose another ref where the chat, dashboard or Agent offers one |
| `'…' is the default ref; make another ref the default first` (409) | Deleting the default ref | **Make default** on another ref, then delete it |
| `a build is writing '…'; wait for it to finish` (409) | Deleting a ref a build step is deploying to | Wait for the build |
| `there are already 16 refs; delete one to make another` (409) | A deployment holds at most sixteen refs | Delete a ref nothing uses |
| `the model store is older than this praxis` | The store image does not match the portal's pin | Move `MODELSTORE_IMAGE`, download the file again, `docker compose up -d` |

## Asking questions

| You see | Cause | Fix |
|---|---|---|
| `no Cube deployment is configured` (503) | No model store address stored | Finish connecting |
| `Cube is not answering` (502) | The semantic deployment is down | `docker compose ps` in its folder |
| A query rejected with "closest matches" | A member name that does not exist | The agent normally retries on its own |
| A slow query arrives as a 502 | It ran past the store's 120 s limit | Narrow the question, or add a filter |
| Upload refused with 413 | Over 100 MB | Split the file |
| `This chat was answered by …, and the model is now …` | The model moved to another provider, whose model refuses the earlier turns' blocks | Start a new chat, or in Setup › Assistant choose to start a new thread when the provider changes |
| `Could not reach the model, …` | The model's address or key, or the network | Check the address and key in Setup › Assistant, then send again |
| `members come from 2 warehouses …, and one query reads one warehouse` | The question needs two warehouses, which Cube cannot join | The agent normally answers with a lookup or the sandbox — see [Across warehouses](../architecture/query-gate.md#across-warehouses) |
| `… reached the 5,000-row limit, so it may be missing keys` | A lookup's first result was cut off at `MAX_ROWS` | Narrow the first question |

## Agents

See [What fails a Phase](../agents/failures.md) for every run-time message. The common ones:

| You see | Fix |
|---|---|
| `input missing: 02_x/output/…` | A Phase folder was renamed; update the `working:` path |
| `declared output has no rows: …` | Find out why nothing matched, or add the file to `may_be_empty` |
| `This query returns more than 5,000,000 rows, so nothing was written` | Narrow the query, or extract it in parts |
| `the phase stopped before it finished` | The portal restarted or the stream dropped — re-run the Phase |
| `No streaming chunk received for 120.0s` | The LLM stream stalled — re-run the Phase |
| 409 when starting a run | A run of this Agent is already going |
| An Agent missing from the list | Its folder has no `agent.yml`, or `AGENTS_DIR` points elsewhere — Agents are found relative to where `praxis` was started |
