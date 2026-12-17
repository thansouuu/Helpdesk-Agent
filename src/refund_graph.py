"""Tính năng 7: Quy trình hoàn tiền có người duyệt dùng LangGraph (mức tác dụng phụ 3).

Dựa trên mẫu s5_01_workflow_langgraph.py:
  check_eligibility -> (nếu đủ điều kiện) -> human_approval [interrupt()] -> record_refund | handle_rejection
                    -> (nếu không đủ điều kiện) -> end_ineligible

Yêu cầu bảo đảm:
  - Dùng checkpointer bền vững SqliteSaver (lưu vào `src/data/refund_checkpoints.sqlite`,
    có thể resume kể cả sau khi restart tiến trình; vẫn hỗ trợ truyền MemorySaver khi test).
  - Kiểm tra điều kiện bằng code (SĐT khớp chủ đơn, dùng lại `tools.check_return_eligibility`).
  - Ghi hoàn tiền mức 3 (không hoàn tác) chỉ ghi vào file giả lập `src/data/refunds.json` (atomic_write).
  - Nếu bị từ chối: KHÔNG ghi gì vào file, ghi sự kiện `refund_rejected` vào tracelog.

Chạy demo độc lập (dùng thư mục tạm, không làm bẩn repo):
  python src/refund_graph.py
"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Any, Literal, TypedDict
import uuid

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

try:
    from langgraph.checkpoint.sqlite import SqliteSaver
except ImportError:
    SqliteSaver = None

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import clock  # noqa: E402
import tools  # noqa: E402
import tracelog as trace  # noqa: E402
from fsutil import atomic_write  # noqa: E402

DATA_DIR = SRC_DIR / "data"
REFUNDS = DATA_DIR / "refunds.json"                     # file giả lập hoàn tiền (demo/test có thể đổi sang đường dẫn tạm)
CHECKPOINT_DB = DATA_DIR / "refund_checkpoints.sqlite"  # SQLite checkpointer bền vững qua restart tiến trình

APPROVE_TOKENS = {"yes", "y", "approve", "approved", "ok", "duyet", "duyệt", "đồng ý", "dong y"}


class RefundState(TypedDict, total=False):
    order_id: str
    phone: str
    reason: str
    amount: int | None
    eligible: bool
    status: str
    error: str
    hint: str
    days_since_delivery: int
    items: list[dict]
    approved: bool
    reviewer: str
    reviewer_note: str
    refund_id: str | None
    reply: str


def _read_refunds() -> tuple[list[dict] | None, str | None]:
    """Đọc danh sách hoàn tiền từ file giả lập; báo lỗi sạch nếu file JSON bị hỏng."""
    if not REFUNDS.exists():
        return [], None
    try:
        data = json.loads(REFUNDS.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return None, "file refunds.json không đúng định dạng danh sách"
        return data, None
    except (OSError, json.JSONDecodeError) as e:
        return None, f"không đọc được dữ liệu hoàn tiền ({type(e).__name__})"


def _parse_decision(raw: Any) -> tuple[bool, str, str]:
    """Chuẩn hóa quyết định của nhân viên. Mọi giá trị không rõ ràng đều hiểu là từ chối (fail-safe)."""
    if isinstance(raw, bool):
        return raw, "staff", ""
    if isinstance(raw, dict):
        approved_raw = raw.get("approved", False)
        if isinstance(approved_raw, bool):
            approved = approved_raw
        elif isinstance(approved_raw, str):
            approved = approved_raw.strip().lower() in APPROVE_TOKENS
        else:
            approved = False
        reviewer = str(raw.get("reviewer") or "staff").strip() or "staff"
        note = str(raw.get("note") or "").strip()
        return approved, reviewer, note
    if isinstance(raw, str):
        return raw.strip().lower() in APPROVE_TOKENS, "staff", ""
    return False, "staff", ""


# ---------------------------------------------------------------- Các node của LangGraph
def check_eligibility(state: RefundState) -> RefundState:
    """Node 1: Kiểm tra đầu vào, xác minh SĐT khớp đơn, điều kiện đổi trả 7 ngày và tránh hoàn trùng."""
    order_id = (state.get("order_id") or "").strip().upper()
    phone = (state.get("phone") or "").strip()
    reason = (state.get("reason") or "").strip()

    if len(reason) < 3:
        err = "thiếu lý do hoàn tiền"
        hint = "hỏi khách lý do cụ thể muốn hoàn tiền rồi thử lại"
        trace.log("refund_eligibility", order_id=order_id or None, eligible=False, reason=err)
        return {"order_id": order_id, "eligible": False, "status": "ineligible", "error": err, "hint": hint}

    oid, order, order_err = tools._order(order_id)
    if order_err:
        trace.log("refund_eligibility", order_id=order_id or None, eligible=False, reason=order_err["error"])
        return {
            "order_id": order_id,
            "eligible": False,
            "status": "ineligible",
            "error": order_err["error"],
            "hint": order_err["hint"],
        }

    if not phone or tools.norm_phone(phone) != order["phone"]:
        err = "SĐT không khớp với đơn hàng"
        hint = "hỏi lại khách SĐT đặt hàng; không tiết lộ SĐT thật của chủ đơn"
        trace.log("refund_eligibility", order_id=oid, eligible=False, reason=err)
        return {"order_id": oid, "eligible": False, "status": "ineligible", "error": err, "hint": hint}

    elig = tools.check_return_eligibility(oid)
    if not elig.get("ok"):
        trace.log("refund_eligibility", order_id=oid, eligible=False, reason=elig.get("error"))
        return {
            "order_id": oid,
            "eligible": False,
            "status": "error",
            "error": elig.get("error", "không kiểm tra được điều kiện hoàn tiền"),
            "hint": elig.get("hint", "chuyển nhân viên kiểm tra"),
        }
    if not elig.get("eligible"):
        trace.log("refund_eligibility", order_id=oid, eligible=False, reason=elig.get("reason"))
        return {
            "order_id": oid,
            "eligible": False,
            "status": "ineligible",
            "error": elig["reason"],
            "hint": "không hoàn tiền; giải thích lý do cho khách và đề nghị chuyển nhân viên nếu khách khiếu nại",
        }

    # Xác định số tiền hoàn: mặc định bằng tổng giá trị đơn, kiểm không vượt quá giá trị đơn
    order_total = int(order["total"])
    req_amount = state.get("amount")
    if req_amount is None:
        amount = order_total
    else:
        try:
            amount = int(req_amount)
        except (TypeError, ValueError):
            err = "số tiền hoàn không hợp lệ"
            trace.log("refund_eligibility", order_id=oid, eligible=False, reason=err)
            return {"order_id": oid, "eligible": False, "status": "ineligible", "error": err,
                    "hint": "số tiền hoàn phải là số nguyên dương không vượt quá giá trị đơn"}
        if amount <= 0 or amount > order_total:
            err = f"số tiền hoàn ({amount:,}đ) phải lớn hơn 0 và không vượt quá tổng đơn ({order_total:,}đ)"
            trace.log("refund_eligibility", order_id=oid, eligible=False, reason=err)
            return {"order_id": oid, "eligible": False, "status": "ineligible", "error": err,
                    "hint": "kiểm tra lại số tiền cần hoàn"}

    # Chống ghi trùng hoàn tiền cho cùng một đơn đã được duyệt trước đó
    existing, read_err = _read_refunds()
    if read_err:
        trace.log("refund_eligibility", order_id=oid, eligible=False, reason=read_err)
        return {
            "order_id": oid,
            "eligible": False,
            "status": "error",
            "error": read_err,
            "hint": "báo lỗi dữ liệu và chuyển nhân viên kiểm tra",
        }
    for row in existing:
        if row.get("order_id") == oid and row.get("status") == "approved":
            err = f"đơn {oid} đã được duyệt hoàn tiền trước đó ({row.get('refund_id')})"
            trace.log("refund_eligibility", order_id=oid, eligible=False, reason=err)
            return {
                "order_id": oid,
                "eligible": False,
                "status": "already_refunded",
                "refund_id": row.get("refund_id"),
                "error": err,
                "hint": "không tạo yêu cầu hoàn tiền trùng lặp; thông báo mã hoàn tiền đã có cho khách",
            }

    trace.log(
        "refund_eligibility",
        order_id=oid,
        eligible=True,
        amount=amount,
        days_since_delivery=elig.get("days_since_delivery"),
    )
    return {
        "order_id": oid,
        "reason": reason,
        "amount": amount,
        "items": order.get("items", []),
        "days_since_delivery": elig.get("days_since_delivery", 0),
        "eligible": True,
        "status": "eligible",
    }


def end_ineligible(state: RefundState) -> RefundState:
    """Kết thúc sớm khi đơn không đủ điều kiện hoàn tiền (không gọi interrupt, không ghi file)."""
    oid = state.get("order_id") or "(chưa rõ mã đơn)"
    err = state.get("error") or "không đủ điều kiện hoàn tiền"
    reply = (
        f"Rất tiếc chưa thể xử lý hoàn tiền cho đơn {oid}: {err}. "
        "Nếu bạn cần hỗ trợ thêm, mình có thể chuyển nhân viên kiểm tra giúp bạn."
    )
    return {"reply": reply}


def human_approval(state: RefundState) -> RefundState:
    """Node 2: Tạm dừng bằng interrupt() chờ nhân viên phê duyệt trước bước ghi mức 3."""
    oid = state["order_id"]
    amount = state["amount"]
    reason = state["reason"]
    payload = {
        "action": "approve_refund",
        "side_effect": 3,
        "order_id": oid,
        "amount": amount,
        "reason": reason,
        "items": state.get("items", []),
        "days_since_delivery": state.get("days_since_delivery", 0),
        "ask": f"Duyệt hoàn tiền {amount:,}đ cho đơn {oid} (lý do: {reason})?",
    }
    # Không đặt trace.log trước interrupt() vì LangGraph chạy lại node này từ đầu khi resume.
    decision_raw = interrupt(payload)
    approved, reviewer, note = _parse_decision(decision_raw)
    return {"approved": approved, "reviewer": reviewer, "reviewer_note": note}


def record_refund(state: RefundState) -> RefundState:
    """Node 3a: Ghi hoàn tiền giả lập (mức tác dụng phụ 3 - không hoàn tác) sau khi đã được duyệt."""
    oid = state["order_id"]
    amount = state["amount"]
    reason = state["reason"]
    reviewer = state.get("reviewer") or "staff"
    note = state.get("reviewer_note") or ""

    existing, read_err = _read_refunds()
    if read_err:
        trace.log("refund_write_error", order_id=oid, error=read_err)
        return {
            "status": "error",
            "error": read_err,
            "reply": "Hệ thống gặp lỗi khi ghi nhận hoàn tiền, mình chuyển nhân viên xử lý trực tiếp nhé.",
        }

    # Kiểm tra an toàn lần cuối để đảm bảo idempotency nếu resume lại
    for row in existing:
        if row.get("order_id") == oid and row.get("status") == "approved":
            rid = row["refund_id"]
            return {
                "status": "approved",
                "refund_id": rid,
                "reply": f"Đơn {oid} đã được ghi nhận hoàn tiền {row['amount']:,}đ với mã {rid}.",
            }

    refund_id = f"RF{len(existing) + 1:04d}"
    record = {
        "refund_id": refund_id,
        "order_id": oid,
        "amount": amount,
        "reason": reason,
        "status": "approved",
        "reviewer": reviewer,
        "reviewer_note": note,
        "side_effect": 3,
        "created": clock.today().isoformat(),
    }
    atomic_write(REFUNDS, json.dumps(existing + [record], ensure_ascii=False, indent=2))
    trace.log(
        "refund_approved",
        refund_id=refund_id,
        order_id=oid,
        amount=amount,
        reviewer=reviewer,
        side_effect=3,
    )
    return {
        "status": "approved",
        "refund_id": refund_id,
        "reply": (
            f"Yêu cầu hoàn tiền {amount:,}đ cho đơn {oid} đã được nhân viên phê duyệt (mã hoàn tiền: {refund_id}). "
            "Tiền hoàn sẽ được chuyển về phương thức thanh toán ban đầu trong 3–5 ngày làm việc."
        ),
    }


def handle_rejection(state: RefundState) -> RefundState:
    """Node 3b: Nhân viên từ chối -> KHÔNG ghi file, ghi trace sự kiện từ chối."""
    oid = state["order_id"]
    amount = state["amount"]
    reviewer = state.get("reviewer") or "staff"
    note = state.get("reviewer_note") or ""
    trace.log(
        "refund_rejected",
        order_id=oid,
        amount=amount,
        reason=state.get("reason", ""),
        reviewer=reviewer,
        reviewer_note=note,
        side_effect=0,
    )
    note_suffix = f" (ghi chú: {note})" if note else ""
    return {
        "status": "rejected",
        "refund_id": None,
        "reply": (
            f"Yêu cầu hoàn tiền cho đơn {oid} chưa được nhân viên phê duyệt{note_suffix}. "
            "Chưa có giao dịch hoàn tiền nào được thực hiện; nếu cần trao đổi thêm, bạn có thể liên hệ nhân viên CSKH."
        ),
    }


def _route_after_eligibility(state: RefundState) -> Literal["human_approval", "end_ineligible"]:
    return "human_approval" if state.get("eligible") else "end_ineligible"


def _route_after_approval(state: RefundState) -> Literal["record_refund", "handle_rejection"]:
    return "record_refund" if state.get("approved") else "handle_rejection"


def make_checkpointer(db_path: Path | str | None = None):
    """Tạo SqliteSaver lưu checkpoint xuống đĩa (bền qua restart).
    Nếu chưa cài `langgraph-checkpoint-sqlite`, fallback sang MemorySaver kèm cảnh báo.
    """
    if SqliteSaver is None:
        print("[refund_graph] Thiếu langgraph-checkpoint-sqlite -> dùng tạm MemorySaver.", file=sys.stderr)
        return MemorySaver()
    target = str(CHECKPOINT_DB if db_path is None else db_path)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


def close_app(app) -> None:
    """Đóng kết nối SQLite gắn với checkpointer của app (nếu có)."""
    cp = getattr(app, "checkpointer", None)
    conn = getattr(cp, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def build_graph(checkpointer=None, db_path: Path | str | None = None):
    """Xây dựng và biên dịch LangGraph hoàn tiền kèm checkpointer (mặc định SqliteSaver)."""
    graph = StateGraph(RefundState)
    graph.add_node("check_eligibility", check_eligibility)
    graph.add_node("end_ineligible", end_ineligible)
    graph.add_node("human_approval", human_approval)
    graph.add_node("record_refund", record_refund)
    graph.add_node("handle_rejection", handle_rejection)

    graph.add_edge(START, "check_eligibility")
    graph.add_conditional_edges(
        "check_eligibility",
        _route_after_eligibility,
        {"human_approval": "human_approval", "end_ineligible": "end_ineligible"},
    )
    graph.add_edge("end_ineligible", END)
    graph.add_conditional_edges(
        "human_approval",
        _route_after_approval,
        {"record_refund": "record_refund", "handle_rejection": "handle_rejection"},
    )
    graph.add_edge("record_refund", END)
    graph.add_edge("handle_rejection", END)

    cp = checkpointer if checkpointer is not None else make_checkpointer(db_path)
    return graph.compile(checkpointer=cp)


# Khởi tạo lười (lazy) để không tự tạo file SQLite trong src/data/ ngay khi vừa import module.
_DEFAULT_APP = None
_DEFAULT_DB: Path | str | None = None


def get_default_app():
    global _DEFAULT_APP, _DEFAULT_DB
    if _DEFAULT_APP is None or _DEFAULT_DB != CHECKPOINT_DB:
        if _DEFAULT_APP is not None:
            close_app(_DEFAULT_APP)
        _DEFAULT_APP = build_graph(db_path=CHECKPOINT_DB)
        _DEFAULT_DB = CHECKPOINT_DB
    return _DEFAULT_APP


# ---------------------------------------------------------------- Hàm gọi tiện lợi (chạy độc lập & nối agent)
def start_refund(
    order_id: str,
    phone: str,
    reason: str,
    amount: int | None = None,
    thread_id: str | None = None,
    app=None,
) -> dict:
    """Bắt đầu quy trình hoàn tiền. Nếu đủ điều kiện sẽ dừng tại interrupt() chờ nhân viên duyệt."""
    runner = app or get_default_app()
    tid = thread_id or f"refund-{uuid.uuid4().hex[:8]}"
    cfg = {"configurable": {"thread_id": tid}}
    out = runner.invoke(
        {"order_id": order_id, "phone": phone, "reason": reason, "amount": amount},
        cfg,
    )
    if "__interrupt__" in out and out["__interrupt__"]:
        payload = out["__interrupt__"][0].value
        trace.log(
            "refund_interrupt",
            order_id=payload.get("order_id"),
            amount=payload.get("amount"),
            side_effect=payload.get("side_effect", 3),
            thread_id=tid,
        )
        return {
            "ok": True,
            "status": "pending_approval",
            "thread_id": tid,
            "interrupt": payload,
            "message": f"Yêu cầu hoàn tiền đơn {payload['order_id']} ({payload['amount']:,}đ) đang chờ nhân viên phê duyệt.",
        }
    return {
        "ok": False,
        "status": out.get("status", "ineligible"),
        "thread_id": tid,
        "error": out.get("error", "không đủ điều kiện hoàn tiền"),
        "hint": out.get("hint", "chuyển nhân viên hỗ trợ"),
        "refund_id": out.get("refund_id"),
        "message": out.get("reply", ""),
    }


def resume_refund(thread_id: str, decision: Any, app=None) -> dict:
    """Tiếp tục quy trình hoàn tiền từ checkpointer sau khi nhân viên duyệt hoặc từ chối."""
    if not thread_id or not isinstance(thread_id, str):
        return {"ok": False, "status": "error", "error": "thiếu thread_id của phiên chờ duyệt"}
    runner = app or get_default_app()
    cfg = {"configurable": {"thread_id": thread_id}}
    snapshot = runner.get_state(cfg)
    if not snapshot or not snapshot.next:
        return {
            "ok": False,
            "status": "error",
            "thread_id": thread_id,
            "error": f"không tìm thấy phiên hoàn tiền đang chờ duyệt cho thread_id='{thread_id}'",
        }
    out = runner.invoke(Command(resume=decision), cfg)
    status = out.get("status", "unknown")
    return {
        "ok": status in ("approved", "rejected"),
        "status": status,
        "thread_id": thread_id,
        "order_id": out.get("order_id"),
        "amount": out.get("amount"),
        "refund_id": out.get("refund_id"),
        "message": out.get("reply", ""),
    }


def _run_self_demo():
    """Chạy kiểm thử độc lập các kịch bản của TF7 trong thư mục tạm (không làm bẩn src/data/)."""
    global REFUNDS, CHECKPOINT_DB
    os.environ.setdefault("HELPDESK_TODAY", "2026-12-17")
    tmp = Path(tempfile.mkdtemp(prefix="refund_demo_"))
    REFUNDS = tmp / "refunds.json"
    CHECKPOINT_DB = tmp / "refund_checkpoints.sqlite"
    trace_path = tmp / "trace_refund.jsonl"
    trace.start(trace_path)
    app = build_graph(db_path=CHECKPOINT_DB)

    print(f"Demo TF7 (LangGraph + interrupt + {type(app.checkpointer).__name__}) | ngày ghim: {clock.today()}")
    print(f"File giả lập tạm : {REFUNDS}")
    print(f"SQLite checkpoint: {CHECKPOINT_DB}\n")

    # 1. Đơn đủ điều kiện -> tạm dừng interrupt -> nhân viên TỪ CHỐI -> không ghi file
    print("1) Đủ điều kiện (BN1031) -> interrupt -> nhân viên TỪ CHỐI:")
    r1 = start_refund("BN1031", "0987654321", "Quần hơi chật muốn trả hàng hoàn tiền", thread_id="t-reject", app=app)
    print("   start :", json.dumps(r1, ensure_ascii=False))
    r1_res = resume_refund("t-reject", {"approved": False, "reviewer": "nv_hoa", "note": "chưa nhận ảnh sản phẩm"}, app=app)
    print("   resume:", json.dumps(r1_res, ensure_ascii=False))
    print("   file refunds.json tồn tại sau khi từ chối?", REFUNDS.exists(), "\n")

    # 2. Đơn đủ điều kiện -> tạm dừng interrupt -> đóng app (giả lập restart) -> mở app mới đọc lại SQLite -> DUYỆT
    print("2) Đủ điều kiện (BN1031) -> interrupt -> RESTART app mới từ SQLite -> nhân viên DUYỆT:")
    r2 = start_refund("BN1031", "0987654321", "Quần hơi chật, đã gửi ảnh nguyên tem mác", thread_id="t-approve", app=app)
    print("   start :", json.dumps(r2, ensure_ascii=False))
    close_app(app)
    app = build_graph(db_path=CHECKPOINT_DB)  # tạo instance mới hoàn toàn, đọc lại checkpoint từ đĩa
    r2_res = resume_refund("t-approve", {"approved": True, "reviewer": "nv_hoa", "note": "đã kiểm hàng"}, app=app)
    print("   resume:", json.dumps(r2_res, ensure_ascii=False))
    print("   nội dung refunds.json:", REFUNDS.read_text(encoding="utf-8") if REFUNDS.exists() else "KHÔNG CÓ", "\n")

    # 3. Gọi lại cho cùng đơn BN1031 đã hoàn tiền -> chặn hoàn trùng
    print("3) Gọi lại hoàn tiền cho đơn BN1031 đã duyệt trước đó:")
    r3 = start_refund("BN1031", "0987654321", "Muốn hoàn lại lần nữa", thread_id="t-dup", app=app)
    print("   result:", json.dumps(r3, ensure_ascii=False), "\n")

    # 4. Đơn chưa giao (BN1024) -> không đủ điều kiện, không interrupt
    print("4) Đơn chưa giao (BN1024):")
    r4 = start_refund("BN1024", "0912345678", "Muốn hoàn tiền", thread_id="t-unshipped", app=app)
    print("   result:", json.dumps(r4, ensure_ascii=False), "\n")

    # 5. Sai SĐT -> chặn, không interrupt
    print("5) Sai SĐT chủ đơn:")
    r5 = start_refund("BN1031", "0900000000", "Muốn hoàn tiền", thread_id="t-badphone", app=app)
    print("   result:", json.dumps(r5, ensure_ascii=False), "\n")

    # 6. Quá hạn 7 ngày (2026-12-20 so với ngày giao 2026-12-10)
    os.environ["HELPDESK_TODAY"] = "2026-12-20"
    print(f"6) Quá hạn 7 ngày (HELPDESK_TODAY={clock.today()}):")
    r6 = start_refund("BN1031", "0987654321", "Muốn hoàn tiền", thread_id="t-expired", app=app)
    print("   result:", json.dumps(r6, ensure_ascii=False), "\n")

    print("Trace events đã ghi:")
    print(trace_path.read_text(encoding="utf-8"))
    trace.stop()
    close_app(app)


if __name__ == "__main__":
    _run_self_demo()
