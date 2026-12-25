# Upgrading

## The pin is the only compatibility control

Neither service offers a version handshake the portal can rely on. The model store reports no
contract at all; the sandbox reports a contract number (`1` today), and a mismatch is only a
warning. So **every image in a compose file is pinned**, and the pin is how a portal and its
services are kept compatible. A mismatch surfaces as an error at the first call, never at
startup.

| Image | Pinned to | Set in |
|---|---|---|
| Model store | `skshmjn/modelstore:0.3.0` | `core/deployenv.py` → `MODELSTORE_IMAGE` |
| Cube | `cubejs/cube:v1.7.26` | `core/deployenv.py` → `CUBE_VERSION` |
| Cube (Databricks) | `cubejs/cube:v1.7.26-jdk` | `core/deployenv.py` → `CUBE_JDK_IMAGE` |
| Cube Store | `cubejs/cubestore:v1.7.26` (`-arm64v8` on arm64) | `core/deployenv.py` → `CUBESTORE_IMAGE` |
| Sandbox | `skshmjn/praxis-sandbox:0.1.0` | `core/deployenv.py` → `SANDBOX_IMAGE` |

## Upgrading the portal

```bash
git pull
make install
make web          # rebuilds the browser app and restarts
```

If the new portal moved a pin, **download a fresh compose file** from the portal and run
`docker compose up -d` with it. Do not edit the image line in your old file: the rest of the file
may have changed too.

!!! warning "A deployment made before projects were named per deployment"
    Its stacks run as `praxis-semantic` and `praxis-sandbox`, and a fresh file names
    `praxis-semantic-<id>`. Run as it is, that file starts a second, empty stack beside the old
    one, and fails on the published port. Before `up -d`, change the fresh file's `name:` line
    back to the name the stack runs under (`docker compose ls` shows it), so the `model`
    volume, which holds every ref's model, carries over.

## Upgrading a service

Move the pin in `core/deployenv.py`, re-download the file, `docker compose up -d`. The `model`
volume carries over, so every ref's model survives.

## The database

`praxis.db` carries its schema version (`core.db.SCHEMA_VERSION`). A portal refuses a file
made by another version before the server starts, and prints the steps to start fresh:

1. Stop praxis.
2. Delete `praxis.db`, `praxis.db-wal`, `praxis.db-shm` and `drafts/` in `DATA_DIR`.
3. Start praxis. The wizard opens on its first step: choose and test the language model again —
   its key went with the file, unless the environment sets it.
4. Connect again. New secrets are minted, so download both compose files again and
   `docker compose up -d` with each.
5. Reconfigure every MCP client: its token went with the file.

The `model` volume is not touched, so every ref's model is still in the store — but the new
secrets give the deployment a new id, so the fresh semantic file names another compose project.
Change its `name:` line to the one the running stack has (`docker compose ls`) before `up -d`,
or it starts beside the old stack with an empty `model` volume. A warehouse's
password is in your semantic compose file, never in `praxis.db`. Agents are files, not rows, and
are never affected.
