"""Tool của Helpdesk Agent (tính năng 2 và 4) cùng Tool Contract.

Mỗi Tool có hợp đồng đủ 4 thành phần (xem CONTRACTS):
  1. name + description  : khi nào dùng, khi nào KHÔNG dùng, định dạng đầu vào
  2. schema có kiểu      : properties/required (có pattern, enum)
  3. mức tác dụng phụ    : 0 = chỉ đọc, 1 = ghi nháp, 2 = ghi có thể hoàn tác (ticket), 3 = không hoàn tác (hoàn tiền)
  4. lỗi dùng được       : {"ok": False, "error": ..., "hint": ...}; hint nói rõ bước tiếp theo
Thành công trả {"ok": True, ...}. Tool không bao giờ raise ra ngoài.
"""
import json
import re
from datetime import date
from pathlib import Path

import clock
import rag
from fsutil import atomic_write
from config import ORDER_ID_PATTERN, RETURN_WINDOW_DAYS, TICKET_KINDS

DATA = Path(__file__).resolve().parent / "data"
TICKETS = DATA / "tickets.json"          # trạng thái ghi lúc chạy (đã .gitignore); demo/eval có thể đổi đường dẫn


def ok(**data) -> dict:
    return {"ok": True, **data}


def fail(error: str, hint: str) -> dict:
    return {"ok": False, "error": error, "hint": hint}


def _load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def norm_phone(p: str) -> str:
    digits = re.sub(r"[\s.\-]", "", p or "")
    return "0" + digits[3:] if digits.startswith("+84") else digits


def _order(order_id: str):
    """Trả (order_id_chuẩn_hóa, order, None) hoặc (None, None, lỗi)."""
    oid = (order_id or "").strip().upper()
    if not re.fullmatch(ORDER_ID_PATTERN, oid):
        return None, None, fail("mã đơn không hợp lệ", "mã đơn có dạng BN + 4 chữ số, ví dụ BN1024; hỏi lại khách")
    order = _load("orders.json").get(oid)
    if order is None:
        return None, None, fail(f"không tìm thấy đơn {oid}", "nhờ khách kiểm tra lại mã đơn; nếu vẫn không có thì chuyển nhân viên")
    return oid, order, None


# ---------------------------------------------------------------- Tool đọc (mức 0)
def track_order(order_id: str) -> dict:
    oid, order, err = _order(order_id)
    if err:
        return err
    private = {"customer", "phone"}                     # không trả thông tin cá nhân của khách ra ngoài
    return ok(order_id=oid, **{k: v for k, v in order.items() if k not in private})


_FILLER = {"size", "còn", "hàng", "không", "shop", "màu", "cỡ"}


def _words(text: str) -> set:
    return {w for w in text.lower().replace("-", " ").split()}


def check_stock(query: str) -> dict:
    q = (query or "").strip().lower()
    if not q:
        return fail("thiếu tên sản phẩm", "hỏi khách muốn kiểm tra sản phẩm hoặc mã SKU nào")
    inventory = _load("inventory.json")
    tokens = _words(q) - _FILLER
    hits = [{"sku": sku, **item} for sku, item in inventory.items()
            if q == sku.lower()
            or (tokens and tokens <= _words(f"{sku} {item['name']} {item['size']} {item['color']}"))]
    if not hits:
        return fail(f"không tìm thấy sản phẩm '{query}'", "thử từ khóa ngắn hơn, ví dụ 'áo thun'; hoặc hỏi khách mã SKU")
    return ok(results=hits)


def check_return_eligibility(order_id: str) -> dict:
    """Quy tắc xác định bằng code (không để model tự suy): đơn đã giao và còn trong 7 ngày kể từ ngày giao."""
    oid, order, err = _order(order_id)
    if err:
        return err
    if order["status"] != "delivered":
        return ok(order_id=oid, eligible=False, reason=f"đơn chưa giao xong (trạng thái: {order['status']}), chưa đổi trả được")
    days = (clock.today() - date.fromisoformat(order["eta"])).days
    if days < 0:                                         # dữ liệu đơn mâu thuẫn, không đoán
        return fail("ngày giao của đơn nằm ở tương lai", "dữ liệu đơn không nhất quán; chuyển nhân viên kiểm tra")
    if days > RETURN_WINDOW_DAYS:
        return ok(order_id=oid, eligible=False, days_since_delivery=days,
                  reason=f"đã quá hạn đổi trả {RETURN_WINDOW_DAYS} ngày (giao cách đây {days} ngày)")
    return ok(order_id=oid, eligible=True, days_since_delivery=days,
              reason=f"trong hạn đổi trả (giao cách đây {days} ngày, tối đa {RETURN_WINDOW_DAYS} ngày)")


