"""Reading the access panel, flipping the switch, and rotating the token.

Every function takes the in-memory `Access` rather than loading the row: it is held on
`app.state` and written through, so the request guard tests one copy per request instead of
opening the database on every tool call. Which means these mutate that object *and* persist it,
and a caller that forgets the second half leaves a process disagreeing with its own database.

No `HTTPException` here. There is nothing to refuse — the panel is reachable whenever the portal
is, and whether access is *enabled* is a field on the answer rather than a status code.
"""

import json
import secrets

from ...core import access
from ...core.access import Access
from .dto import AccessStatus, ClientConfig, Connection, Enabled, RotatedToken, ToolInfo


def config_for(found: Access, base_url: str) -> ClientConfig:
    """Where a client points, and the two ways of telling one so.

    `base_url` is the address this request arrived on and not `settings.web_host`: reached over a
    tunnel or a LAN address, the settings pair still says 127.0.0.1, which is a config that cannot
    work from wherever the person actually is.

    One URL for every connection: the token says which ref. The server is named for the ref, so
    two connections can sit side by side in one client.

    `mcp-remote` is the shim because Claude Desktop's own connectors expect OAuth while this takes
    a bearer token.
    """
    url = f"{base_url.rstrip('/')}/mcp"
    name = f"praxis-{found.ref}" if found.ref else "praxis"
    header = f"Authorization: Bearer {found.token}"
    desktop = {
        "mcpServers": {
            name: {"command": "npx", "args": ["-y", "mcp-remote", url, "--header", header]}
        }
    }
    return ClientConfig(
        url=url,
        desktop=json.dumps(desktop, indent=2),
        cli=f'claude mcp add --transport http {name} {url} --header "{header}"',
    )


async def panel(connections: dict[str, Access], ref: str, server, base_url: str) -> AccessStatus:
    """The panel for one ref's connection. The tool list is read off the running server, never
    named again here."""
    tools = await server.list_tools()
    found = connections.get(ref) or Access(enabled=False, token="", ref=ref)
    return AccessStatus(
        ref=ref,
        enabled=found.enabled,
        token=found.token,
        tools=[ToolInfo(name=tool.name, description=tool.description or "") for tool in tools],
        connections=[
            Connection(ref=c.ref, enabled=c.enabled)
            for c in sorted(connections.values(), key=lambda c: c.ref)
        ],
        **config_for(found, base_url).model_dump(),
    )


async def set_enabled(connections: dict[str, Access], ref: str, enabled: bool) -> Enabled:
    """Flip one connection and persist it; switching on a ref with none makes its connection.
    Off is the meaningful direction: on opens that ref's warehouses to whatever holds the
    token."""
    found = connections.get(ref)
    if found is None:
        if not enabled:
            return Enabled(enabled=False)
        connections[ref] = await access.create(ref)
        return Enabled(enabled=True)
    found.enabled = enabled
    await access.save(found)
    return Enabled(enabled=found.enabled)


async def rotate(found: Access, base_url: str) -> RotatedToken:
    """Mint a new token for one connection and persist it.

    **Invalidates every config already pasted anywhere**, which is the point — it is how access is
    taken back, and the panel says so before the button is pressed.
    """
    found.token = secrets.token_urlsafe(24)
    await access.save(found)
    return RotatedToken(token=found.token, **config_for(found, base_url).model_dump())


async def revoke(connections: dict[str, Access], ref: str) -> None:
    """A deleted ref's connection goes from memory and the row; its token answers 401 at once."""
    if ref and connections.pop(ref, None) is not None:
        await access.delete(ref)
