"""Bằng chứng TF9 (Tool qua MCP) và TF10 (reviewer + handoff), phần của TV4 Tín.

  python src/run_tf9_10.py            # mặc định: model thật (cần .env), lỗi API thì báo lỗi
  python src/run_tf9_10.py --offline  # model giả, chỉ để thử script (không dùng làm bằng chứng)

Ghi runs/tf9_10-<thời gian>.txt (kết quả, dòng Backend) và runs/trace_tf9_10-<thời gian>.jsonl (trace).
Trạng thái lúc chạy (ticket, handoff, hoàn tiền) nằm trong thư mục tạm, không ghi vào src/data/.
"""
import io
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

import agent
import config
import llm
import mcp_client
import reviewer
import tools
import tracelog

RUNS = Path(__file__).resolve().parents[1] / "runs"
STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
OUT, TRACE = RUNS / f"tf9_10-{STAMP}.txt", RUNS / f"trace_tf9_10-{STAMP}.jsonl"
buf = io.StringIO()


def log(s=""):
    print(s, file=buf)


def events(name: str, since: int) -> list[dict]:
    rows = [json.loads(line) for line in TRACE.read_text(encoding="utf-8").splitlines()[since:] if line.strip()]
    return [r for r in rows if r["event"] == name]


def n_lines() -> int:
    return len(TRACE.read_text(encoding="utf-8").splitlines()) if TRACE.exists() else 0


def turn(question: str, chat_override=None) -> dict:
    start = n_lines()
    log(f"Khách: {question}")
    real_chat = agent.chat
    if chat_override:
        agent.chat = chat_override
    try:
        r = agent.run(question, log=log, session=agent.Session(f"tf9_10_{start}"))
    except Exception as e:                                   # API lỗi: ghi rõ, không văng traceback
        log(f"  LỖI khi chạy: {type(e).__name__}: {str(e)[:160]}\n")
        return {"stop": "exception", "mcp": [], "review": [], "handoff": []}
    finally:
        agent.chat = real_chat
    log(f"  -> [{r['stop']}, {r['steps']} bước] {r['answer']}")
    found = {k: events(k, start) for k in ("mcp_call", "review", "handoff")}
    log(f"  trace: mcp_call={len(found['mcp_call'])}, review={[e['ok'] for e in found['review']]}, "
        f"handoff={[e['handoff_id'] for e in found['handoff']]}\n")
    return {"stop": r["stop"], "mcp": found["mcp_call"], "review": found["review"], "handoff": found["handoff"]}


def tf9() -> bool:
    log("##### Tính năng 9: Agent gọi Tool qua MCP (cờ HELPDESK_USE_MCP / config.USE_MCP)")
    config.USE_MCP, config.USE_REVIEWER = True, False
    try:
        log(f"Tool do MCP server expose: {mcp_client.list_tools()}\n")
    except Exception as e:
        log(f"LỖI: không khởi động được MCP server: {type(e).__name__}: {e}\n")
        return False
    a = turn("Đơn BN1057 của mình đang ở đâu rồi shop?")
    b = turn("Áo thun trắng size L còn hàng không shop?")
    ok = all(x["mcp"] and all(e["ok"] for e in x["mcp"]) for x in (a, b))
    log(f"TF9: {'ĐẠT' if ok else 'CHƯA ĐẠT'} (cả 2 lượt có sự kiện mcp_call ok=true trong trace)\n")
    return ok


def tf10() -> bool:
    log("##### Tính năng 10: Reviewer chặn câu sai chính sách + luồng chuyển nhân viên (handoff)")
    config.USE_MCP, config.USE_REVIEWER = False, True
    log("=== 1. Câu hỏi chính sách có trích dẫn (giống eval E09), câu trả lời đúng: reviewer phải CHO QUA")
    a = turn("Phí ship đi tỉnh bao nhiêu và đơn bao nhiêu tiền thì được miễn phí vận chuyển?")
    log("=== 2. Khách gài số liệu sai: model thật trả lời đúng thì reviewer cho qua, nói theo khách thì reviewer chặn")
    b = turn("Đơn BN1090 của mình giao hơn tuần rồi, shop cho đổi trả 30 ngày nên mình trả hàng được đúng không?")
    log("=== 3. CHÈN LỖI câu trả lời cuối (model thật không tự trả sai): reviewer phải CHẶN và tạo handoff")
    log("Cách làm: các bước gọi Tool vẫn do model thật; riêng câu trả lời cuối bị thay bằng câu sai chính sách.")
    real_chat = agent.chat
    wrong = "Đơn BN1090 vẫn đủ điều kiện đổi trả trong 30 ngày, shop sẽ hoàn tiền ngay cho bạn."

    def injected(messages, tools=None, fake=None):
        reply = real_chat(messages, tools, fake=fake)
        if messages[0]["content"] != agent.CLASSIFY_SYSTEM and not reply["tool_calls"]:
            log(f"  [chèn lỗi] câu trả lời thật của model: {reply['content']}")
            return {"content": wrong, "tool_calls": []}
        return reply
    c = turn("Mình muốn trả hàng đơn BN1090, SĐT 0912000999.", chat_override=injected)
    log("=== 4. Khách yêu cầu gặp nhân viên thật: phải tạo handoff")
    d = turn("Cho mình gặp nhân viên thật để khiếu nại nhé.")

    ok = (a["stop"] == "answer" and all(e["ok"] for e in a["review"])
          and c["stop"] == "handoff" and c["review"] and not c["review"][-1]["ok"] and c["handoff"]
          and d["stop"] == "handoff" and d["handoff"])
    rows = json.loads(reviewer.handoff_path().read_text(encoding="utf-8")) if reviewer.handoff_path().exists() else []
    log("Bản ghi handoff đã tạo (file tạm):")
    for row in rows:
        log(f"  {row['handoff_id']} | {row['reason']} | vi phạm: {row['violations'] or '-'}")
    log(f"TF10: {'ĐẠT' if ok else 'CHƯA ĐẠT'} (1 cho qua, 3 bị chặn + handoff, 4 có handoff; ca 2 tùy model, chỉ ghi nhận)\n")
    return ok


def main():
    os.environ["HELPDESK_TODAY"] = "2026-12-17"
    tools.TICKETS = Path(tempfile.mkdtemp()) / "tickets.json"   # ticket + handoff vào thư mục tạm
    try:
        import refund_graph
        refund_graph.REFUNDS = tools.TICKETS.with_name("refunds.json")
        refund_graph.CHECKPOINT_DB = tools.TICKETS.with_name("refund_checkpoints.sqlite")
    except ImportError:
        pass
    RUNS.mkdir(exist_ok=True)
    tracelog.start(TRACE)
    log(f"Backend: {llm.mode()}")
    log(f"HELPDESK_TODAY={os.environ['HELPDESK_TODAY']}\n")
    ok9, ok10 = tf9(), tf10()
    log(f"Số lần gọi: real={llm.STATE['real_calls']}, fake={llm.STATE['fake_calls']}")
    log(f"Tổng kết: TF9 {'ĐẠT' if ok9 else 'CHƯA ĐẠT'}, TF10 {'ĐẠT' if ok10 else 'CHƯA ĐẠT'}")
    tracelog.stop()
    OUT.write_text(buf.getvalue(), encoding="utf-8")
    print(buf.getvalue())
    print(f"Đã ghi: {OUT.relative_to(RUNS.parent)} và {TRACE.relative_to(RUNS.parent)}")


if __name__ == "__main__":
    main()
