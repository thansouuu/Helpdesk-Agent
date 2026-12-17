"""Bước kiểm xác định của skill return-exchange: đúng MỘT ticket mở cho (order_id, kind).

  python verify_ticket.py <order_id> <kind>      (file ticket lấy từ biến môi trường HELPDESK_TICKETS)
In ra "OK" hoặc "FAIL: ...". Chạy bằng code, không nhờ model tự đánh giá.
"""
import json
import os
import sys
from pathlib import Path

order_id, kind = sys.argv[1], sys.argv[2]
path = Path(os.environ.get("HELPDESK_TICKETS") or Path(__file__).resolve().parents[3] / "data" / "tickets.json")
tickets = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
n = sum(t["order_id"] == order_id and t["kind"] == kind and t["status"] == "open" for t in tickets)
print("OK" if n == 1 else f"FAIL: có {n} ticket mở cho {order_id}/{kind}")
