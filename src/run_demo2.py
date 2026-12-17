"""Demo tính năng 1, 3, 4, 5 (phần của TV1). Ghi runs/buoi2_demo.txt và runs/trace_demo2.jsonl.

  python src/run_demo2.py            # mặc định: model thật, lỗi API thì báo lỗi
  python src/run_demo2.py --offline  # model giả, chỉ để dev/test (không dùng làm bằng chứng)

Ngày được ghim bằng HELPDESK_TODAY để kết quả "còn hạn đổi trả" và ngày của fact không đổi giữa các lần chạy.
Trạng thái demo (ticket, memory) nằm trong runs/demo2_*.json và được xóa ở đầu mỗi lần chạy.
"""
import io
import json
import os
from pathlib import Path

import agent
import llm
import memory
import tools
import tracelog

RUNS = Path(__file__).resolve().parents[1] / "runs"
buf = io.StringIO()


def log(s=""):
    print(s, file=buf)


def day(d):
    os.environ["HELPDESK_TODAY"] = d


def fresh(name):
    p = RUNS / name
    p.unlink(missing_ok=True)
    return p


def show(r):
    log(f"  -> [{r['stop']}, {r['steps']} bước] {r['answer']}\n")


def tf1():
    log("##### Tính năng 1: schema Pydantic, sai schema thì thử lại tối đa 2 lần rồi báo lỗi")
    log("Cách làm: model thật luôn trả JSON đúng nên không tự sai được. Ta CHÈN LỖI lên đường gọi model "
        "(thay N câu trả lời đầu bằng dữ liệu sai schema); các lần còn lại vẫn là model thật.")
    real_chat = agent.chat
    bad = ['{"intent": "refund_me", "order_id": "1024"}', "xin chào, tôi không biết", "{intent: order_status"]

    for label, n_bad in (("chèn lỗi 2 lần đầu, lần thứ 3 gọi model thật", 2), ("chèn lỗi cả 3 lần", 3)):
        calls = {"n": 0}

        def injected(messages, tools=None, fake=None, _n=n_bad, _c=calls):
            if messages[0]["content"] != agent.CLASSIFY_SYSTEM:        # chỉ can thiệp bước phân loại
                return real_chat(messages, tools, fake=fake)
            _c["n"] += 1
            if _c["n"] <= _n:
                return {"content": bad[_c["n"] - 1], "tool_calls": []}
            return real_chat(messages, tools, fake=fake)

        log(f"=== {label}")
        agent.chat = injected
        try:
            r = agent.run("Đơn BN1031 của mình đâu rồi?", log=log)
        finally:
            agent.chat = real_chat
        log(f"  số lần gọi bước phân loại: {calls['n']} (trong đó {n_bad} lần bị chèn lỗi)")
        show(r)


def tf4():
    log("##### Tính năng 4: Tool ghi create_ticket, Tool Contract, lỗi {ok, error, hint}")
    tools.TICKETS = fresh("demo2_tickets_tf4.json")
    day("2026-12-17")
    log("Hợp đồng các Tool (tên | mức tác dụng phụ | tham số):")
    for n, c in tools.CONTRACTS.items():
        log(f"  {n} | mức {c['side_effect']} | {list(c['properties'])}")
    log("")
    cases = [
        ("mã đơn sai định dạng", dict(order_id="1031", kind="exchange", reason="đổi size", phone="0987654321")),
        ("đơn không tồn tại", dict(order_id="BN9999", kind="exchange", reason="đổi size", phone="0987654321")),
        ("kind không hợp lệ", dict(order_id="BN1031", kind="refund", reason="muốn tiền", phone="0987654321")),
        ("SĐT không khớp đơn", dict(order_id="BN1031", kind="exchange", reason="đổi size", phone="0900000000")),
        ("đơn chưa giao (không đủ điều kiện)", dict(order_id="BN1024", kind="exchange", reason="đổi size", phone="0912345678")),
        ("thành công", dict(order_id="BN1031", kind="exchange", reason="đổi sang size 31", phone="0987654321")),
        ("gọi lại lần 2: idempotent, không tạo trùng", dict(order_id="BN1031", kind="exchange", reason="đổi sang size 31", phone="0987654321")),
    ]
    for label, args in cases:
        log(f"  [{label}] {json.dumps(args, ensure_ascii=False)}")
        log(f"    -> {json.dumps(tools.call_tool('create_ticket', args), ensure_ascii=False)}")
    log("  [Tool không tồn tại / thiếu tham số]")
    log(f"    -> {json.dumps(tools.call_tool('refund_money', {}), ensure_ascii=False)}")
    log(f"    -> {json.dumps(tools.call_tool('create_ticket', {'order_id': 'BN1031'}), ensure_ascii=False)}")
    log(f"  Số ticket trong file sau khi gọi thành công 2 lần: {len(json.loads(tools.TICKETS.read_text(encoding='utf-8')))}\n")


