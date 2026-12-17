"""Đồng hồ dùng chung. Đặt HELPDESK_TODAY=YYYY-MM-DD để cố định ngày khi test/eval
(kết quả "còn hạn đổi trả" phụ thuộc ngày, nên cần ghim ngày cho chạy lặp lại được)."""
import os
from datetime import date


def today() -> date:
    fixed = os.environ.get("HELPDESK_TODAY")
    return date.fromisoformat(fixed) if fixed else date.today()