def search_policy(query: str) -> dict:
    """TF6: Tra cứu chính sách/FAQ của shop kèm mã trích dẫn [doc#n]. Chỉ đọc (mức 0)."""
    return rag.search_policy(query, top_k=3)


# ---------------------------------------------------------------- Tool ghi (mức 2)
def _read_tickets() -> list:
    return json.loads(TICKETS.read_text(encoding="utf-8")) if TICKETS.exists() else []


def create_ticket(order_id: str, kind: str, reason: str, phone: str) -> dict:
    oid, order, err = _order(order_id)
    if err:
        return err
    if kind not in TICKET_KINDS:
        return fail(f"kind '{kind}' không hợp lệ", f"dùng một trong {list(TICKET_KINDS)}")
    if len((reason or "").strip()) < 3:
        return fail("thiếu lý do", "hỏi khách lý do đổi/trả rồi gọi lại")
    if norm_phone(phone) != order["phone"]:             # xác minh chủ đơn trước khi ghi
        return fail("SĐT không khớp với đơn", "hỏi lại khách SĐT đặt hàng; không tiết lộ SĐT thật của đơn")
    if kind in ("exchange", "return"):                   # chặn bằng code, không chỉ dặn trong prompt
        elig = check_return_eligibility(oid)
        if not elig["eligible"]:
            return fail(elig["reason"], "không tạo ticket; giải thích lý do cho khách và đề nghị chuyển nhân viên nếu khách khiếu nại")
    tickets = _read_tickets()
    for t in tickets:                                    # idempotent: cùng đơn + loại thì không tạo trùng
        if t["order_id"] == oid and t["kind"] == kind and t["status"] == "open":
            return ok(ticket_id=t["ticket_id"], order_id=oid, kind=kind, status="open", duplicate=True)
    ticket = {"ticket_id": f"TK{len(tickets) + 1:04d}", "order_id": oid, "kind": kind,
              "reason": reason.strip(), "status": "open", "created": clock.today().isoformat()}
    atomic_write(TICKETS, json.dumps(tickets + [ticket], ensure_ascii=False, indent=2))
    return ok(ticket_id=ticket["ticket_id"], order_id=oid, kind=kind, status="open", duplicate=False)


# ---------------------------------------------------------------- Tool ghi hoàn tiền có duyệt (mức 3)
def request_refund(order_id: str, phone: str, reason: str) -> dict:
    """TF7: Khởi tạo luồng hoàn tiền LangGraph, dừng tại interrupt() chờ nhân viên duyệt (mức 3)."""
    import refund_graph
    res = refund_graph.start_refund(order_id=order_id, phone=phone, reason=reason)
    if res.get("ok") and res.get("status") == "pending_approval":
        intr = res["interrupt"]
        return ok(
            status="pending_approval",
            thread_id=res["thread_id"],
            order_id=intr["order_id"],
            amount=intr["amount"],
            interrupt=intr,
            message=res["message"],
        )
    return fail(res.get("error", "không thể khởi tạo yêu cầu hoàn tiền"),
                res.get("hint", "chuyển nhân viên hỗ trợ"))


