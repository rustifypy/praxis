"""`call` pairs a tool's end with its own start, whatever order concurrent calls finish in.

A Phase may ask for two prepared extracts at once and the second may finish first; pairing by
order would file each CSV under the other query on the Run page.
"""

import asyncio

from praxis.llm_turn.tools import trace


def test_concurrent_calls_end_with_their_own_call_id(monkeypatch):
    seen = []
    monkeypatch.setattr(trace, "emit", lambda event: seen.append(event.data))

    async def one(name: str, wait: float) -> None:
        trace.start("extract", name)
        await asyncio.sleep(wait)
        trace.end("extract", True, note=name)

    async def both() -> None:
        await asyncio.gather(one("slow", 0.05), one("fast", 0.0))

    asyncio.run(both())

    started = {e["label"]: e["call"] for e in seen if "label" in e}
    ended = {e["note"]: e["call"] for e in seen if "note" in e}
    assert [e.get("note") for e in seen if "note" in e] == ["fast", "slow"], "ends out of order"
    assert started == ended
    assert started["slow"] != started["fast"]
