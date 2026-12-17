"""Chạy 3 câu hỏi mẫu và lưu output vào runs/buoi1.txt.

  python src/run_samples.py            # mặc định: model thật, lỗi API thì báo lỗi
  python src/run_samples.py --auto     # có key thì gọi API, lỗi thì rơi về fake
  python src/run_samples.py --offline  # luôn dùng fake (chỉ để dev/test)
"""
import contextlib
import io
import sys
from datetime import datetime
from pathlib import Path

import agent
import llm
import tracelog

QUESTIONS = [
    "Đơn BN1024 của mình đang ở đâu rồi? SĐT mình 0912345678.",   # tra đơn thành công
    "Áo thun basic trắng size L còn hàng không shop?",             # tra tồn kho
    "Kiểm tra giúp mình đơn BN9999 với.",                          # Tool báo lỗi -> phải báo lại, không bịa
]


def main():
    runs = Path(__file__).resolve().parents[1] / "runs"
    runs.mkdir(exist_ok=True)
    (runs / "trace_buoi1.jsonl").unlink(missing_ok=True)
    tracelog.start(runs / "trace_buoi1.jsonl")
    buf = io.StringIO()
    log = lambda s: print(s, file=buf)                            # noqa: E731
    for i, q in enumerate(QUESTIONS, 1):
        log(f"=== Câu {i}: {q}")
        r = agent.run(q, log=log)
        log(f"  -> [{r['stop']}, {r['steps']} bước] {r['answer']}\n")
    header = (f"Helpdesk Agent · Buổi 1 · {datetime.now():%Y-%m-%d %H:%M}\n"
              f"Backend: {llm.mode()}\n"
              f"Số lần gọi: real={llm.STATE['real_calls']}, fake={llm.STATE['fake_calls']}\n\n")
    out = header + buf.getvalue()
    path = runs / "buoi1.txt"
    path.write_text(out, encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