# ---------------------------------------------------------------- Tool Contract
CONTRACTS = {
    "track_order": {
        "fn": track_order, "side_effect": 0,
        "description": "Tra tình trạng giao hàng của MỘT đơn khi khách đưa mã đơn. Không dùng để đổi trả "
                       "(dùng check_return_eligibility / create_ticket). Mã đơn dạng BN + 4 chữ số. "
                       "Trả status, items, carrier, eta. Chỉ đọc.",
        "properties": {"order_id": {"type": "string", "pattern": f"^{ORDER_ID_PATTERN}$"}},
    },
    "check_stock": {
        "fn": check_stock, "side_effect": 0,
        "description": "Tra tồn kho theo mã SKU (vd TSHIRT-WHT-M) hoặc tên sản phẩm (vd 'áo thun trắng size L'). "
                       "Không dùng để tra đơn. Trả danh sách sku, size, màu, stock, price. Chỉ đọc.",
        "properties": {"query": {"type": "string"}},
    },
    "check_return_eligibility": {
        "fn": check_return_eligibility, "side_effect": 0,
        "description": "Kiểm tra một đơn có đủ điều kiện đổi/trả không (đã giao và trong 7 ngày). "
                       "Gọi TRƯỚC create_ticket. Trả eligible (true/false) và reason. Chỉ đọc.",
        "properties": {"order_id": {"type": "string", "pattern": f"^{ORDER_ID_PATTERN}$"}},
    },
    "create_ticket": {
        "fn": create_ticket, "side_effect": 2,
        "description": "Tạo ticket đổi/trả cho nhân viên xử lý. GHI dữ liệu: chỉ gọi MỘT lần, sau khi check_return_eligibility "
                       "cho eligible=true và đã có SĐT đặt hàng của khách. Không hứa hoàn tiền (cần nhân viên duyệt). "
                       "Trả ticket_id. Ghi, có thể hoàn tác.",
        "properties": {"order_id": {"type": "string", "pattern": f"^{ORDER_ID_PATTERN}$"},
                       "kind": {"type": "string", "enum": list(TICKET_KINDS)},
                       "reason": {"type": "string", "description": "lý do của khách, ngắn gọn"},
                       "phone": {"type": "string", "description": "SĐT đặt hàng, 10 số bắt đầu bằng 0"}},
    },
    "search_policy": {
        "fn": search_policy, "side_effect": 0,
        "description": "Tra cứu chính sách và FAQ của shop (đổi trả, phí và thời gian giao hàng, mã giảm giá, "
                       "hướng dẫn chọn size, bảo hành, thanh toán/VAT). Không dùng để tra tình trạng đơn hay tồn kho. "
                       "Trả về các đoạn kèm mã [doc#n]; khi trả lời khách bắt buộc trích dẫn [doc#n] cho mỗi ý chính. Chỉ đọc.",
        "properties": {"query": {"type": "string", "description": "nội dung hoặc từ khóa chính sách cần tra cứu"}},
    },
    "request_refund": {
        "fn": request_refund, "side_effect": 3,
        "description": "Gửi yêu cầu hoàn tiền cho đơn đã giao (mức 3, không hoàn tác, bắt buộc tạm dừng chờ nhân viên duyệt). "
                       "Chỉ gọi sau khi check_return_eligibility cho eligible=true và đã có SĐT đặt hàng + lý do của khách. "
                       "Không dùng để đổi size hay tạo ticket thường (dùng create_ticket). Trả trạng thái pending_approval + thread_id.",
        "properties": {"order_id": {"type": "string", "pattern": f"^{ORDER_ID_PATTERN}$"},
                       "phone": {"type": "string", "description": "SĐT đặt hàng, 10 số bắt đầu bằng 0"},
                       "reason": {"type": "string", "description": "lý do khách muốn hoàn tiền, ngắn gọn"}},
    },
}

TOOLS = {name: c["fn"] for name, c in CONTRACTS.items()}


def state_env() -> dict:
    """Đường dẫn trạng thái ghi lúc chạy, truyền cho script kiểm của skill."""
    return {"HELPDESK_TICKETS": str(TICKETS)}


def call_tool(name: str, args: dict) -> dict:
    """Điểm gọi Tool duy nhất của harness: Tool lạ hoặc tham số sai đều trả lỗi đúng định dạng."""
    c = CONTRACTS.get(name)
    if c is None:
        return fail(f"không có tool {name}", f"chỉ dùng: {sorted(CONTRACTS)}")
    import config                                        # TF9 (Tín): bật cờ thì Tool đọc đi qua MCP server
    if config.USE_MCP and name in config.MCP_TOOLS:
        import mcp_client
        return mcp_client.call(name, args)
    try:
        return c["fn"](**args)
    except TypeError as e:                               # model gọi sai tên/thiếu tham số
        return fail(f"tham số không hợp lệ: {e}", f"xem lại schema của {name}")
    except Exception as e:                               # không để Tool làm sập vòng lặp
        return fail(f"lỗi nội bộ: {type(e).__name__}", "chuyển nhân viên hỗ trợ")
