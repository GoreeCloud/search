"""Opt-in beta qualification with the official MCP Python client, synthetic data only."""
import asyncio
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    root = Path(__file__).resolve().parents[1]
    fixture = await asyncio.create_subprocess_exec(
        sys.executable, "-u", "tests/browser_fixture.py", cwd=root,
        env={"PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"},
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        port = int(await asyncio.wait_for(fixture.stdout.readline(), timeout=10))
        params = StdioServerParameters(command=sys.executable, args=[str(root / "mcp_server.py")],
            env={"SEARCH_URL": f"http://127.0.0.1:{port}",
                 "SEARCH_API_KEY": "synthetic-browser-fixture-key-not-secret",
                 "PYTHONDONTWRITEBYTECODE": "1"})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                info = await client.initialize()
                assert info.server_info.name == "GoreeCloud Search"
                tools = await client.list_tools()
                assert [tool.name for tool in tools.tools] == ["search_web","calculate_local","convert_local","date_local"]
                arithmetic=await client.call_tool("calculate_local",{"expression":"0.1 + 0.2"})
                assert not arithmetic.is_error
                assert json.loads(arithmetic.content[0].text)["result"]=="0.3"
                converted=await client.call_tool("convert_local",{"expression":"1 mi to km"})
                assert not converted.is_error
                assert json.loads(converted.content[0].text)["result"]=="1.609344"
                date=await client.call_tool("date_local",{"expression":"2024-02-28 + 1 day"})
                assert not date.is_error
                assert json.loads(date.content[0].text)["result"]=="2024-02-29"
                library = await client.call_tool("search_web", {"q": "synthetic"})
                assert not library.is_error
                assert json.loads(library.content[0].text)["sources"] == {"library": "ok"}
                denied = await client.call_tool("search_web", {"q": "synthetic", "scope": "web"})
                assert denied.is_error
                allowed = await client.call_tool("search_web",
                    {"q": "synthetic-locale", "scope": "all", "confirm_upstream": True, "language": "fr-CA"})
                assert not allowed.is_error
                assert json.loads(allowed.content[0].text)["sources"] == {"web": "partial", "library": "ok"}
    finally:
        if fixture.returncode is None:
            fixture.terminate()
        await fixture.wait()
    print("MCP_SDK_BETA_SMOKE_PASS")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), timeout=35))
