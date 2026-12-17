"""Ghi file an toàn: ghi ra file tạm rồi đổi tên, nên mất điện/crash giữa chừng không để lại JSON dở dang."""
import os
from pathlib import Path


def atomic_write(path, text: str):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
