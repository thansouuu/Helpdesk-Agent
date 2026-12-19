"""Chat với Helpdesk Agent trong Terminal (dùng để quay video demo), phần của TV4 Tín.

  python src/chat.py            # mặc định: model thật (cần .env)
  python src/chat.py --offline  # model giả, chỉ để thử script
  HELPDESK_USE_MCP=1 HELPDESK_USE_REVIEWER=1 python src/chat.py   # bật thêm TF9, TF10 (sau khi đã nối cờ)

Gõ câu của khách rồi Enter. Lệnh: /new = phiên chat mới, /quit = thoát.
Khi agent dừng chờ duyệt hoàn tiền (TF7), script hỏi vai NHÂN VIÊN: y = duyệt, n = từ chối.
Sau mỗi lượt in tóm tắt trace (Tool đã gọi, MCP, kiểm trích dẫn, guard, reviewer, handoff, hoàn tiền).
Ngày ghim 2026-12-17; ticket, hoàn tiền, bộ nhớ nằm trong thư mục tạm (không ghi vào src/data/).
Trace của phiên chat ghi vào runs/trace_chat-<thời gian>.jsonl.
"""
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault("HELPDESK_TODAY", "2026-12-17")

import agent  # noqa: E402
import llm  # noqa: E402
import memory  # noqa: E402
import tools  # noqa: E402
import tracelog  # noqa: E402

try:
    import refund_graph  # noqa: E402
except ImportError:
    refund_graph = None

TMP = Path(tempfile.mkdtemp(prefix="helpdesk_chat_"))
# trace (đã che SĐT/key) được giữ lại trong runs/; --offline đặt tên riêng để không lẫn với bằng chứng
TRACE = (Path(__file__).resolve().parents[1] / "runs" /
         f"trace_chat{'-offline' if llm.MODE == 'offline' else ''}-{datetime.now():%Y%m%d_%H%M%S}.jsonl")


def _events_since(n: int) -> list[dict]:
    if not TRACE.exists():
        return []
    return [json.loads(line) for line in TRACE.read_text(encoding="utf-8").splitlines()[n:] if line.strip()]


def _n_lines() -> int:
    return len(TRACE.read_text(encoding="utf-8").splitlines()) if TRACE.exists() else 0


def show_trace(start: int):
    """In gọn các sự kiện trace mới, để người xem video thấy agent đã làm gì."""
    for e in _events_since(start):
        ev = e["event"]
        if ev == "tool_call":
            ok = (e.get("result") or {}).get("ok")
            print(f"   [tool] {e['name']} (mức {e.get('side_effect')}) ok={ok}")
        elif ev == "mcp_call":
            print(f"   [MCP] {e['tool']} gọi qua MCP server ({e['transport']}) ok={e['ok']}, {e['ms']} ms")
        elif ev == "citation_check":
            print(f"   [trích dẫn] kiểm bằng code: ok={e['ok']}, trích dẫn={e.get('cited')}")
        elif ev == "guard_block":
            print(f"   [guard] chặn ({e.get('source')}): {e.get('reason')}")
        elif ev == "review":
            print(f"   [reviewer] {'cho qua' if e['ok'] else 'CHẶN: ' + ', '.join(e['violations'])}")
        elif ev == "handoff":
            print(f"   [handoff] {e['handoff_id']}: {e['reason']}")
        elif ev == "refund_interrupt":
            print(f"   [LangGraph] interrupt(): dừng chờ nhân viên duyệt (thread {e.get('thread_id')})")
        elif ev == "refund_approved":
            print(f"   [LangGraph] nhân viên DUYỆT -> ghi hoàn tiền {e.get('refund_id')} (mức 3)")
        elif ev == "refund_rejected":
            print("   [LangGraph] nhân viên TỪ CHỐI -> không ghi hoàn tiền")


def ask_staff(pending: dict):
    """Vai nhân viên duyệt/từ chối yêu cầu hoàn tiền đang dừng ở interrupt()."""
    start = _n_lines()
    ans = input(f"\n[NHÂN VIÊN] Duyệt hoàn tiền {pending['amount']:,}đ cho đơn {pending['order_id']}? (y/n): ")
    decision = {"approved": ans.strip().lower() in ("y", "yes", "co", "có"), "reviewer": "nv_demo", "note": ""}
    res = refund_graph.resume_refund(pending["thread_id"], decision)
    print(f"Agent> {res.get('message') or res.get('error')}")
    show_trace(start)


def main():
    tools.TICKETS = TMP / "tickets.json"
    if refund_graph is not None:
        refund_graph.REFUNDS = TMP / "refunds.json"
        refund_graph.CHECKPOINT_DB = TMP / "refund_checkpoints.sqlite"
    tracelog.start(TRACE)
    mem = memory.Memory(TMP / "memory.json")
    n_session = 1
    session = agent.Session(f"chat{n_session}", mem)
    print(f"Backend: {llm.mode()} | ngày ghim: {os.environ['HELPDESK_TODAY']}")
    print("Gõ câu của khách. /new = phiên mới, /quit = thoát.")

    while True:
        try:
            question = input("\nKhách> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not question:
            continue
        if question == "/quit":
            break
        if question == "/new":
            n_session += 1
            session = agent.Session(f"chat{n_session}", mem)
            print("(đã mở phiên chat mới)")
            continue
        start = _n_lines()
        try:
            r = agent.run(question, session=session, log=lambda s: None)
        except Exception as e:                       # API lỗi (502/504, thiếu key...): báo rõ, không văng traceback
            print(f"Agent> [lỗi khi gọi model: {type(e).__name__}: {str(e)[:150]}]")
            continue
        print(f"Agent> {r['answer']}")
        show_trace(start)
        print(f"   (stop={r['stop']}, {r['steps']} bước)")
        if r["stop"] == "awaiting_approval" and r.get("pending_refund") and refund_graph is not None:
            try:
                ask_staff(r["pending_refund"])
            except (EOFError, KeyboardInterrupt):
                print()
                break

    tracelog.stop()
    print(f"Số lần gọi model: real={llm.STATE['real_calls']}, fake={llm.STATE['fake_calls']}. Trace: {TRACE}")


if __name__ == "__main__":
    main()