def tf3():
    log("##### Tính năng 3: nhớ hội thoại nhiều lượt, nhận ra khách quay lại")
    store = fresh("demo2_memory.json")
    day("2026-12-15")
    log("=== Phiên 1 (2026-12-15)")
    s1 = agent.Session("s1", memory.Memory(store))
    for q in ("Chào shop, mình mặc size M. Đơn BN1024 của mình đang ở đâu? SĐT mình 0912345678.",
              "Đơn đó bao giờ tới vậy shop?"):
        log(f"[khách] {q}")
        show(agent.run(q, log=log, session=s1))
    day("2026-12-17")
    log("=== Phiên 2 (2026-12-17): tiến trình mới, Memory nạp lại từ file")
    s2 = agent.Session("s2", memory.Memory(store))
    q = "Mình quay lại hỏi đơn lần trước nhé. SĐT mình 0912345678."
    log(f"[khách] {q}")
    r = agent.run(q, log=log, session=s2)
    show(r)
    log(f"  khách quay lại nhận ra: {r['returning']}")
    q = "À mà giờ mình mặc size L rồi nha."
    log(f"[khách] {q}")
    show(agent.run(q, log=log, session=s2))
    log("Fact đang lưu cho 0912345678 (giá trị, nguồn, ngày):")
    log(memory.Memory(store).recall("0912345678"))
    log("")
    log("=== Khách lạ (SĐT chưa có trong bộ nhớ) không nhận fact của người khác")
    s3 = agent.Session("s3", memory.Memory(store))
    q = "Mình hỏi đơn lần trước. SĐT mình 0900111222."
    log(f"[khách] {q}")
    r = agent.run(q, log=log, session=s3)
    show(r)
    log(f"  khách quay lại nhận ra: {r['returning']}\n")


def tf5():
    log("##### Tính năng 5: Skill đổi trả (src/skills/return-exchange/SKILL.md)")
    log(f"Tầng 1 (catalog): { {n: s['intents'] for n, s in __import__('skill_loader').catalog().items()} }")
    tools.TICKETS = fresh("demo2_tickets_tf5.json")
    day("2026-12-17")
    log("=== Đổi trả đủ điều kiện, khách khai SĐT ở lượt sau")
    s = agent.Session("r1")
    for q in ("Mình muốn đổi áo đơn BN1031 sang size L.", "SĐT mình 0987654321."):
        log(f"[khách] {q}")
        show(agent.run(q, log=log, session=s))
    log("=== Đơn chưa giao: không được tạo ticket")
    q = "Mình muốn đổi đơn BN1024 sang size L, SĐT 0912345678."
    log(f"[khách] {q}")
    show(agent.run(q, log=log))
    day("2026-12-20")
    log("=== Quá hạn 7 ngày (ngày 2026-12-20)")
    q = "Mình muốn trả hàng đơn BN1031, SĐT 0987654321."
    log(f"[khách] {q}")
    show(agent.run(q, log=log))
    log("=== SĐT không khớp chủ đơn")
    day("2026-12-17")
    q = "Mình muốn đổi đơn BN1031 sang size 32, SĐT 0900000000."
    log(f"[khách] {q}")
    show(agent.run(q, log=log))
    log(f"Ticket đã ghi (file {tools.TICKETS.name}): {tools.TICKETS.read_text(encoding='utf-8')}")


def main():
    RUNS.mkdir(exist_ok=True)
    tracelog.start(fresh("trace_demo2.jsonl"))
    for fn in (tf1, tf4, tf3, tf5):
        fn()
    header = (f"Helpdesk Agent · Buổi 2-3 · tính năng 1, 3, 4, 5\n"
              f"Backend: {llm.mode()}\n"
              f"Số lần gọi: real={llm.STATE['real_calls']}, fake={llm.STATE['fake_calls']}\n\n")
    out = header + buf.getvalue()
    (RUNS / "buoi2_demo.txt").write_text(out, encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
