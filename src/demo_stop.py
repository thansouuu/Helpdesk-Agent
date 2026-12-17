"""Minh họa điều kiện dừng do harness kiểm (không phải do model), giống s1_04.

Qwen thật làm việc tốt nên hiếm khi lặp. Để chứng minh bộ phát hiện lặp và ngân sách
bước hoạt động, ta dùng một model GIẢ "không bao giờ bỏ cuộc": luôn gọi lại cùng một
Tool. Chạy offline, kết quả luôn như nhau, không tốn lượt API.

  python src/demo_stop.py     # in ra màn hình và ghi runs/buoi1_stop_demo.txt
"""
from pathlib import Path

import agent
import llm

llm.MODE = "offline"          # chỉ dùng model giả, không gọi API

QUESTION = "Đơn BN9999 của mình đang ở đâu?"


def never_give_up(messages, tools=None):
    """Model giả: lần nào cũng gọi lại track_order(BN9999), không bao giờ trả lời."""
    return {"content": None, "tool_calls": [{"id": f"c{len(messages)}", "name": "track_order",
                                             "args": {"order_id": "BN9999"}}]}


def main():
    lines = []
    out = lambda s="": lines.append(s)                       # noqa: E731
    out("Model giả luôn gọi lại track_order(BN9999); Tool luôn báo 'không tìm thấy đơn'.\n")

    out("1) KHÔNG có bộ phát hiện lặp (max_repeats rất lớn), ngân sách 8 bước:")
    r = agent.run(QUESTION, budget=8, max_repeats=10**6, fake=never_give_up, log=out)
    out(f"  -> stop={r['stop']}, steps={r['steps']}: {r['answer']}\n")

    out("2) CÓ bộ phát hiện lặp (max_repeats=2), cùng ngân sách 8 bước:")
    r = agent.run(QUESTION, budget=8, max_repeats=2, fake=never_give_up, log=out)
    out(f"  -> stop={r['stop']}, steps={r['steps']}: {r['answer']}")

    text = "\n".join(lines) + "\n"
    path = Path(__file__).resolve().parents[1] / "runs" / "buoi1_stop_demo.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
