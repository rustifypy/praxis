# Operating

This section is for whoever brings up Praxis's services and keeps them running. A first
install is [Get started](../getting-started/index.md); this is everything after it.

**The portal runs nothing.** It holds warehouse settings, mints secrets, renders a `docker compose` file
per service, and is told where those services are. It never starts, stops or watches a container.
So there are three things to run, owned separately:

```mermaid
flowchart LR
    P["Praxis<br/>the portal you open"]
    M["Semantic layer<br/>answers questions about the data"]
    S["Sandbox<br/>runs Python"]
    W[("Your warehouse")]
    P -- asks --> M
    P -- runs code in --> S
    M -- reads --> W
```

| | What it is | How it runs | Address |
|---|---|---|---|
| **Praxis** | the portal: warehouse settings, chats, dashboards, Agents | `praxis`, on your machine | `127.0.0.1:8420` |
| **Semantic layer** | the model store, with Cube and Cube Store behind it | its own compose file, `praxis-semantic-<id>` | `127.0.0.1:8000` |
| **Sandbox** | where the agent runs Python | its own compose file, `praxis-sandbox-<id>` | `127.0.0.1:8600` |

Only the semantic layer connects to your warehouse; the sandbox holds no credential at all. What
is inside each compose file is in [The two deployments](deployment.md).

| Page | What it covers |
|---|---|
| [The two deployments](deployment.md) | What each compose file contains, and the connect → hand over → paste addresses sequence |
| [Configuration](configuration.md) | What is chosen in Setup › Assistant, and the settings read from the environment |
| [Security](security.md) | Where secrets live, what holds which credential, what is exposed |
| [Upgrading](upgrading.md) | Image pins, and why a pin is the only compatibility control |
| [Troubleshooting](troubleshooting.md) | Every common error, by the words you see |
