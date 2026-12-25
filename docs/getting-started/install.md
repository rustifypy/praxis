# 1. Install and start the portal

Step 1 of 5. At the end of it, the portal is open in your browser on its setup screen.
{ .ax-step }

You need the tools in [Before you begin](index.md#before-you-begin).

## Install and start

```bash
git clone https://github.com/rustifypy/praxis.git
cd praxis
make install              # uv sync --all-groups --all-extras
make web                  # build the browser app, then start the portal
```

Nothing needs configuring first: the model, its key and everything else are chosen in the
portal. To start with them set anyway — a CI run, or a database you wipe often — copy
`.env.example` to `.env`; anything set there wins over what the portal stores.

`praxis` prints a URL and opens it in your browser:

```text
Praxis portal is running at:
    http://127.0.0.1:8420/?token=<printed-at-each-start>
Press Ctrl-C to stop.
```

**The token changes on every start.** It is minted when the server starts and is never stored.
The first request carrying `?token=` sets an `praxis_token` cookie (HTTP-only, SameSite=Strict),
so later page loads in the same browser do not need it. Any other request gets
`401 Unauthorized. Open the URL printed by praxis.`

!!! warning "Always start the portal with `praxis`"
    `praxis` takes no arguments. Host, port and data directory come from the environment or `.env`
    (`WEB_PORT=8481 uv run praxis` moves it). Do not run `uvicorn praxis.api.server:app`
    directly: the token is printed only by the launcher, so a portal started that way cannot be
    logged into.

You now see **Set up your data**, the setup screen, with five numbered steps across the top.

## Choose the language model

Setup step 1, **The language model**, is what answers questions, writes queries and describes
your tables. It comes first because the data model is built with it, and a wrong key is cheaper
to find before you start two deployments.

1. Pick a provider: OpenAI, Azure OpenAI, Anthropic, Gemini, Ollama, any OpenAI-compatible
   server, or anything else through LiteLLM. Its fields appear below.
2. Type the model, such as `gpt-5.1`, and the provider's key or address.
3. Click **Test and save**. Praxis sends one short message; only if it answers is anything
   saved. The key is stored in `praxis.db` and no page shows it again.

**Advanced** holds a cheaper model for building the data model, which makes one call per table,
and how hard the model reasons. Both can be changed later in **Setup › Assistant**.

Anthropic, Gemini, Ollama and LiteLLM need their package; `make install` installs all of them. A
form missing one says which `uv sync --extra` to run.

When it answers, **Continue →** opens setup step 2.

**Next:** [2. Connect your warehouse](connect.md)

## Good to know

### The browser app is built, not committed

Vite hashes its file names, so a committed build would conflict on every branch. A fresh clone
therefore has no browser app, and `praxis` answers
`503 The frontend has not been built. Run make web.` until you run `make web-build` (or `make web`,
which builds and then serves). The build goes into `src/praxis/api/static/`, inside the
package, because that is the only directory the Python wheel ships.

For frontend work, `npm run dev` in `src/web/` gives hot reload against a running `praxis`.

### Make targets

| Command | Does |
|---|---|
| `make install` | `uv sync --all-groups --all-extras` |
| `make web` | build the browser app, then start the portal |
| `make web-build` | build the browser app only |
| `make serve` | start the portal only (`uv run praxis`) |
| `make test` | the test suite — no containers, no LLM calls |
| `make lint` | `ruff check` and `ruff format --check` |
| `make fmt` | format and auto-fix |
| `make docs` | serve this documentation with live reload at <http://127.0.0.1:8001> |
| `make docs-build` | build this documentation into `site/`, failing on any broken link |

Nothing in the Makefile starts a service. The semantic deployment and the sandbox are published
images, brought up from the compose files the portal gives you — see
[The two deployments](../operations/deployment.md).
