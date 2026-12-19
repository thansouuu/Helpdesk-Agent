"""TF9: MCP server của Bông Nhỏ Shop — expose Tool tra đơn và tồn kho qua MCP (FastMCP, stdio).

Dựa trên mẫu s4_03_mcp_server.py. Mỗi Tool MCP chỉ bọc lại `tools.call_tool` nên giữ nguyên
Tool Contract: thành công {"ok": true, ...}, lỗi {"ok": false, "error", "hint"}, không raise.

Chạy riêng (stdio, thường do client tự khởi động):   python src/mcp_server.py
Tự kiểm (khởi động server qua stdio rồi gọi thử):     python src/mcp_server.py --selftest
Xem bằng MCP Inspector (cần Node):                   npx @modelcontextprotocol/inspector python src/mcp_server.py

Lưu ý: KHÔNG print ra stdout trong file này, vì stdout là kênh giao tiếp MCP (stdio).
"""
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fastmcp import FastMCP  # noqa: E402

import config  # noqa: E402
import tools  # noqa: E402

config.USE_MCP = False          # trong tiến trình server luôn gọi Tool trực tiếp, tránh vòng lặp MCP -> MCP

mcp = FastMCP("bong-nho-shop")


@mcp.tool
def track_order(order_id: str) -> dict:
    """Tra tình trạng giao hàng của MỘT đơn khi khách đưa mã đơn (dạng BN + 4 chữ số, ví dụ BN1024).
    Không dùng để đổi trả. Trả status, items, carrier, eta; không trả tên/SĐT chủ đơn. Chỉ đọc."""
    return tools.call_tool("track_order", {"order_id": order_id})


@mcp.tool
def check_stock(query: str) -> dict:
    """Tra tồn kho theo mã SKU (vd TSHIRT-WHT-M) hoặc tên sản phẩm (vd 'áo thun trắng size L').
    Không dùng để tra đơn. Trả danh sách sku, size, màu, stock, price. Chỉ đọc."""
    return tools.call_tool("check_stock", {"query": query})


def _selftest() -> int:
    """Khởi động chính file này như một MCP server (stdio) rồi gọi thử qua MCP client."""
    import json

    import mcp_client
    names = mcp_client.list_tools()
    print("Tool từ MCP server:", names)
    cases = [("track_order", {"order_id": "BN1024"}),
             ("track_order", {"order_id": "BN9999"}),        # đơn không có -> lỗi đúng dạng
             ("track_order", {"order_id": "abc"}),           # sai định dạng -> lỗi đúng dạng
             ("check_stock", {"query": "áo thun"}),
             ("check_stock", {"query": ""})]                 # rỗng -> lỗi đúng dạng
    good = set(names) == {"track_order", "check_stock"}
    for name, args in cases:
        via_mcp = mcp_client.call(name, args)
        direct = tools.call_tool(name, args)
        same = via_mcp == direct
        good &= same
        print(f"{'OK  ' if same else 'FAIL'} {name}({args}) -> {json.dumps(via_mcp, ensure_ascii=False)[:120]}")
    print("Kết quả:", "OK (MCP trả giống hệt gọi trực tiếp)" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    mcp.run(show_banner=False)   # stdio
