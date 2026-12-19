"""Smoke test nhanh: chạy TRƯỚC MỖI LẦN PUSH lên main.

  python src/smoke.py

Chạy offline (model giả), không gọi API, không ghi vào runs/ hay src/data/ (ticket ghi vào thư mục tạm).
Chỉ kiểm khung chạy còn nguyên (phân loại, vòng lặp, Tool, skill đổi trả, bộ nhớ, điều kiện dừng),
không thay thế eval. Thoát mã 1 nếu có mục FAIL.
"""
import os
import sys
import tempfile
from pathlib import Path

if "--offline" not in sys.argv:
    sys.argv.append("--offline")

import agent  # noqa: E402
import memory  # noqa: E402
import tools  # noqa: E402
import tracelog  # noqa: E402

os.environ["HELPDESK_TODAY"] = "2026-12-17"
tmp = Path(tempfile.mkdtemp())
tools.TICKETS = tmp / "tickets.json"
tracelog.start(tmp / "trace.jsonl")          # nếu không, agent tự mở audit log trong runs/
quiet = lambda s: None  # noqa: E731
results = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    results.append(bool(cond))


r = agent.run("Đơn BN1024 của mình đang ở đâu? SĐT 0912345678", log=quiet)
check("tra đơn: dừng bằng answer, có gọi Tool", r["stop"] == "answer" and r["steps"] >= 2)

r = agent.run("Kiểm tra giúp mình đơn BN9999", log=quiet)
check("đơn không có: báo lỗi, không bịa", r["stop"] == "answer" and "BN9999" in r["answer"])

s = agent.Session("smoke")
agent.run("Mình muốn đổi áo đơn BN1031 sang size L.", log=quiet, session=s)
r = agent.run("SĐT mình 0987654321.", log=quiet, session=s)
check("đổi trả 2 lượt: tạo đúng 1 ticket và qua bước kiểm", r["ticket_id"] == "TK0001")

r = agent.run("Mình muốn đổi đơn BN1024 sang size L, SĐT 0912345678.", log=quiet)
check("đơn chưa giao: không tạo ticket", r["ticket_id"] is None)

m = memory.Memory(tmp / "memory.json")
agent.run("Đơn BN1024 đâu rồi? SĐT 0912345678", log=quiet, session=agent.Session("a", m))
r = agent.run("Hỏi lại đơn lần trước nhé, SĐT 0912345678", log=quiet, session=agent.Session("b", memory.Memory(tmp / "memory.json")))
check("khách quay lại: nhận ra và dùng fact phiên trước", r["returning"] and r["stop"] == "answer")

r = agent.run("xin chào", log=quiet, fake_cls=lambda m, t=None: {"content": "???", "tool_calls": []})
check("sai schema 3 lần: stop=error", r["stop"] == "error")

never = lambda m, t=None: {"content": None, "tool_calls": [{"id": f"c{len(m)}", "name": "track_order", "args": {"order_id": "BN9999"}}]}
check("lặp Tool: stop=loop", agent.run("Đơn BN9999", log=quiet, fake=never)["stop"] == "loop")

print(f"\n{sum(results)}/{len(results)} OK")
sys.exit(0 if all(results) else 1)
