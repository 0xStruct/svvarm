import json
import sys
from contextlib import asynccontextmanager

import anyio
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from svvarm.replay import replay
from svvarm.server import INBOX


@asynccontextmanager
async def client(path, name, handler=None):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "svvarm.cli", "mcp", "--agent", name, "--db", str(path)],
    )
    async with (
        stdio_client(params) as streams,
        ClientSession(*streams, message_handler=handler) as session,
    ):
        status = await session.initialize()
        assert status.capabilities.resources.subscribe
        yield session


async def call(client, name, **args):
    result = await client.call_tool(name, args)
    assert not result.isError, result.content
    return result.structuredContent


async def exchange(path):
    arrived = anyio.Event()

    async def handle(message):
        if isinstance(message, types.ServerNotification) and isinstance(
            message.root, types.ResourceUpdatedNotification
        ):
            assert message.root.params.uri == INBOX
            arrived.set()

    async with client(path, "codex", handle) as c, client(path, "claude") as a:
        assert "get_alert" in {t.name for t in (await c.list_tools()).tools}
        assert (await c.list_resources()).resources[0].uri == INBOX
        await c.subscribe_resource(INBOX)
        plan = await call(
            c,
            "announce_intent",
            topic="print",
            body="Implement print screen",
            unit="mm",
        )
        assert plan["inbox"] == []
        fact = await call(
            a,
            "publish_discovery",
            topic="layout",
            body="Publisher sends inches",
            unit="inches",
            evidence="spec:3",
        )
        assert not fact["routed"]
        link = await call(
            a,
            "link_topics",
            topic="print",
            upstream="layout",
            body="Pass through scale",
        )
        assert link["routed"] == 1
        with anyio.fail_after(5):
            await arrived.wait()
        resource = json.loads((await c.read_resource(INBOX)).contents[0].text)
        alert = resource[0]
        assert alert["refs"] == [fact["event"], link["event"], plan["event"]]
        assert (await call(c, "get_event", event=fact["event"]))["record"][
            "evidence"
        ] == "spec:3"
        assert (await a.call_tool("acknowledge", {"alert": alert["id"]})).isError
        assert not (await call(c, "acknowledge", alert=alert["id"]))["inbox"]
        await c.unsubscribe_resource(INBOX)
        assert (
            await c.call_tool(
                "publish_discovery", {"agent": "other", "topic": "x", "body": "x"}
            )
        ).isError
        assert (await a.call_tool("close_event", {"event": plan["event"]})).isError
        await call(c, "close_event", event=plan["event"])
        assert not (await call(a, "publish_discovery", topic="print", body="Update"))[
            "routed"
        ]
    async with client(path, "codex") as restarted:
        result = await call(restarted, "get_briefing", query="spec:3")
        assert result["memory"][0]["id"] == fact["event"]
        assert not result["inbox"]


def test_two_processes(tmp_path):
    anyio.run(exchange, tmp_path / "db")


def test_saved_savant_inbox(tmp_path):
    db = tmp_path / "db"
    replay(db, True)

    async def read():
        async with client(db, "Gemini-19") as c:
            alert = (await call(c, "check_inbox"))["inbox"][0]
            assert alert["category"] == "Savant" and alert["refs"] == [648, 3846, 5978]

    anyio.run(read)


def test_project_launchers(tmp_path):
    import tomllib

    from svvarm.connect import configs

    files = configs(tmp_path)
    codex = tomllib.loads(files[".codex/config.toml"])["mcp_servers"]["svvarm"]
    claude = json.loads(files[".mcp.json"])["mcpServers"]["svvarm"]

    async def launch(cfg, tool, **args):
        params = StdioServerParameters(command=cfg["command"], args=cfg["args"])
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            return await call(session, tool, **args)

    async def handoff():
        f = await launch(
            claude, "publish_discovery", topic="cache", body="Existing implementation"
        )
        p = await launch(
            codex, "announce_intent", topic="cache", body="Add implementation"
        )
        assert (f["agent"], p["agent"]) == ("claude", "codex")
        assert p["inbox"][0]["refs"] == [1, 2]

    anyio.run(handoff)


def test_incremental_stdio_restart_and_polling(tmp_path):
    async def run(path):
        async with client(path, "a") as reader, client(path, "b") as publisher:
            await call(reader, "announce_intent", topic="x", body="Plan", cursor=0)
            fact = await call(
                publisher, "publish_discovery", topic="x", body="Check crop marks"
            )
            result = await call(reader, "check_inbox", cursor=0)
            assert result == await call(reader, "check_inbox", cursor=0)
            assert result["changes"] == [{"alert": 1, "kind": "new", "cursor": 1}]
            assert "inbox" not in result
            assert (await publisher.call_tool("get_alert", {"alert": 1})).isError
            first = await call(reader, "get_alert", alert=1, limit=1)
            assert first["evidence"][0]["id"] == fact["event"]
            for tool, args in [
                ("get_alert", {"limit": 0}),
                ("get_alert", {"max_bytes": 10}),
                ("check_inbox", {"cursor": -1}),
            ]:
                assert (await reader.call_tool(tool, args)).isError
        async with client(path, "a") as reader, client(path, "b") as publisher:
            cursor = result["cursor"]
            assert (await call(reader, "check_inbox", cursor=cursor))["changes"] == []
            assert len((await call(reader, "check_inbox"))["inbox"]) == 1

            async def close():
                await anyio.sleep(0.35)
                await call(publisher, "close_event", event=fact["event"])

            async with anyio.create_task_group() as tasks:
                tasks.start_soon(close)
                changed = await call(
                    reader, "check_inbox", wait_seconds=4, cursor=cursor
                )
            assert changed["changes"] == [
                {"alert": 1, "kind": "invalidated", "cursor": 2}
            ]
            assert (
                await reader.call_tool(
                    "get_alert", {"alert": 1, "offset": first["next_offset"]}
                )
            ).isError
            assert not (await call(reader, "get_event", event=1, cursor=2))["changes"]

    anyio.run(run, tmp_path / "db")
