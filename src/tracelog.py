"""Trace JSONL: mỗi dòng một sự kiện của lượt chạy (phân loại, gọi Tool, điều kiện dừng).

Mặc định tắt (không ghi gì). Gọi `trace.start(path)` để bật; mọi `trace.log(...)` sau đó
được thêm vào file. Khung này cũng là nền cho audit log của tính năng 8: mọi lời gọi Tool
đều đi qua `agent.run` nên đều được ghi. Không ghi secret: chỉ ghi tham số và kết quả của Tool.
"""
import json
from datetime import datetime
from pathlib import Path

_path: Path | None = None


def start(path) -> Path:
    global _path
    _path = Path(path)
    _path.parent.mkdir(parents=True, exist_ok=True)
    return _path


def stop():
    global _path
    _path = None


def log(event: str, **fields):
    if _path is None:
        return
    row = {"ts": datetime.now().isoformat(timespec="seconds"), "event": event, **fields}
    with _path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
