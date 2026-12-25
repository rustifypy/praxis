# Choose the language model

*The language model answers every chat, writes every query and describes your tables. You chose
one in the setup wizard's first step; **Setup → Assistant** is where you change it, and the
limits every agent works within.*

A change applies to the next turn. Nothing restarts, and no chat already open is interrupted.

## Change the model, or its key

**Language model** shows the provider praxis answers with. Choose a provider, type the model and
its key or address, and click **Test and save**. Praxis sends one short message and saves only if
it answers, so a wrong key or a model name your account cannot use is caught here rather than in
the middle of a question.

Testing a provider makes it the one praxis answers with. The provider you used before is kept
under **Other providers**, with its key, so switching back is **Use** — no key to find again.

A key is never shown again once saved: the field reads `set · ••••` and its last four characters.
**Replace** types a new one, **Clear** removes it, and with the key cleared the setup wizard opens
again on its first step until a provider answers.

| Provider | Needs |
|---|---|
| OpenAI | a key. A base URL only for a proxy |
| Azure OpenAI | the endpoint and API version (`2025-03-01-preview` or later, for the thinking panel); a key, or Azure AD sign-in without one |
| Anthropic, Gemini | a key, and their package (`make install` has it) |
| Ollama | where it listens, and its package. Tick **The model can think** only for a model that can |
| OpenAI-compatible (vLLM, LM Studio, llama.cpp) | the server's address. Most ignore the key |
| LiteLLM, for anything else | a model such as `bedrock/<model-id>`, and its package |

## When the provider changes

A chat remembers its earlier turns in the provider's own format, and another provider refuses
them. **When a chat's history came from another provider** chooses what happens:

- **Refuse, and say why** — the turn stops and asks you to start a new chat. Nothing is lost.
- **Start a new thread on this provider** — the chat carries on, but the model no longer sees
  the turns before the switch. They stay in the transcript, and switching back finds them.

## Reasoning and building

| Setting | What it does |
|---|---|
| **Reasoning effort** | How hard the model thinks. **off** is for a model that cannot reason, which refuses the request otherwise |
| **Reasoning summary** | OpenAI and Azure only. **detailed** fills the thinking panel; **auto** often leaves it empty |
| **Model for building the data model** | Building describes every table in one call each. Name a cheaper model here to put that work on it; empty uses the language model |

## Limits

Each has a default that suits most warehouses. A changed one shows **Reset to …** beneath it.

| Limit | Default | Change it when |
|---|---|---|
| **Rows in an answer** | 5,000 | A chat, a board tile or an MCP client needs more rows from one query |
| **Query timeout** | 60 s | Large queries are given up on. It must stay under the model store's 120 s, so it is refused at or above that |
| **Rows an Agent may extract** | 5,000,000 | A Phase's extract is refused for size. Past this it writes nothing, rather than a file that looks finished |
| **Values carried by a lookup** | 5,000 | A [question across two warehouses](chat.md#questions-across-two-warehouses) is refused for carrying too many keys |
| **Show a script before it runs** | on | Off runs every chat script without asking. It is a moment to read what the agent wrote, not the safety boundary — the sandbox holds no credential |

**Save** applies every change at once. A value out of bounds is refused in the bar beside it, and
nothing is saved.

## A field you cannot change

A field set in the environment or `.env` is locked, and says which variable holds it. The
environment wins over what Setup stores, so a CI run or a wiped database can start already
configured. Remove the variable and restart praxis to manage it here instead.
[Configuration](../operations/configuration.md) lists every one.
