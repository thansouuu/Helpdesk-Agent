"""TF9: phía client — agent gọi Tool qua MCP thay vì import hàm Tool trực tiếp.

Dựa trên mẫu s4_04_mcp_agent.py. Mỗi lần gọi: khởi động `src/mcp_server.py` qua stdio, gọi đúng một
Tool, đóng kết nối. Đơn giản và không giữ trạng thái giữa các lượt (đổi lại mỗi lần gọi chậm hơn ~1 giây).

Không bao giờ raise: server lỗi/không khởi động được thì trả {"ok": false, "error", "hint"} như mọi Tool.
Mỗi lời gọi ghi một sự kiện `mcp_call` vào trace (bằng chứng lời gọi đi qua MCP).
"""
import asyncio
import os
import sys
import time
from pathlib import Path

import tracelog as trace

SERVER = Path(__file__).resolve().with_name("mcp_server.py")
TIMEOUT = 30          # giây, cho cả khởi động server + gọi Tool


def _transport():
    from fastmcp.client.transports import PythonStdioTransport
    # stdio không tự truyền biến môi trường cho server: truyền các biến HELPDESK_* (vd HELPDESK_TODAY)
    env = {k: v for k, v in os.environ.items() if k.startswith("HELPDESK_")}
    env["FASTMCP_LOG_LEVEL"] = "WARNING"           # bớt log INFO của server ra terminal
    return PythonStdioTransport(SERVER, env=env, python_cmd=sys.executable)


async def _call(name: str, args: dict) -> dict:
    from fastmcp import Client
    async with Client(_transport(), timeout=TIMEOUT) as client:
        res = await client.call_tool(name, args, raise_on_error=False)
        if res.is_error:
            text = res.content[0].text if res.content else "không rõ"
            return {"ok": False, "error": f"MCP tool lỗi: {text[:200]}", "hint": "kiểm tra tham số theo schema của Tool"}
        return res.data


async def _list() -> list[str]:
    from fastmcp import Client
    async with Client(_transport(), timeout=TIMEOUT) as client:
        return [t.name for t in await client.list_tools()]


def call(name: str, args: dict) -> dict:
    """Gọi một Tool qua MCP (đồng bộ, dùng được trong vòng lặp agent hiện tại)."""
    t0 = time.perf_counter()
    try:
        res = asyncio.run(asyncio.wait_for(_call(name, args), TIMEOUT + 5))
        if not isinstance(res, dict):
            res = {"ok": False, "error": "MCP trả về dữ liệu không đúng dạng", "hint": "chuyển nhân viên hỗ trợ"}
    except Exception as e:                        # thiếu fastmcp, server không chạy được, timeout...
        res = {"ok": False, "error": f"không gọi được Tool qua MCP: {type(e).__name__}",
               "hint": "thử lại sau; nếu vẫn lỗi thì chuyển nhân viên hỗ trợ"}
    trace.log("mcp_call", tool=name, transport="stdio", server="src/mcp_server.py",
              ok=res.get("ok"), ms=round((time.perf_counter() - t0) * 1000))
    return res


def list_tools() -> list[str]:
    """Danh sách Tool mà MCP server đang expose."""
    return asyncio.run(asyncio.wait_for(_list(), TIMEOUT + 5))
