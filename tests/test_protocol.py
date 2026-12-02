import sys

import pytest
from mcp import Client, StdioServerParameters

from krillion_mcp.auth import KeychainVault
from krillion_mcp.config import Config
from krillion_mcp.server import create_server


async def test_protocol_discovery_tools_resources_and_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(KeychainVault, "get", lambda _: None)
    server = create_server(Config(tmp_path, auto_sync=False))
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == {"get_status", "sync_history", "query_history"}
        for tool in tools:
            assert tool.output_schema
            assert "ctx" not in tool.input_schema.get("properties", {})
        query = next(t for t in tools if t.name == "query_history")
        assert query.annotations.read_only_hint is True
        sync = next(t for t in tools if t.name == "sync_history")
        assert sync.annotations.read_only_hint is False
        status = await client.call_tool("get_status", {})
        assert status.structured_content["authentication"] == "needs_login"
        result = await client.call_tool(
            "query_history", {"sql": "SELECT ? AS value", "parameters": [17]}
        )
        assert result.structured_content["rows"] == [[17]]
        bad = await client.call_tool("query_history", {"sql": "DROP TABLE games"})
        assert bad.is_error
        assert "query_rejected" in str(bad.content)
        resource = await client.read_resource("krillion://schema")
        assert "CREATE TABLE" in resource.contents[0].text
        names = {str(r.uri) for r in (await client.list_resources()).resources}
        assert names == {"krillion://schema", "krillion://data-guide"}


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_real_stdio_process(tmp_path, mode):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "krillion_mcp.cli", "--data-dir", str(tmp_path), "serve", "--no-auto-sync"],
    )
    async with Client(params, mode=mode) as client:
        assert len((await client.list_tools()).tools) == 3
        result = await client.call_tool("query_history", {"sql": "SELECT count(*) FROM games"})
        assert result.structured_content["rows"] == [[0]]


async def test_generated_tool_definitions_match_implementation():
    import json
    from pathlib import Path

    expected = json.loads(Path("examples/tool-definitions.json").read_text())
    tools = await create_server(Config.default()).list_tools()
    actual = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]
    assert actual == expected
