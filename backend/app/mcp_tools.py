import asyncio
from contextlib import asynccontextmanager

from anyio import from_thread
from fastapi import HTTPException
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@asynccontextmanager
async def session(url):
    async with streamable_http_client(url) as (reader, writer, _):
        async with reader, ClientSession(reader, writer) as client:
            await client.initialize()
            yield client


async def list_tools(client):
    tools = []
    cursor = None
    seen = set()
    names = set()
    while True:
        page = await client.list_tools(cursor=cursor)
        for tool in page.tools:
            if tool.name in names:
                raise ValueError("工具清单含有重名工具")
            names.add(tool.name)
        tools.extend({"name": tool.name, "description": tool.description or "", "schema": tool.inputSchema}
                     for tool in page.tools)
        cursor = page.nextCursor
        if len(tools) > 256 or cursor in seen:
            raise ValueError("工具清单过大或分页异常")
        if not cursor:
            return tools
        seen.add(cursor)


async def exchange(url, tool, arguments, before_call):
    async with asyncio.timeout(45):
        async with session(url) as client:
            listed = await list_tools(client)
            if tool is None:
                return listed
            if tool not in listed:
                raise ValueError("工具定义已变更，请重新登记")
            if before_call and not await asyncio.to_thread(before_call):
                return None
            result = await client.call_tool(tool["name"], arguments)
            if result.isError:
                raise ValueError("服务报告工具执行失败")
            return result.model_dump(mode="json", exclude_none=True)


def contact(url, tool=None, arguments=None, *, before_call=None):
    try:
        # FastAPI runs these sync routes in AnyIO worker threads. Reuse the app event loop.
        return from_thread.run(exchange, url, tool, arguments, before_call)
    except Exception as exc:
        raise HTTPException(502, "MCP 连接、清单核验或工具执行失败，请检查服务及已登记版本。") from exc
