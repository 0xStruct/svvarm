import json
import os
import tomllib

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from svvarm.connect import ANTIGRAVITY, CLAUDE, CODEX, check, init
from svvarm.memory import Memory
from svvarm.server import REVIEW_SERVER, REVIEW_TOOL

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def launchers(project):
    codex = tomllib.loads((project / CODEX).read_text())["mcp_servers"]
    antigravity = json.loads((project / ANTIGRAVITY).read_text())["mcpServers"]
    return codex, antigravity


async def call(session, intent=None):
    result = await session.call_tool(
        REVIEW_TOOL, {} if intent is None else {"intent": intent}
    )
    assert not result.isError, result.content
    assert "PRIVATE_76" not in result.model_dump_json()
    return result.structuredContent


async def test_checkpoint_configuration_is_opt_in_and_checks_both_hosts(tmp_path):
    normal = tmp_path / "normal"
    normal.mkdir()
    init(normal)
    original = (normal / CODEX).read_text()
    init(normal, review_checkpoint=True)
    assert (normal / CODEX).read_text() == original
    assert all(REVIEW_SERVER not in config for config in launchers(normal))
    assert not (await check(normal, review_checkpoint=True))["ok"]

    project = tmp_path / "review only ? #"
    project.mkdir()
    init(project, review_checkpoint=True)
    assert not (project / CLAUDE).exists()
    codex, antigravity = launchers(project)
    assert set(codex) == set(antigravity) == {REVIEW_SERVER}
    assert antigravity[REVIEW_SERVER]["tools"] == {REVIEW_TOOL: {"eager": True}}
    result = await check(project, review_checkpoint=True)
    assert result["ok"] and result["mode"] == "review_checkpoint"
    assert not (project / ".svvarm/memory.sqlite").exists()


@pytest.mark.parametrize("index,agent", [(0, "codex"), (1, "antigravity")])
async def test_generated_launcher_tracks_revision_restart_and_outage(
    tmp_path, index, agent
):
    init(tmp_path, review_checkpoint=True)
    launcher = launchers(tmp_path)[index][REVIEW_SERVER]
    params = StdioServerParameters(
        command=launcher["command"],
        args=launcher["args"],
        env={**os.environ, "SUBQ_API_KEY": "PRIVATE_76_PROVIDER_CANARY"},
    )
    path = tmp_path / ".svvarm/memory.sqlite"
    store = Memory(path)
    old = store.record("peer", "discovery", "feed", "PRIVATE_76_SOURCE", unit="mm")[
        "event"
    ]
    store.record("peer", "link", "trim", "PRIVATE_76_LINK", upstream="feed")
    first = store.record(agent, "intent", "trim", "PRIVATE_76_PLAN", unit="inches")[
        "event"
    ]
    foreign = store.record(
        "other", "intent", "trim", "PRIVATE_76_FOREIGN", unit="inches"
    )["event"]

    with anyio.fail_after(20):
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            hello = await session.initialize()
            assert hello.serverInfo.name == REVIEW_SERVER
            assert [tool.name for tool in (await session.list_tools()).tools] == [
                REVIEW_TOOL
            ]
            assert hello.capabilities.resources is None
            assert (await session.call_tool("get_event", {"event": old})).isError
            assert (await session.call_tool(REVIEW_TOOL, {"intent": 2**63})).isError
            assert await call(session, foreign) == {
                "status": "no_active_intent",
                "intent": None,
            }
            assert await call(session, first) == {"status": "warning", "intent": first}
            new = store.record(
                "peer",
                "discovery",
                "feed",
                "PRIVATE_76_REVISED_SOURCE",
                unit="inches",
                supersedes=old,
            )["event"]
            revision = store.record(
                agent,
                "intent",
                "trim",
                "PRIVATE_76_REVISED_PLAN",
                unit="inches",
                supersedes=first,
            )["event"]
            assert await call(session, first) == {"status": "clear", "intent": revision}
            assert await call(session) == {"status": "clear", "intent": revision}
            store.close("peer", new)

        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            assert await call(session, first) == {"status": "gap", "intent": revision}
            paused = path.with_suffix(".paused")
            path.rename(paused)
            try:
                assert await call(session, first) == {
                    "status": "unavailable",
                    "intent": None,
                }
                assert not path.exists()
            finally:
                paused.rename(path)
            assert await call(session, first) == {"status": "gap", "intent": revision}
            store.close(agent, revision)
            assert await call(session, first) == {
                "status": "no_active_intent",
                "intent": None,
            }
            untyped = store.record(agent, "intent", "trim", "PRIVATE_76_WITHOUT_UNIT")[
                "event"
            ]
            assert await call(session) == {"status": "no_contract", "intent": untyped}
