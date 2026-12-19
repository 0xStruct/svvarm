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


def test_phase_two_handoff(tmp_path):
    async def run(path):
        async with client(path, "claude") as owner, client(path, "codex") as next_agent:

            async def publish(kind, body, **fields):
                return (
                    await call(
                        owner,
                        "publish_memory",
                        kind=kind,
                        topic="preview",
                        scope="stable",
                        body=body,
                        evidence="layout.md:5",
                        **fields,
                    )
                )["event"]

            old = await publish("decision", "Use whole inches")
            failure = await publish(
                "failed_approach",
                "Round early",
                reason="Fractional widths were lost",
                assumptions={"layout": "v2"},
            )
            plan = await call(
                owner,
                "announce_intent",
                topic="preview",
                scope="stable",
                body="Implement converter",
                resources=["convert.py"],
                objective="Keep precision",
                completion_checks=["Run layout tests"],
            )
            await call(
                next_agent,
                "announce_intent",
                topic="preview",
                scope="stable",
                body="Review converter",
                resources=["tests.py"],
                assumptions={"layout": "v2"},
            )
            previous = await call(next_agent, "check_inbox")
            assert {a["category"] for a in previous["inbox"]} == {
                "Decision",
                "Failed approach",
            }
            new = await publish(
                "decision", "Preserve fractional inches", supersedes=old
            )
            briefing = await call(
                next_agent, "get_briefing", topic="preview", scope="stable"
            )
            records = {r["id"]: r for r in briefing["memory"]}
            assert old not in records
            assert records[new]["body"] == "Preserve fractional inches"
            assert records[new]["supersedes"] == old
            assert records[failure]["reason"] == "Fractional widths were lost"
            remaining = records[plan["event"]]
            assert remaining["agent"] == "claude" and remaining[
                "completion_checks"
            ] == ["Run layout tests"]
            assert all(old not in a["refs"] for a in briefing["inbox"])
            assert (await call(next_agent, "get_event", event=old))["record"][
                "superseded_by"
            ] == new
            await call(owner, "close_event", event=failure)
            current = (await call(next_agent, "get_alert"))["alert"]
            assert current["refs"][0] == new
            await call(owner, "close_event", event=new)
            assert not (await call(next_agent, "check_inbox"))["inbox"]
            assert (
                await next_agent.call_tool(
                    "publish_memory",
                    {"kind": "intent", "topic": "x", "body": "bad", "evidence": "x"},
                )
            ).isError

    anyio.run(run, tmp_path / "db")


async def recovery_handoff(path):
    async with client(path, "claude") as author, client(path, "codex") as worker:
        old = await call(
            author,
            "publish_memory",
            kind="decision",
            topic="paper",
            body="Use inches",
            evidence="spec:1",
        )
        failure = await call(
            author,
            "publish_memory",
            kind="failed_approach",
            topic="paper",
            body="Rounded early",
            reason="Lost fractions",
            evidence="test:7",
        )
        await call(author, "publish_discovery", topic="box", body="Unrelated bonus")
        await call(
            worker,
            "announce_intent",
            topic="preview",
            body="Update width conversion",
            dependencies=["paper"],
        )
        brief = await call(worker, "focus_briefing")
        saved = await call(
            worker,
            "save_checkpoint",
            objective="Preserve precision",
            progress=[old["event"]],
            obligations=["Run width tests", "Compare both profiles"],
            failed_attempts=[failure["event"]],
            cursor=0,
        )
    async with client(path, "claude") as author:
        current = await call(
            author,
            "publish_memory",
            kind="decision",
            topic="paper",
            body="Use exact millimetres",
            evidence="spec:2",
            supersedes=old["event"],
        )
    async with client(path, "codex") as restarted:
        reply = await call(
            restarted, "resume_checkpoint", checkpoint=saved["checkpoint"]
        )
        assert reply["retired_evidence"] == [
            {"event": old["event"], "superseded_by": current["event"]}
        ]
        expected = {"Run width tests", "Compare both profiles"}
        missing = expected - set(reply["open_obligations"])
        assert not missing and "Review changed evidence" in reply["next_step"]
        assert (
            reply["changes_since_checkpoint"]["items"][0]["body"]
            == "Use exact millimetres"
        )
        unrelated = sum(item["body"] == "Unrelated bonus" for item in brief["items"])
        assert unrelated == 0
        assert reply["failed_attempts"] == [failure["event"]]
        return {
            "briefing_size": brief["estimated_size"],
            "estimator": brief["estimator"],
            "missed_obligations": len(missing),
            "irrelevant_inclusions": unrelated,
            "recovery_calls": 1,
        }


def test_recovery_handoff(tmp_path):
    anyio.run(recovery_handoff, tmp_path / "db")


def test_revision_reaches_next_inbox_check_during_work(tmp_path):
    """Exercise the check-before-write workflow with independent MCP sessions."""

    async def run(path):
        unsolicited = []

        async def receive(message):
            if isinstance(message, types.ServerNotification) and isinstance(
                message.root, types.ResourceUpdatedNotification
            ):
                unsolicited.append(message.root.params.uri)

        async with (
            client(path, "worker", receive) as worker,
            client(path, "release-desk") as publisher,
        ):
            plan = await call(
                worker,
                "announce_intent",
                topic="print/trim",
                body="Prepare a test print card",
                cursor=0,
            )
            assert plan["changes"] == []
            published = await call(
                publisher,
                "publish_memory",
                kind="decision",
                topic="print/trim",
                body="Use a trim width of 57 mm",
                evidence="Synthetic release sheet row 2",
            )
            assert published["routed"] == 1
            changes = await call(worker, "check_inbox", cursor=plan["cursor"])
            (change,) = changes["changes"]
            packet = await call(worker, "get_alert", alert=change["alert"])
            assert change["kind"] == "new"
            assert packet["alert"]["recipient"] == "worker"
            assert [item["id"] for item in packet["evidence"]] == [
                published["event"],
                plan["event"],
            ]
            assert packet["evidence"][0]["body"] == "Use a trim width of 57 mm"
            assert unsolicited == []

    anyio.run(run, tmp_path / "active.sqlite")
