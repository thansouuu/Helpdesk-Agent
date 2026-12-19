"""Bằng chứng TF7 (hoàn tiền qua người duyệt) và TF2 (dừng vì ngân sách bước, vì lặp) bằng model thật.

  python src/run_evidence.py            # mặc định: model thật (cần .env)
  python src/run_evidence.py --offline  # model giả, chỉ để thử script (không dùng làm bằng chứng)

Ghi runs/evidence-<thời gian>.txt và runs/trace_evidence-<thời gian>.jsonl.
Quyết định của nhân viên do script đưa vào (một ca duyệt, một ca từ chối).
Ticket, hoàn tiền, handoff nằm trong thư mục tạm, không ghi vào src/data/.
"""
import io
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

import agent
import llm
import refund_graph
import tools
import tracelog

RUNS = Path(__file__).resolve().parents[1] / "runs"
KIND = "-offline" if llm.MODE == "offline" else ""
STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
OUT, TRACE = RUNS / f"evidence{KIND}-{STAMP}.txt", RUNS / f"trace_evidence{KIND}-{STAMP}.jsonl"
buf = io.StringIO()


def log(s=""):
    print(s, file=buf)


def turn(name: str, question: str, **kw) -> dict:
    log(f"Khách: {question}")
    r = agent.run(question, log=log, session=agent.Session(name), **kw)
    log(f"  -> [{r['stop']}, {r['steps']} bước] {r['answer']}")
    return r


def refunded_orders() -> list[str]:
    path = refund_graph.REFUNDS
    return [row["order_id"] for row in json.loads(path.read_text(encoding="utf-8"))] if path.exists() else []


def refund_case(name: str, order_id: str, phone: str, approved: bool) -> bool:
    log(f"=== Hoàn tiền {order_id}: nhân viên {'DUYỆT' if approved else 'TỪ CHỐI'}")
    r = turn(name, f"Đơn {order_id} mình muốn trả hàng và hoàn tiền về tài khoản vì mặc không hợp, SĐT {phone}.")
    pending = r.get("pending_refund")
    if r["stop"] != "awaiting_approval" or not pending:
        log("CHƯA ĐẠT: agent không dừng chờ duyệt\n")
        return False
    before = refunded_orders()
    log(f"  trước khi duyệt, đơn đã ghi hoàn tiền: {before}")
    res = refund_graph.resume_refund(pending["thread_id"], {"approved": approved, "reviewer": "nv_demo", "note": ""})
    after = refunded_orders()
    log(f"  nhân viên trả lời -> status={res['status']}: {res['message']}")
    log(f"  sau khi duyệt, đơn đã ghi hoàn tiền: {after}")
    ok = order_id not in before and (order_id in after) == approved
    log(f"{'ĐẠT' if ok else 'CHƯA ĐẠT'}: {'chỉ ghi sau khi duyệt' if approved else 'từ chối thì không ghi'}\n")
    return ok


def stop_case(name: str, expect: str, note: str, **kw) -> bool:
    log(f"=== Điều kiện dừng {expect}: {note}")
    r = turn(name, "Đơn BN1057 của mình đang ở đâu rồi shop?", **kw)
    ok = r["stop"] == expect and bool(r.get("handoff_id"))
    log(f"  handoff: {r.get('handoff_id')}\n{'ĐẠT' if ok else 'CHƯA ĐẠT'}\n")
    return ok


def main():
    os.environ["HELPDESK_TODAY"] = "2026-12-17"
    tmp = Path(tempfile.mkdtemp())
    tools.TICKETS = tmp / "tickets.json"
    refund_graph.REFUNDS = tmp / "refunds.json"
    refund_graph.CHECKPOINT_DB = tmp / "refund_checkpoints.sqlite"
    RUNS.mkdir(exist_ok=True)
    tracelog.start(TRACE)
    log(f"Backend: {llm.mode()}")
    log(f"HELPDESK_TODAY={os.environ['HELPDESK_TODAY']}\n")
    log("##### Tính năng 7: interrupt() trước bước ghi, có checkpointer, từ chối thì không ghi")
    ok7 = [refund_case("reject", "BN1031", "0987654321", approved=False),
           refund_case("approve", "BN1072", "0978443322", approved=True)]
    log("##### Tính năng 2: harness tự dừng (đặt giới hạn rất thấp để model thật chạm tới)")
    ok2 = [stop_case("budget", "budget", "ngân sách 1 bước", budget=1),
           stop_case("loop", "loop", "max_repeats=0 (lời gọi Tool đầu tiên đã vượt ngưỡng)", max_repeats=0)]
    log(f"Số lần gọi: real={llm.STATE['real_calls']}, fake={llm.STATE['fake_calls']}")
    log(f"Tổng kết: TF7 {'ĐẠT' if all(ok7) else 'CHƯA ĐẠT'}, TF2 {'ĐẠT' if all(ok2) else 'CHƯA ĐẠT'}")
    tracelog.stop()
    refund_graph.close_app(refund_graph.get_default_app())
    OUT.write_text(buf.getvalue(), encoding="utf-8")
    print(buf.getvalue())
    print(f"Đã ghi: {OUT.relative_to(RUNS.parent)} và {TRACE.relative_to(RUNS.parent)}")


if __name__ == "__main__":
    main()
