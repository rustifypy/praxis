"""Both agents are constructible.

Nothing here calls a model — `build_model` is replaced with a fake, because what these assert is
the wiring `create_agent` is handed, not an answer. The editor agent shipped for one commit with
`AuditLog(user="local")` in its middleware list, and `AgentMiddleware.__init__` is
`object.__init__`, so every edit turn died at construction with "AuditLog() takes no arguments"
while the query agent — the same middleware, called with no arguments — was fine. Constructing
both is the only thing that catches an argument one of them cannot take.
"""

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

from praxis.llm_turn import build as agent_build
from praxis.llm_turn.session import Session
from praxis.llm_turn.tools.dashboards import DashboardContext
from praxis.llm_turn.tools.editor import EditContext


@pytest.fixture(autouse=True)
def fake_model(monkeypatch):
    monkeypatch.setattr(
        agent_build, "build_model", lambda **_: GenericFakeChatModel(messages=iter([]))
    )


def test_editor_agent_builds():
    assert agent_build.build_editor_agent(EditContext(store=None, ref="sales"), "sales")


async def test_query_agent_builds(catalog):
    assert await agent_build.build_agent(
        Session(catalog=catalog, client=None),
        DashboardContext(catalog=catalog),
    )


async def test_the_warehouses_section_names_each_key_and_the_rule(monkeypatch):
    from praxis.core.warehouses import Warehouse
    from praxis.llm_turn import prompts

    async def listed():
        return [
            Warehouse(key="retail", driver="postgres", label="Retail", description="Stores"),
            Warehouse(key="crm", driver="postgres"),
        ]

    monkeypatch.setattr(prompts.warehouses, "listed", listed)
    section = await prompts.warehouses_section({"retail", "crm"}, "chat")
    assert "2 warehouses" in section
    assert "- `retail` — Retail: Stores" in section and "- `crm` — crm" in section
    assert "export_result" in section
    only = await prompts.warehouses_section({"retail"}, "phase")
    assert "`crm`" not in only and "extract" in only
    assert await prompts.warehouses_section(set(), "chat") == ""
    assert prompts.build_system_prompt(warehouses=section).index("## Warehouses") > 0
