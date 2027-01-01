"""连续请求必须复用同一条连接。用真的 TCP 服务测，MockTransport 看不出连接是否被丢弃。"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from app.llm.base import ChatMessage
from app.llm.openai_compat import OpenAICompatGateway
from scripts.bench import hit_engine

pytestmark = pytest.mark.anyio

CHUNK = {"choices": [{"index": 0, "delta": {"content": "好"}, "finish_reason": "stop"}]}


@asynccontextmanager
async def server(close_stream: bool = True):
    count = {"connections": 0}
    writers = []

    async def handle(reader, writer):
        count["connections"] += 1
        writers.append(writer)
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).decode().lower()
                size = next(x for x in head.split("\r\n") if x.startswith("content-length"))
                await reader.readexactly(int(size.split(":")[1]))
                writer.write(
                    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: text/event-stream\r\n\r\n"
                )
                body = f"data: {json.dumps(CHUNK)}\n\ndata: [DONE]\n\n".encode()
                writer.write(b"%x\r\n%s\r\n" % (len(body), body))
                await writer.drain()
                if close_stream:
                    await asyncio.sleep(0.005)  # 真实服务的结尾总会晚一点点到
                    writer.write(b"0\r\n\r\n")
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{srv.sockets[0].getsockname()[1]}/v1", count
    finally:
        for w in writers:
            w.close()
        srv.close()


async def test_gateway_reuses_one_connection():
    async with server() as (url, count):
        g = OpenAICompatGateway(url, "", "m")
        for _ in range(5):
            chunks = [c async for c in g.stream_chat([ChatMessage("user", "hi")])]
            assert "".join(c.delta for c in chunks) == "好"
        await g.aclose()
    assert count["connections"] == 1


async def test_bench_client_reuses_one_connection():
    async with server() as (url, count):
        async with httpx.AsyncClient() as client:
            for _ in range(5):
                assert (await hit_engine(client, url, {}, {})).error == ""
    assert count["connections"] == 1


async def test_server_that_never_ends_the_stream_does_not_hang():
    async with server(close_stream=False) as (url, _):
        g = OpenAICompatGateway(url, "", "m")
        t0 = asyncio.get_running_loop().time()
        chunks = [c async for c in g.stream_chat([ChatMessage("user", "hi")])]
        assert "".join(c.delta for c in chunks) == "好"
        assert asyncio.get_running_loop().time() - t0 < 1
        await g.aclose()
