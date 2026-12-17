"""Bộ nhớ dài hạn theo khách (tính năng 3), dựa trên s2_02 của giảng viên.

Nằm NGOÀI model (file JSON). Mỗi fact có giá trị + nguồn + ngày lưu; fact mới thay fact cũ
cùng khóa (không chất mâu thuẫn). Khách được nhận ra bằng SĐT khách tự khai trong chat
(chưa xác thực OTP: giới hạn đã biết). Chỉ lưu fact bền; cảm xúc tạm thời không lưu.
"""
import json
from datetime import datetime
from pathlib import Path

import clock
from fsutil import atomic_write

STORE = Path(__file__).resolve().parent / "data" / "memory.json"   # trạng thái lúc chạy (đã .gitignore)


class Memory:
    def __init__(self, path=STORE):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        except json.JSONDecodeError as e:     # không tự xóa/đoán: báo rõ để người dùng xử lý
            raise ValueError(f"file bộ nhớ hỏng: {self.path} ({e}). Sửa tay, hoặc chạy "
                             f"`python src/memory.py --repair {self.path}` (sao lưu file hỏng rồi tạo bộ nhớ rỗng)") from e

    def has(self, customer: str) -> bool:
        return bool(self.data.get(customer))

    def remember(self, customer: str, key: str, value: str, source: str) -> str:
        facts = self.data.setdefault(customer, {})
        old = facts.get(key)
        if old and old["value"] == value:
            return "unchanged"
        facts[key] = {"value": value, "source": source, "date": clock.today().isoformat()}
        self._save()
        return f"updated (was: {old['value']})" if old else "added"

    def forget(self, customer: str, key: str):
        self.data.get(customer, {}).pop(key, None)
        self._save()

    def get(self, customer: str, key: str):
        return self.data.get(customer, {}).get(key)

    def recall(self, customer: str, keys=None) -> str:
        """Chỉ đưa vào context những fact task cần; mỗi dòng kèm nguồn và ngày."""
        facts = self.data.get(customer, {})
        items = facts if keys is None else {k: facts[k] for k in keys if k in facts}
        return "\n".join(f"- {k}: {v['value']} (nguồn: {v['source']}, lưu {v['date']})" for k, v in items.items())

    def _save(self):
        atomic_write(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))


def repair(path=STORE) -> str:
    """Chỉ chạy khi người dùng chủ động gọi: sao lưu file hỏng (không xóa) rồi tạo bộ nhớ rỗng."""
    path = Path(path)
    try:
        Memory(path)
        return f"{path} vẫn đọc được, không cần sửa"
    except ValueError:
        backup = path.with_name(f"{path.name}.corrupt-{datetime.now():%Y%m%d-%H%M%S}")
        path.rename(backup)
        atomic_write(path, "{}")
        return f"đã sao lưu file hỏng sang {backup} và tạo {path} rỗng (fact cũ có thể khôi phục tay từ bản sao lưu)"


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")          # console Windows hay không in được tiếng Việt
    if sys.argv[1:2] == ["--repair"]:
        print(repair(*sys.argv[2:3]))
    else:
        print("dùng: python src/memory.py --repair [đường_dẫn_memory.json]")
